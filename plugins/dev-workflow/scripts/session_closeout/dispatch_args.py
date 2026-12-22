"""`dispatch-args`: 番号（issue か PR）とフロー語から、`create_session` の引数を完成した形で出す。

親・レビューを出す子・締めが使う。dispatch してよいかは判定しない（それは `gate`）。
コードが決めるのは `title`・`tags` の順・`prompt`・`model`・`effort`・`source_url`・`outcome_branch`・`source_revision`（判断 0014）。
リポ固有の行は `docs/agents/ccw-dispatch.md` から読む。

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

from agent_doc import ReadError, bullet_value, section_lines

from .bundles import issue_branch, issue_tag, pr_tag
from .environment import default_repo
from .gate import REVIEW_FLOW, find_skills
from .loop import EXIT_HANDOFF, HANDOFF_ERRORS, hand_off
from .port import GitHub

# モデル ID の指定はここだけ。
MODEL_IDS = {"sonnet": "claude-sonnet-5-6", "opus": "claude-opus-5-6"}
DEFAULT_MODEL = "opus"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DISPATCH_DOC = "docs/agents/ccw-dispatch.md"
MODEL_HEADING = "モデル表に足す行"
EFFORT_HEADING = "effort 表に足す行"
_URL = re.compile(r"(?:https?://|ssh://|git@)[^\s`<>()（）「」、。]+")
_ANY_BULLET = re.compile(r"\s*[-*+]\s")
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


def _lines(heading: str) -> list[str] | None:
    try:
        return section_lines(_repo_root() / DISPATCH_DOC, heading)
    except ReadError as e:
        raise ValueError(f"{e}（推測せず、ユーザーに聞く）") from e


def _source_url() -> str:
    found = {url.rstrip(".,") for line in _lines("source_url") or [] for url in _URL.findall(line)}
    if len(found) != 1:
        raise ValueError(f"{DISPATCH_DOC} の『## source_url』の URL が 1 つに決まらない（{sorted(found) or 'URL が無い'}）。推測せず、ユーザーに聞く")
    return found.pop()


def _repo_rows(heading: str, values: Collection[str], flows: Collection[str] = ()) -> tuple[dict[str, str], list[str], bool]:
    """リポ固有の行 ``- `<フロー語> <値>` `` を読む。(フロー語→値, 使わなかった行の note, 箇条書きの行があったか)。

    値が `values` に無い行、形の違う行、`flows`（このリポの行では変えられないフロー語）の行は使わない。
    """
    rows: dict[str, str] = {}
    notes: list[str] = []
    bullets = [line for line in _lines(heading) or [] if _ANY_BULLET.match(line)]
    for line in bullets:
        words = (bullet_value(line) or "").split()
        if line in ("- なし", "- `なし`"):
            continue
        if len(words) == 2 and words[1] in values and words[0] not in flows:
            rows[words[0]] = words[1]
        else:
            notes.append(f"書き損じ: {DISPATCH_DOC} の『## {heading}』の行は使わない（承認表の下に添える）: {line.strip()}")
    return rows, notes, bool(bullets)


def _skill_name(flow: str) -> str:
    """`Skill` ツールに渡す名前。プラグインのスキルは `<プラグイン名>:<フロー語>`。"""
    cache = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "plugins" / "cache"
    found = find_skills(flow)
    if not found:
        raise ValueError(f"フロー語 `{flow}` の SKILL.md が見つからない")
    if any(not p.is_relative_to(cache) for p in found):  # リポ固有スキルは接頭辞なし
        return flow
    plugins = sorted({p.relative_to(cache).parts[1] for p in found})
    if len(plugins) > 1:
        raise ValueError(f"フロー語 `{flow}` が複数のプラグインにある: {', '.join(plugins)}")
    return f"{plugins[0]}:{flow}"


@dataclass(frozen=True)
class Target:
    """dispatch する相手の番号と、そこから決まる引数の部品。"""

    label: str  # title の先頭と、prompt の主語
    number: int
    tag: str
    title: str
    branch: str


def _target(number: int, pr: bool, github: GitHub) -> Target:
    if pr:
        pull = github.pull(number)
        return Target("PR ", number, pr_tag(number), pull.title, pull.head)
    return Target("", number, issue_tag(number), github.issue_title(number), issue_branch(number))


def _assignment(flow: str) -> tuple[str, str | None, list[str]]:
    """(モデル ID, effort, 承認表の下に添える行)。effort が None なら `create_session` に渡さない。"""
    model, effort = COMMON_FLOWS.get(flow, (DEFAULT_MODEL, None))
    model_rows, notes, _ = _repo_rows(MODEL_HEADING, MODEL_IDS, flows=COMMON_FLOWS)
    model = model_rows.get(flow, model)
    effort_rows, effort_notes, has_bullets = _repo_rows(EFFORT_HEADING, EFFORTS)
    notes += effort_notes
    if _lines(EFFORT_HEADING) is not None and not has_bullets:
        notes.append(f"書き損じ: {DISPATCH_DOC} の『## {EFFORT_HEADING}』の見出しに箇条書きの行が無い（承認表の下に添える）")
    effort = effort_rows.get(flow, effort)
    if effort is None:
        notes.append(f"effort: `{flow}` はどの表にも無いので渡さない（承認表の effort は `—`。表の下に「表に無いので既定」と添える）")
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
