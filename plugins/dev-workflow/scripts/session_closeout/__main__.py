"""CLI（締めの判定。先頭の語 `counterpart` / `events` / `gate` / `dispatch-record` / `self-archive` / `roundtrip` / `threads` / `trigger-name` / `trim-hook` で別の問い合わせになる → counterpart.py / events.py / gate.py / dispatch_record.py / self_archive.py / threads.py / trim_hook.py）:
`session_closeout.sh [--issue N ...] [--pr N ...] [--repo owner/repo] [--cursor <uuid>]`。

既定ではセッションの記録（jsonl）から `list_sessions` / `get_session` の結果を読み、足りなければ `call <tool> <json>` 行で呼び足しを頼む
（→ loop.py。ページの続きも `session_context` の補完も同じ）。結果ファイル（`list_sessions` を取得順に、`--session` に `get_session`）を渡す入口は、
記録を読めないとき（サブエージェントの中など）の予備で、呼び足しは `call` 行と `append-file` になる。
終了コード: 0 = 判定を出した / 2 = 呼び足しが要る（stdout の `call` 行と `rerun --cursor` 行） / 1 = 入力・通信の失敗・人へ渡す。
GitHub は環境の GH_TOKEN（無ければ GITHUB_TOKEN）で REST を直接読む（gh CLI には依存しない）。書くのは `dispatch-record` の issue コメント 1 件だけ（判断 0019）。
対象リポは `--repo`、無ければ `git remote origin`。呼び出しは各リポの中継スクリプト経由（許可ルールが固定パスを指すため）。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from .bundles import (CLOSEOUT_LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS, Grouping, Page, bucket_short,
                      fill_session_context, group, is_truncated, load_pages, next_after_id, validate_buckets)
from . import github
from .dispatch_record import Post
from .github import Fetch, FetchPr
from .judge import IssueState, PullRequest, Verdict, judge, judge_pr
from .listing import read_details, read_pages
from .launch import Env, declare_common, launch
from .threads import ReviewThread
from .loop import Report, Results, Solve, open_results


def _issue_fetcher(repo: str) -> Fetch:
    return github.issue_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _pr_fetcher(repo: str) -> FetchPr:
    return github.pr_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _threads_fetcher(repo: str) -> Callable[[int], list[ReviewThread]]:
    return github.threads_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _poster(repo: str) -> Post:
    return github.poster(repo, github.token_from_env(), api=github.api_from_env())


def _render_table(grouping: Grouping, states: dict[int, IssueState], verdicts: dict[int, Verdict],
                  prs: dict[int, PullRequest], pr_verdicts: dict[int, Verdict]) -> str:
    lines = ["| 束 | 判定 | 理由 | issue | PR | セッション（役割 / status_bucket） |", "|---|---|---|---|---|---|"]
    for n, sessions in grouping.bundles.items():
        st, v = states[n], verdicts[n]
        pr_text = ", ".join(f"#{p.number}({'merged' if p.merged else p.state})" for p in st.prs) or "無し"
        sess = "<br>".join(f"{s.id}（{s.role(n)} / {bucket_short(s.bucket)}）" for s in sessions)
        lines.append(f"| #{n} | {v.kind} | {v.reason} | {st.state} | {pr_text} | {sess} |")
    for n, sessions in grouping.pr_bundles.items():
        pr, v = prs[n], pr_verdicts[n]
        sess = "<br>".join(f"{s.id}（{s.role_on(pr.head)} / {bucket_short(s.bucket)}）" for s in sessions)
        lines.append(f"| PR #{n} | {v.kind} | {v.reason} | 無し | #{n}({'merged' if pr.merged else pr.state}) | {sess} |")
    lines.append("")
    lines.append(f"archive 済み（除外）: {grouping.archived} 件")
    if grouping.truncated_after:
        lines.append(f"打ち切り: archive 済みの行が末尾から {grouping.truncated_after} 件続いたので、それ以降は引いていない")
    for s, reason in grouping.excluded:
        lines.append(f"対象外: {s.id} — {reason}")
    return "\n".join(lines)


def _render_json(grouping: Grouping, states: dict[int, IssueState], verdicts: dict[int, Verdict],
                 prs: dict[int, PullRequest], pr_verdicts: dict[int, Verdict]) -> str:
    out = {
        "bundles": [
            {
                "issue": n,
                "issue_state": states[n].state,
                "prs": [asdict(p) for p in states[n].prs],
                "verdict": asdict(verdicts[n]),
                "sessions": [{"id": s.id, "role": s.role(n), "status": s.status, "bucket": s.bucket,
                              "revision": s.revision, "title": s.title} for s in sessions],
            }
            for n, sessions in grouping.bundles.items()
        ],
        "pr_bundles": [
            {
                "pr": n,
                "pr_state": asdict(prs[n]),
                "verdict": asdict(pr_verdicts[n]),
                "sessions": [{"id": s.id, "role": s.role_on(prs[n].head), "status": s.status, "bucket": s.bucket,
                              "revision": s.revision, "title": s.title} for s in sessions],
            }
            for n, sessions in grouping.pr_bundles.items()
        ],
        "archived": grouping.archived,
        "truncated_after_archived_sessions": grouping.truncated_after,
        "excluded": [{"id": s.id, "reason": r} for s, r in grouping.excluded],
    }
    return json.dumps(out, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None, fetch: Fetch | None = None, fetch_pr: FetchPr | None = None, post: Post | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in[:1] == ["counterpart"]:
        from .counterpart import run as run_counterpart

        return run_counterpart(args_in[1:])
    if args_in[:1] == ["threads"]:
        from .threads import run as run_threads

        return run_threads(args_in[1:], _threads_fetcher)
    if args_in[:1] == ["trim-hook"]:
        from .trim_hook import run as run_trim_hook

        return run_trim_hook(args_in[1:])
    if args_in[:1] == ["list-call"]:
        from .list_call import run as run_list_call

        return run_list_call(args_in[1:])
    if args_in[:1] == ["self-archive"]:
        from .self_archive import run as run_self_archive

        return run_self_archive(args_in[1:])
    if args_in[:1] == ["roundtrip"]:
        from .roundtrip import run as run_roundtrip

        return run_roundtrip(args_in[1:])
    if args_in[:1] == ["trigger-name"]:
        from .triggers import run as run_trigger_name

        return run_trigger_name(args_in[1:])
    if args_in[:1] == ["events"]:
        from .events import run as run_events

        return run_events(args_in[1:])
    if args_in[:1] == ["dispatch-record"]:
        from .dispatch_record import run as run_dispatch_record

        return run_dispatch_record(args_in[1:], (lambda _repo: post) if post else _poster)
    if args_in[:1] == ["gate"]:
        from .gate import run as run_gate

        return run_gate(args_in[1:], (lambda _repo: fetch) if fetch else _issue_fetcher)
    ap = argparse.ArgumentParser(prog="session_closeout.sh", description=__doc__)
    ap.add_argument("pages", nargs="*", type=Path, help="list_sessions の結果ファイル（取得順）。記録を読めないときの予備。渡さなければ記録から読む")
    ap.add_argument("--issue", type=int, action="append", help="対象を絞る issue 番号（複数可）")
    ap.add_argument("--pr", type=int, action="append", help="対象を絞る PR 番号（issue を持たない PR の `pr-<番号>` タグ。複数可）")
    ap.add_argument("--session", action="append", type=Path, default=[],
                    help="get_session の結果ファイル（予備。要補完の id ごとに 1 つ。複数可）")
    ap.add_argument("--format", choices=["table", "json"], default="table")
    declare_common(ap, self_id_help="除外する自分の session id（既定は環境変数から）")
    args = ap.parse_args(args_in)

    def setup(env: Env) -> tuple[Results, Solve]:
        repo = env.repo
        if args.pages:
            next_after_id(load_pages(args.pages))  # ファイル渡しは、ページの順序の誤りをここで止める
        results = open_results(args.pages, args.session, None, args.cursor)
        render = _render_json if args.format == "json" else _render_table
        return results, lambda r: Report(_solve(r, args, repo, env.self_id, fetch=fetch, fetch_pr=fetch_pr, render=render))

    return launch(args, setup)


def _solve(results: Results, args: argparse.Namespace, repo: str, self_id: str | None, *, fetch: Fetch | None,
           fetch_pr: FetchPr | None, render: Callable[..., str]) -> str:
    """ページを先頭から読み、束ねて、issue / PR の状態で判定した表を返す。足りない結果は `Ask`（→ loop.py）。

    GitHub は、MCP の結果（ページと `get_session`）が揃った後にだけ読む（`loop.py` の「純粋関数」の例外）。"""
    pages = read_pages(results, None, limit=CLOSEOUT_LIST_SESSIONS_LIMIT)
    validate_buckets(pages)
    truncated = is_truncated(pages, STOP_AFTER_ARCHIVED_SESSIONS)
    only_issues, only_prs = (set(args.issue) if args.issue else None), (set(args.pr) if args.pr else None)
    truncated_after = STOP_AFTER_ARCHIVED_SESSIONS if truncated else None

    def regroup(p: list[Page]) -> Grouping:
        return group(p, self_id, only_issues, repo, truncated_after=truncated_after, prs=only_prs)

    grouping = regroup(pages)
    if grouping.needs_context:
        grouping = regroup(fill_session_context(pages, read_details(results, grouping.needs_context)))
    states: dict[int, IssueState] = {}
    verdicts: dict[int, Verdict] = {}
    prs: dict[int, PullRequest] = {}
    pr_verdicts: dict[int, Verdict] = {}
    get = fetch or _issue_fetcher(repo)
    for n, sessions in grouping.bundles.items():
        states[n] = get(n)
        verdicts[n] = judge(sessions, states[n])
    if grouping.pr_bundles:
        get_pr = fetch_pr or _pr_fetcher(repo)
        for n, sessions in grouping.pr_bundles.items():
            prs[n] = get_pr(n)
            pr_verdicts[n] = judge_pr(sessions, prs[n])
    return render(grouping, states, verdicts, prs, pr_verdicts)


if __name__ == "__main__":
    sys.exit(main())
