"""CLI（締めの判定。先頭の語 `counterpart` / `events` / `gate` / `dispatch-record` / `self-archive` / `roundtrip` / `trigger-name` / `trim-hook` で別の問い合わせになる → counterpart.py / events.py / gate.py / dispatch_record.py / self_archive.py / trim_hook.py）:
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
import os
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .environment import default_repo as _default_repo, default_self_id as _default_self_id
from .bundles import (CLOSEOUT_LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS, Grouping, Page, bucket_short,
                      fill_session_context, group, is_truncated, issue_branch, load_pages, next_after_id, validate_buckets)
from .dispatch_record import Post, parse as parse_records
from .judge import DispatchRecord, IssueState, PullRequest, Verdict, judge, judge_pr
from .listing import read_details, read_pages
from .loop import EXIT_HANDOFF, Handoff, Report, Results, drive, open_results

_GH_API = "https://api.github.com"
COMMENTS_PER_PAGE = 100

Fetch = Callable[[int], IssueState]
FetchPr = Callable[[int], PullRequest]


def _gh_request(path: str, token: str, data: dict[str, Any] | None = None) -> Any:
    """GitHub REST の呼び出し 1 本（`data` があれば POST）。読みも書きもここを通す。"""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    if data is not None:
        headers["Content-Type"] = "application/json"  # 無いと urllib が form-urlencoded を補い、GitHub が 415 を返す
    req = urllib.request.Request(
        _GH_API + path,
        data=json.dumps(data).encode() if data is not None else None,
        method="POST" if data is not None else "GET",
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def _gh_get(path: str, token: str) -> Any:
    return _gh_request(path, token)


def github_fetcher(repo: str, token: str) -> Fetch:
    owner = repo.split("/")[0]

    def fetch(issue: int) -> IssueState:
        info = _gh_get(f"/repos/{repo}/issues/{issue}", token)
        query = urllib.parse.urlencode({"head": f"{owner}:{issue_branch(issue)}", "state": "all", "per_page": 100})
        prs = [
            PullRequest(number=p["number"], state=p["state"], merged=p.get("merged_at") is not None, draft=p["draft"])
            for p in _gh_get(f"/repos/{repo}/pulls?{query}", token)
        ]
        return IssueState(state=info["state"], prs=prs, created_at=info.get("created_at"), records=tuple(_records(repo, issue, token)))

    return fetch


def _records(repo: str, issue: int, token: str) -> list[DispatchRecord]:
    """issue のコメントにある dispatch の記録（古い順）。コメントは 100 件ずつ、尽きるまで読む。"""
    found: list[DispatchRecord] = []
    page = 1
    while True:
        comments = _gh_get(f"/repos/{repo}/issues/{issue}/comments?per_page={COMMENTS_PER_PAGE}&page={page}", token)
        for c in comments:
            found += parse_records(c.get("body") or "")
        if len(comments) < COMMENTS_PER_PAGE:
            return found
        page += 1


def github_poster(repo: str, token: str) -> Post:
    def post(issue: int, body: str) -> None:
        _gh_request(f"/repos/{repo}/issues/{issue}/comments", token, {"body": body})

    return post


def github_pr_fetcher(repo: str, token: str) -> FetchPr:
    def fetch(number: int) -> PullRequest:
        p = _gh_get(f"/repos/{repo}/pulls/{number}", token)
        return PullRequest(number=p["number"], state=p["state"], merged=p.get("merged_at") is not None,
                           draft=p["draft"], head=p["head"]["ref"])

    return fetch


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


def _github_token() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("GH_TOKEN（または GITHUB_TOKEN）が未設定です。")
    return token


def _github_from_env(repo: str) -> Fetch:
    return github_fetcher(repo, _github_token())


def _github_pr_from_env(repo: str) -> FetchPr:
    return github_pr_fetcher(repo, _github_token())


def main(argv: list[str] | None = None, fetch: Fetch | None = None, fetch_pr: FetchPr | None = None, post: Post | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in[:1] == ["counterpart"]:
        from .counterpart import run as run_counterpart

        return run_counterpart(args_in[1:])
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

        return run_dispatch_record(args_in[1:], (lambda _repo: post) if post else (lambda repo: github_poster(repo, _github_token())))
    if args_in[:1] == ["gate"]:
        from .gate import run as run_gate

        return run_gate(args_in[1:], (lambda _repo: fetch) if fetch else _github_from_env)
    ap = argparse.ArgumentParser(prog="session_closeout.sh", description=__doc__)
    ap.add_argument("pages", nargs="*", type=Path, help="list_sessions の結果ファイル（取得順）。記録を読めないときの予備。渡さなければ記録から読む")
    ap.add_argument("--issue", type=int, action="append", help="対象を絞る issue 番号（複数可）")
    ap.add_argument("--pr", type=int, action="append", help="対象を絞る PR 番号（issue を持たない PR の `pr-<番号>` タグ。複数可）")
    ap.add_argument("--self-id", default=_default_self_id(), help="除外する自分の session id（既定は環境変数から）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--session", action="append", type=Path, default=[],
                    help="get_session の結果ファイル（予備。要補完の id ごとに 1 つ。複数可）")
    ap.add_argument("--cursor", help="記録の起点（直前の `rerun --cursor <uuid>` が出した値）。初回は付けない（記録の最後のイベントを起点にする）")
    ap.add_argument("--format", choices=["table", "json"], default="table")
    args = ap.parse_args(args_in)

    try:
        repo = args.repo or _default_repo()
        if args.pages:
            next_after_id(load_pages(args.pages))  # ファイル渡しは、ページの順序の誤りをここで止める
        results, _ = open_results(args.pages, args.session, None, args.cursor)
    except (OSError, ValueError, Handoff) as e:
        print(e, file=sys.stderr)
        return EXIT_HANDOFF
    render = _render_json if args.format == "json" else _render_table
    return drive(lambda r: Report(_solve(r, args, repo, fetch=fetch, fetch_pr=fetch_pr, render=render)), results)


def _solve(results: Results, args: argparse.Namespace, repo: str, *, fetch: Fetch | None,
           fetch_pr: FetchPr | None, render: Callable[..., str]) -> str:
    """ページを先頭から読み、束ねて、issue / PR の状態で判定した表を返す。足りない結果は `Ask`（→ loop.py）。

    GitHub は、MCP の結果（ページと `get_session`）が揃った後にだけ読む（`loop.py` の「純粋関数」の例外）。"""
    pages = read_pages(results, None, limit=CLOSEOUT_LIST_SESSIONS_LIMIT)
    validate_buckets(pages)
    truncated = is_truncated(pages, STOP_AFTER_ARCHIVED_SESSIONS)
    only_issues, only_prs = (set(args.issue) if args.issue else None), (set(args.pr) if args.pr else None)
    truncated_after = STOP_AFTER_ARCHIVED_SESSIONS if truncated else None

    def regroup(p: list[Page]) -> Grouping:
        return group(p, args.self_id, only_issues, repo, truncated_after=truncated_after, prs=only_prs)

    grouping = regroup(pages)
    if grouping.needs_context:
        grouping = regroup(fill_session_context(pages, read_details(results, grouping.needs_context)))
    states: dict[int, IssueState] = {}
    verdicts: dict[int, Verdict] = {}
    prs: dict[int, PullRequest] = {}
    pr_verdicts: dict[int, Verdict] = {}
    get = fetch or _github_from_env(repo)
    for n, sessions in grouping.bundles.items():
        try:
            states[n] = get(n)
        except (OSError, KeyError, json.JSONDecodeError) as e:
            raise ValueError(f"#{n} の issue / PR を取れない: {type(e).__name__}: {e}") from e
        verdicts[n] = judge(sessions, states[n])
    if grouping.pr_bundles:
        get_pr = fetch_pr or _github_pr_from_env(repo)
        for n, sessions in grouping.pr_bundles.items():
            try:
                prs[n] = get_pr(n)
            except (OSError, KeyError, json.JSONDecodeError) as e:
                raise ValueError(f"PR #{n} を取れない: {type(e).__name__}: {e}") from e
            pr_verdicts[n] = judge_pr(sessions, prs[n])
    return render(grouping, states, verdicts, prs, pr_verdicts)


if __name__ == "__main__":
    sys.exit(main())
