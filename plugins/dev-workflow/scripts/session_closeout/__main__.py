"""CLI（締めの判定。先頭の語 `counterpart` / `events` / `gate` / `self-archive` / `roundtrip` / `trigger-name` で別の問い合わせになる → counterpart.py / events.py / gate.py / self_archive.py）:
`session_closeout.sh <list_sessions の結果ファイル（取得順）>... [--session <get_session の結果ファイル>]... [--issue N ...] [--repo owner/repo]`。

終了コード: 0 = 判定を出した（`gate` は通る）/ 4 = `gate` が止まる / 1 = 入力・通信の失敗。
`counterpart` / `gate` / `self-archive` は 2 = 呼び足しが要る（stdout の `call <tool> <json>` 行と `rerun --cursor` 行 → loop.py）。
先頭の語が無い既定の問い合わせだけは、2 = ページが足りない（次の `after_id` を stderr に出す）/
1 = list_sessions の行に session_context が無く、get_session での補完が要る（id を stderr に出す）。
GitHub は環境の GH_TOKEN（無ければ GITHUB_TOKEN）で REST を直接読む（gh CLI には依存しない）。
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
from .bundles import (CLOSEOUT_LIST_SESSIONS_LIMIT, EXIT_INCOMPLETE, STOP_AFTER_ARCHIVED_SESSIONS, Grouping, ListingIncomplete,
                      bucket_short, group, issue_branch, needs_context_message, read_listing, validate_buckets)
from .judge import IssueState, PullRequest, Verdict, judge, judge_pr

_GH_API = "https://api.github.com"

Fetch = Callable[[int], IssueState]
FetchPr = Callable[[int], PullRequest]


def _gh_get(path: str, token: str) -> Any:
    req = urllib.request.Request(
        _GH_API + path,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def github_fetcher(repo: str, token: str) -> Fetch:
    owner = repo.split("/")[0]

    def fetch(issue: int) -> IssueState:
        info = _gh_get(f"/repos/{repo}/issues/{issue}", token)
        query = urllib.parse.urlencode({"head": f"{owner}:{issue_branch(issue)}", "state": "all", "per_page": 100})
        prs = [
            PullRequest(number=p["number"], state=p["state"], merged=p.get("merged_at") is not None, draft=p["draft"])
            for p in _gh_get(f"/repos/{repo}/pulls?{query}", token)
        ]
        return IssueState(state=info["state"], prs=prs, created_at=info.get("created_at"))

    return fetch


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


def main(argv: list[str] | None = None, fetch: Fetch | None = None, fetch_pr: FetchPr | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in[:1] == ["counterpart"]:
        from .counterpart import run as run_counterpart

        return run_counterpart(args_in[1:])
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
    if args_in[:1] == ["gate"]:
        from .gate import run as run_gate

        return run_gate(args_in[1:], (lambda _repo: fetch) if fetch else _github_from_env)
    ap = argparse.ArgumentParser(prog="session_closeout.sh", description=__doc__)
    ap.add_argument("pages", nargs="+", type=Path, help="list_sessions の結果ファイル（取得順）")
    ap.add_argument("--issue", type=int, action="append", help="対象を絞る issue 番号（複数可）")
    ap.add_argument("--pr", type=int, action="append", help="対象を絞る PR 番号（issue を持たない PR の `pr-<番号>` タグ。複数可）")
    ap.add_argument("--self-id", default=_default_self_id(), help="除外する自分の session id（既定は環境変数から）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--session", action="append", type=Path, default=[],
                    help="get_session の結果ファイル（要補完の id ごとに 1 つ。複数可）")
    ap.add_argument("--format", choices=["table", "json"], default="table")
    args = ap.parse_args(args_in)

    try:
        repo = args.repo or _default_repo()
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1

    try:
        pages, truncated = read_listing(args.pages, args.session, limit=CLOSEOUT_LIST_SESSIONS_LIMIT)
        validate_buckets(pages)
    except ListingIncomplete as e:
        print(e, file=sys.stderr)
        return EXIT_INCOMPLETE
    except (OSError, ValueError) as e:
        print(f"結果ファイルを読めない: {e}", file=sys.stderr)
        return 1
    grouping = group(pages, args.self_id, set(args.issue) if args.issue else None, repo,
                     truncated_after=STOP_AFTER_ARCHIVED_SESSIONS if truncated else None,
                     prs=set(args.pr) if args.pr else None)
    if grouping.needs_context:
        print(needs_context_message(grouping.needs_context), file=sys.stderr)
        return 1
    states: dict[int, IssueState] = {}
    verdicts: dict[int, Verdict] = {}
    prs: dict[int, PullRequest] = {}
    pr_verdicts: dict[int, Verdict] = {}
    try:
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
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    render = _render_json if args.format == "json" else _render_table
    print(render(grouping, states, verdicts, prs, pr_verdicts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
