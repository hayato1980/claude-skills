"""`gate`: issue を子のセッションへ払い出してよいかを判定する（create-ccw-session の払い出す前の門）。

既定ではセッションの記録（jsonl）から MCP の結果を読み、足りなければ `call` 行で呼び足しを頼む（→ loop.py。ページの続きも `get_session` も同じ）。
結果ファイルを渡す入口は、記録を読めないとき（サブエージェントの中など）の予備。
標準出力: 通るなら `pass`。止まるなら 1 行ずつ `stop <コード> <理由>`（複数の理由が重なれば全部出す）。呼び足しは `call <tool> <json>` と `rerun --cursor <uuid>`（ファイル渡しは `append-file`）。
終了コード: 0 = 通る / 4 = 止まる / 2 = 呼び足しが要る / 1 = 入力・通信の失敗・人へ渡す。
`--since` を渡さなければ、対象の issue（PR 番号でも同じ）の `created_at` を GitHub の REST から取る。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

from dataclasses import dataclass
from datetime import datetime

from . import results as results_mod
from .bundles import (SourceRef, bucket_short, fill_session_context, group, issue_branch, parse_timestamp, session_from,
                      validate_buckets)
from .counterpart import read_pages
from .environment import default_repo, default_self_id
from .judge import IssueState
from .loop import EXIT_HANDOFF, Ask, FileResults, Handoff, Need, Results, Stop, TranscriptResults, Verdict, drive

# 実装の PR が出たあとに払い出すので、マージ済み PR があっても spec とはみなさない。
# 重複の判定も別規則: レビュー側は push しない（`claude/issue-<番号>` へ push するのは修正側だけ）ので、同じフローの重複だけを見る。
REVIEW_FLOW = "review-dialogue"


def find_skills(flow: str) -> list[Path]:
    """フロー語の SKILL.md を、対象リポの `.claude/skills/` と導入済みプラグインのキャッシュから探す。"""
    repo_root = Path(os.environ.get("SESSION_CLOSEOUT_REPO_ROOT") or ".")
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    found = [p for p in [repo_root / ".claude" / "skills" / flow / "SKILL.md"] if p.is_file()]
    # プラグイン側はパスにバージョンとカテゴリが入るので、skills/ の下を深さ指定なしで探す。
    found += [p for p in (config / "plugins" / "cache").rglob("SKILL.md") if p.parent.name == flow and "skills" in p.parts]
    return found


def invocation_disabled(skill: Path) -> bool:
    """frontmatter（先頭の `---` で囲んだ範囲）に `disable-model-invocation: true` があるか。本文の同じ語は数えない。"""
    lines = skill.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            return False
        if line.split("#")[0].replace('"', "").replace("'", "").split() == ["disable-model-invocation:", "true"]:
            return True
    return False


@dataclass(frozen=True)
class Options:
    issue: int
    flow: str
    repo: str
    self_id: str
    since: datetime | None
    allow_duplicate: bool
    state: IssueState | None  # spec の判定に使う（`--allow-spec` とレビューのフローでは取らない）


def solve(results: Results, o: Options) -> Verdict | Stop | list[Need]:
    pages = read_pages(results, o.since)
    validate_buckets(pages)
    grouping = group(pages, o.self_id, {o.issue}, o.repo)
    if grouping.needs_context:
        wanted = [Need("get_session", {"session_id": s.id}) for s in grouping.needs_context]
        details: dict[str, SourceRef] = {}
        missing = []
        for need in wanted:
            body = results.get(need)
            if body is None:
                missing.append(need)
                continue
            assert isinstance(body, results_mod.SessionDetail)
            d = session_from(body)
            details[d.id] = SourceRef(d.repo_url, d.revision)
        if missing:
            raise Ask(missing)
        pages = fill_session_context(pages, details)
        grouping = group(pages, o.self_id, {o.issue}, o.repo)
    stops = _stops(grouping.bundles.get(o.issue, []), o)
    return Stop(tuple(stops)) if stops else Verdict("pass")


def _stops(sessions: list, o: Options) -> list[str]:
    stops: list[str] = []
    skills = find_skills(o.flow)
    if not skills:
        stops.append(f"stop flow-not-found フロー語 `{o.flow}` の SKILL.md が見つからない（近い語に読み替えず、オーナーに聞き返す）")
    elif any(invocation_disabled(p) for p in skills):
        stops.append(f"stop flow-not-invocable フロー語 `{o.flow}` は disable-model-invocation: true で、子が Skill ツールから呼べない"
                     "（近い語に読み替えず、オーナーに聞き返す）")
    if not o.allow_duplicate:
        for s in sessions:
            if o.flow == REVIEW_FLOW:
                duplicate = o.flow in s.tags
                what = "同じ issue・同じフローのセッション"
            else:
                # 修正側（push する側）は、フロー語が違っても同じ `claude/issue-<番号>` に push する。
                duplicate = o.flow in s.tags or not s.reviews(issue_branch(o.issue))
                what = "同じ issue の修正側（push する側）または同じフローのセッション"
            if duplicate:
                stops.append(f"stop duplicate-session {what} {s.id}（{bucket_short(s.bucket)}）が残っている"
                             "（引き継ぐ・止めて新しく立てる・そのまま進める、をオーナーに聞く）")
    if o.state and o.state.state == "open" and any(p.merged for p in o.state.prs):
        merged = ", ".join(f"#{p.number}" for p in o.state.prs if p.merged)
        stops.append(f"stop spec-issue open な issue にマージ済み PR（{merged}）がある。spec とみなして払い出さない。"
                     "残りを `/to-tickets` で割ってから、割ったチケットを払い出す"
                     "（オーナーが「このまま払い出す」と明示したときだけ --allow-spec で通す）")
    return stops


def run(argv: list[str], make_fetch: Callable[[str], Callable[[int], IssueState]]) -> int:
    """`make_fetch` は対象リポ（owner/repo）から issue の取得関数を作る（入口が渡す。GitHub に触るのは入口側）。"""
    ap = argparse.ArgumentParser(prog="session_closeout.sh gate", description=__doc__)
    ap.add_argument("pages", nargs="*", type=Path, help="list_sessions の結果ファイル（取得順）。記録を読めないときの予備。渡さなければ記録から読む")
    ap.add_argument("--issue", type=int, required=True, help="払い出す issue 番号")
    ap.add_argument("--flow", required=True, help="フロー語（プラグイン名の接頭辞なし）")
    ap.add_argument("--self-id", default=default_self_id(), help="除外する自分の session id（既定は環境変数から）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--allow-spec", action="store_true",
                    help="マージ済み PR を持つ open な issue（spec の形）をオーナーが「このまま払い出す」と明示したとき")
    ap.add_argument("--allow-duplicate", action="store_true",
                    help="同じ issue の重複セッション（修正側＝push する側、またはレビューの同じフロー）が走っていると聞いたうえで、オーナーが「そのまま進める」と明示したとき")
    ap.add_argument("--session", action="append", type=Path, default=[], help="get_session の結果ファイル（予備）")
    ap.add_argument("--since", help="払い出す issue の作成時刻（ISO 8601）の上書き。無ければ GitHub の issue の `created_at` を使う。"
                    "読んだ最も古い行がこれより前に届いたら、続きのページを読まずに判定する（重複セッションは issue より前には作られない）")
    ap.add_argument("--cursor", help="記録の起点（直前の `rerun --cursor <uuid>` が出した値）。初回は付けない（記録の最後のイベントを起点にする）")
    args = ap.parse_args(argv)
    try:
        repo = args.repo or default_repo()
        if not args.self_id:
            raise ValueError("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
                             "自分の除外が黙って無効になるので止める")
        since = parse_timestamp(args.since) if args.since else None
        state: IssueState | None = None
        if since is None or (not args.allow_spec and args.flow != REVIEW_FLOW):
            try:
                state = make_fetch(repo)(args.issue)
            except (OSError, KeyError, json.JSONDecodeError) as e:
                raise ValueError(f"#{args.issue} の issue / PR を取れない: {type(e).__name__}: {e}") from e
            if since is None and state.created_at:
                since = parse_timestamp(state.created_at)
        from_files = bool(args.pages or args.session)
        results: Results
        if from_files:
            results = FileResults(args.pages, args.session)
        else:
            session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
            if not session_id:
                raise ValueError("環境変数 CLAUDE_CODE_SESSION_ID が未設定（セッションの中で呼ぶ。結果ファイルを渡す予備の入口もある）")
            results = TranscriptResults.from_record(session_id, args.cursor)
    except (ValueError, Handoff) as e:
        print(e, file=sys.stderr)
        return EXIT_HANDOFF
    # spec の判定は払い出すフローだけ（レビューは、実装の PR が出たあとに払い出すのでマージ済み PR があっても spec ではない）。
    spec_state = None if args.allow_spec or args.flow == REVIEW_FLOW else state
    o = Options(args.issue, args.flow, repo, args.self_id, since, args.allow_duplicate, spec_state)
    return drive(lambda r: solve(r, o), results)
