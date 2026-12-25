"""`dispatch-args`: 番号（issue か PR）とフロー語から、`create_session` の引数を完成した形で出す。

親・レビューを出す子・締めが使う。dispatch してよいかは判定しない（それは `gate`）。
コードが決めるのは `title`・`tags` の順・`prompt`・`model`・`effort`・`source_url`・`outcome_branch`・`source_revision`（判断 0014）。
リポ固有の行は `docs/agents/ccw-dispatch.md` から読む。`model_table`・`effort_table` は `check-agent-headings` も使う（書き損じの判定は同じもの）。検査は利用側の python3（3.9 でも）で
このモジュールを読み込むので、先頭で読み込むのは `agent_doc` だけにし、ほかは使う関数の中で読み込む。

標準出力: 承認表の下に添える `note <文>`（あれば）の後に、`do create_session <json>`（引数のまま呼ぶ）。
`--issue` も `--pr` も渡さなければ、`do` 行の代わりに `values <json>`（`flow`・`model`・`effort`。起票前の承認表の行を埋める）。
`effort` のキーが無いときは、渡さない（承認表は `—`）。
終了コード: 0 = 出せた / 1 = 出せない（人へ渡す）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from agent_doc import ReadError, read_rows, section_lines

if TYPE_CHECKING:
    from .port import GitHub

T = TypeVar("T")

# モデル ID の指定はここだけ。
MODEL_IDS = {"sonnet": "claude-sonnet-5-6", "opus": "claude-opus-5-6"}
DEFAULT_MODEL = "opus"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
REVIEW_FLOW = "review-dialogue"
DISPATCH_DOC = "docs/agents/ccw-dispatch.md"
MODEL_HEADING = "モデル表に足す行"
EFFORT_HEADING = "effort 表に足す行"
_URL = re.compile(r"(?:https?://|ssh://|git@)[^\s`<>()（）「」、。]+")
# 相手を引く側（`bundles.Session.in_repo`）が同じリポと認める形。
_REPO_URL = re.compile(r"https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9._-]+/?")
_FLOW_WORD = re.compile(r"[A-Za-z0-9_-]+")
# 「行は無い」と書いた行（`なし`・`- なし`・``- `なし` ``・`なし。`・`なし（理由）`。`無し` も同じ）。`なしの場合は…` のような文は含めない。
_NONE_LINE = re.compile(r"(?:- )?(?:`(?:なし|無し)`|なし|無し)\s*(?=$|[。、.（(])")
# 共通のフロー語の割り当て（モデル, effort）。モデルは「誤りが即座に可視化されるか」で選ぶ（判断 0005）。
COMMON_FLOWS = {
    "tdd": ("sonnet", "high"),
    "wizard": ("sonnet", "medium"),
    "research": ("sonnet", "medium"),
    "prototype": ("sonnet", "medium"),
    "writing-for-agents": ("opus", "high"),
    "domain-modeling": ("opus", "high"),
    "diagnosing-bugs": ("opus", "high"),
    "grilling": ("opus", "high"),
    REVIEW_FLOW: ("opus", "high"),
}


def _repo_root() -> Path:
    return Path(os.environ.get("SESSION_CLOSEOUT_REPO_ROOT") or ".")


def _read(reader: Callable[..., T], *args: str) -> T:
    """`ccw-dispatch.md` の見出しを `agent_doc` で読む。読めなければ、呼び手が聞き返せる形の ValueError。"""
    try:
        return reader(_repo_root() / DISPATCH_DOC, *args)
    except ReadError as e:
        raise ValueError(f"{e}（推測せず、ユーザーに聞く）") from e


def _source_url() -> str:
    found = {url.rstrip(".,") for line in _read(section_lines, "source_url") or [] for url in _URL.findall(line)}
    if len(found) != 1 or not _REPO_URL.fullmatch(next(iter(found))):
        raise ValueError(f"{DISPATCH_DOC} の『## source_url』の URL が https://github.com/<owner>/<repo> の 1 つに決まらない"
                         f"（{sorted(found) or 'URL が無い'}）。推測せず、ユーザーに聞く")
    return found.pop()


def _slip(heading: str, line: str, why: str = "") -> str:
    return f"書き損じ: {DISPATCH_DOC} の『## {heading}』の行は使わない{why}: {line.strip()}"


def _repo_rows(heading: str, rows: list[tuple[str, str | None]], values: Collection[str],
               flows: Collection[str] = ()) -> tuple[dict[str, str], list[str]]:
    """リポ固有の行 ``- `<フロー語> <値>` `` を読む。(フロー語→値, 使わなかった行の note)。

    値が `values` に無い行、形の違う行、`flows`（このリポの行では変えられないフロー語）の行は使わない。
    """
    assigned: dict[str, str] = {}
    notes: list[str] = []
    for line, value in rows:
        words = (value or "").split()
        if len(words) == 2 and _FLOW_WORD.fullmatch(words[0]) and words[1] in values and words[0] not in flows:
            assigned[words[0]] = words[1]
        else:
            notes.append(_slip(heading, line))
    return assigned, notes


def _table_slips(heading: str, body: list[str]) -> list[str]:
    """節に残った Markdown の表の行（`|` で始まる行）を、書き損じの 1 行ずつで返す。"""
    return [_slip(heading, line, "（Markdown の表は読まない。箇条書きで書く）") for line in body if line.lstrip().startswith("|")]


def model_table(doc: Path) -> tuple[dict[str, str], list[str]]:
    """モデル表の行。(フロー語→モデル, 書き損じの note)。読めなければ ReadError。

    この見出しは消せないので、足す行が無いリポは「なし」か「無し」と書く。使える行が無く、そのどちらも書いていない節と、
    Markdown の表の行は書き損じ。
    """
    body = section_lines(doc, MODEL_HEADING) or []
    # 「なし」「無し」と書いた箇条書きは行に数えない。
    rows = [(line, value) for line, value in read_rows(doc, MODEL_HEADING) or [] if not _NONE_LINE.match(line)]
    assigned, notes = _repo_rows(MODEL_HEADING, rows, MODEL_IDS, flows=COMMON_FLOWS)
    notes += _table_slips(MODEL_HEADING, body)
    if not assigned and not notes and not any(_NONE_LINE.match(line) for line in body):
        notes.append(f"書き損じ: {DISPATCH_DOC} の『## {MODEL_HEADING}』の見出しに箇条書きの行が無い"
                     "（足す行が無ければ「なし」と書く）")
    return assigned, notes


def effort_table(doc: Path) -> tuple[dict[str, str], list[str]]:
    """effort 表の行。(フロー語→effort, 書き損じの note)。読めなければ ReadError。

    見出しは任意で、有るのに行が無ければ書き損じ。Markdown の表の行も書き損じ。
    """
    rows = read_rows(doc, EFFORT_HEADING)
    assigned, notes = _repo_rows(EFFORT_HEADING, rows or [], EFFORTS)
    notes += _table_slips(EFFORT_HEADING, section_lines(doc, EFFORT_HEADING) or [])
    if rows == [] and not notes:
        notes.append(f"書き損じ: {DISPATCH_DOC} の『## {EFFORT_HEADING}』の見出しに箇条書きの行が無い")
    return assigned, notes


def _skill_name(flow: str) -> str:
    """`Skill` ツールに渡す名前。プラグインのスキルは `<プラグイン名>:<フロー語>`、リポ固有スキルは接頭辞なし。"""
    from .gate import find_skills

    found = find_skills(flow)
    if not found:
        raise ValueError(f"フロー語 `{flow}` の SKILL.md が見つからない（プラグイン名の接頭辞を付けずに渡す）")
    plugins = {skill.plugin for skill in found}
    if None in plugins:
        return flow
    if len(plugins) > 1:
        raise ValueError(f"フロー語 `{flow}` が複数のプラグインにある: {', '.join(sorted(plugins))}")
    return f"{plugins.pop()}:{flow}"


@dataclass(frozen=True)
class Target:
    """dispatch の対象（issue か PR）の番号と、そこから決まる引数の部品。"""

    label: str  # title の先頭と、prompt の主語
    number: int
    tag: str
    title: str
    branch: str


def _target(number: int, pr: bool, github: GitHub) -> Target:
    from .bundles import issue_branch, issue_tag, pr_tag

    if pr:
        pull = github.pull(number)
        return Target("PR ", number, pr_tag(number), pull.title, pull.head)
    return Target("", number, issue_tag(number), github.issue_title(number), issue_branch(number))


def _assignment(flow: str) -> tuple[str, str | None, list[str]]:
    """(モデル ID, effort, 承認表の下に添える行)。effort が None なら `create_session` に渡さない。"""
    model, effort = COMMON_FLOWS.get(flow, (DEFAULT_MODEL, None))
    model_rows, notes = _read(model_table)
    model = model_rows.get(flow, model)
    effort_rows, effort_notes = _read(effort_table)
    notes += effort_notes
    effort = effort_rows.get(flow, effort)
    if effort is None:
        notes.append(f"effort: `{flow}` は表に無いので既定（`effort` を渡さない。承認表の effort は `—`）")
    return MODEL_IDS[model], effort, notes


def _call(target: Target, flow: str, model: str, effort: str | None, third_tag: str | None) -> dict[str, object]:
    kind = "PR" if target.label else "issue"
    number = target.number
    call = {
        "title": f"{target.label}#{number} [{flow}] {target.title}",
        "tags": [flow, target.tag, *([third_tag] if third_tag else [])],
        "prompt": f"{kind} #{number} に取り組む。Skill ツールで `{_skill_name(flow)}` を引数 `#{number}` で発動する。",
        "model": model,
        **({"effort": effort} if effort else {}),
        "source_url": _source_url(),
        "outcome_branch": target.branch,
    }
    if flow == REVIEW_FLOW:
        call["source_revision"] = target.branch
    return call


def _line(head: str, payload: dict[str, object]) -> str:
    return f"{head} {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}"


def run(argv: list[str], make_github: Callable[[str], GitHub]) -> int:
    from .environment import default_repo
    from .loop import EXIT_HANDOFF, HANDOFF_ERRORS, hand_off

    ap = argparse.ArgumentParser(prog="session_closeout.sh dispatch-args", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    number = ap.add_mutually_exclusive_group()
    number.add_argument("--issue", type=int, help="dispatch する issue 番号")
    number.add_argument("--pr", type=int, help="issue を持たない PR の番号（レビューの dispatch だけ）")
    ap.add_argument("--flow", required=True, help="フロー語（プラグイン名の接頭辞なし）")
    ap.add_argument("--tag", help="`tags` の第 3 要素（`ccw-dispatch.md` の `## タグの決め方` で呼び手が決める）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    args = ap.parse_args(argv)

    if args.pr is not None and args.flow != REVIEW_FLOW:
        print(f"--pr（issue を持たない PR）で dispatch できるのは {REVIEW_FLOW} だけ", file=sys.stderr)
        return EXIT_HANDOFF
    try:
        model, effort, notes = _assignment(args.flow)
        if args.issue is None and args.pr is None:  # 起票前の承認表の行。model と effort だけを引く
            _skill_name(args.flow)  # この形は `gate` も通る前なので、無いフロー語（接頭辞つきなど）はここで止める
            line = _line("values", {"flow": args.flow, "model": model, **({"effort": effort} if effort else {})})
        else:
            github = make_github(args.repo or default_repo())
            target = _target(args.pr if args.pr is not None else args.issue, args.pr is not None, github)
            line = _line("do create_session", _call(target, args.flow, model, effort, args.tag))
    except HANDOFF_ERRORS as e:
        return hand_off(e, "", False)
    for note in notes:
        print(f"note {note}")
    print(line)
    return 0
