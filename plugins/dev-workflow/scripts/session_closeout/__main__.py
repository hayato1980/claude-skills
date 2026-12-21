"""CLI（締めの判定）。先頭の語で別の問い合わせになり、語が無ければ既定の締めになる
（`counterpart` → counterpart.py / `events` → events.py / `gate` → gate.py / `dispatch-record` → dispatch_record.py / `self-archive` → self_archive.py /
`roundtrip` → roundtrip.py / `body-check` → body_check.py / `threads` → threads.py / `trigger-name` → triggers.py / `trim-hook` → trim_hook.py / `record-hook` → record_hook.py / 語なし → closeout.py）。

どの問い合わせも、GitHub の読み書きは github.py の adapter が行う（token と書くものは github.py）。対象リポは `--repo`、無ければ `git remote origin`。
呼び出しは各リポの中継スクリプト経由（許可ルールが固定パスを指すため）。サブコマンドごとの引数・終了コードは、それぞれの `--help` が正本。
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import TypeVar

from . import github
from .body_check import FetchBody
from .dispatch_record import Post
from .github import Fetch, FetchPr
from .threads import FetchThreads


def _issue_fetcher(repo: str) -> Fetch:
    return github.issue_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _pr_fetcher(repo: str) -> FetchPr:
    return github.pr_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _threads_fetcher(repo: str) -> FetchThreads:
    return github.threads_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _body_fetcher(repo: str) -> FetchBody:
    return github.body_fetcher(repo, github.token_from_env(), api=github.api_from_env())


def _poster(repo: str) -> Post:
    return github.poster(repo, github.token_from_env(), api=github.api_from_env())


T = TypeVar("T")


def _injected_or(injected: T | None, default: Callable[[str], T]) -> Callable[[str], T]:
    """差し込まれた関数があれば、対象リポを問わずそれを返す factory にする。無ければ既定（本物の GitHub）の factory。"""
    return (lambda _repo: injected) if injected is not None else default


def main(argv: list[str] | None = None, fetch: Fetch | None = None, fetch_pr: FetchPr | None = None, post: Post | None = None,
         fetch_threads: FetchThreads | None = None, fetch_body: FetchBody | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    if args_in[:1] == ["counterpart"]:
        from .counterpart import run as run_counterpart

        return run_counterpart(args_in[1:])
    if args_in[:1] == ["body-check"]:
        from .body_check import run as run_body_check

        return run_body_check(args_in[1:], _injected_or(fetch_body, _body_fetcher))
    if args_in[:1] == ["threads"]:
        from .threads import run as run_threads

        return run_threads(args_in[1:], _injected_or(fetch_threads, _threads_fetcher))
    if args_in[:1] == ["trim-hook"]:
        from .trim_hook import run as run_trim_hook

        return run_trim_hook(args_in[1:])
    if args_in[:1] == ["record-hook"]:
        from .record_hook import run as run_record_hook

        return run_record_hook(sys.stdin.read(), _injected_or(post, _poster))
    if args_in[:1] == ["self-archive"]:
        from .self_archive import run as run_self_archive

        return run_self_archive(args_in[1:])
    if args_in[:1] == ["roundtrip"]:
        from .roundtrip import run as run_roundtrip

        return run_roundtrip(args_in[1:], _injected_or(fetch_threads, _threads_fetcher))
    if args_in[:1] == ["trigger-name"]:
        from .triggers import run as run_trigger_name

        return run_trigger_name(args_in[1:])
    if args_in[:1] == ["events"]:
        from .events import run as run_events

        return run_events(args_in[1:])
    if args_in[:1] == ["dispatch-record"]:
        from .dispatch_record import run as run_dispatch_record

        return run_dispatch_record(args_in[1:], _injected_or(post, _poster))
    if args_in[:1] == ["gate"]:
        from .gate import run as run_gate

        return run_gate(args_in[1:], _injected_or(fetch, _issue_fetcher))
    from .closeout import run as run_closeout

    return run_closeout(args_in, _injected_or(fetch, _issue_fetcher), _injected_or(fetch_pr, _pr_fetcher))


if __name__ == "__main__":
    sys.exit(main())
