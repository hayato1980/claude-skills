"""CLI（締めの判定）。先頭の語で別の問い合わせになり、語が無ければ既定の締めになる
（`counterpart` → counterpart.py / `events` → events.py / `gate` → gate.py / `dispatch-record` → dispatch_record.py / `self-archive` → self_archive.py /
`roundtrip` → roundtrip.py / `body-check` → body_check.py / `threads` → threads.py / `trim-hook` → trim_hook.py / `record-hook` → record_hook.py / 語なし → closeout.py）。

どの問い合わせも、GitHub の読み書きは port.GitHub（本物は github.py の adapter。token は github.py が読む）を通す。対象リポは `--repo`、無ければ `git remote origin`。
呼び出しは各リポの中継スクリプト経由（許可ルールが固定パスを指すため）。サブコマンドごとの引数・終了コードは、それぞれの `--help` が正本。
"""

from __future__ import annotations

import sys
from collections.abc import Callable

from .github import from_env
from .port import GitHub


def main(argv: list[str] | None = None, github: GitHub | None = None) -> int:
    """`github` を渡すと、対象リポを問わず、その port を全サブコマンドが使う（テストの差し替えの口。本番は渡さず、環境の token で `from_env`）。"""
    make_github: Callable[[str], GitHub] = (lambda _repo: github) if github is not None else from_env
    args_in = sys.argv[1:] if argv is None else argv
    if args_in[:1] == ["counterpart"]:
        from .counterpart import run as run_counterpart

        return run_counterpart(args_in[1:])
    if args_in[:1] == ["body-check"]:
        from .body_check import run as run_body_check

        return run_body_check(args_in[1:], make_github)
    if args_in[:1] == ["threads"]:
        from .threads import run as run_threads

        return run_threads(args_in[1:], make_github)
    if args_in[:1] == ["trim-hook"]:
        from .trim_hook import run as run_trim_hook

        return run_trim_hook(args_in[1:])
    if args_in[:1] == ["record-hook"]:
        from .record_hook import run as run_record_hook

        return run_record_hook(sys.stdin.read(), make_github)
    if args_in[:1] == ["self-archive"]:
        from .self_archive import run as run_self_archive

        return run_self_archive(args_in[1:])
    if args_in[:1] == ["roundtrip"]:
        from .roundtrip import run as run_roundtrip

        return run_roundtrip(args_in[1:], make_github)
    if args_in[:1] == ["events"]:
        from .events import run as run_events

        return run_events(args_in[1:])
    if args_in[:1] == ["dispatch-record"]:
        from .dispatch_record import run as run_dispatch_record

        return run_dispatch_record(args_in[1:], make_github)
    if args_in[:1] == ["gate"]:
        from .gate import run as run_gate

        return run_gate(args_in[1:], make_github)
    from .closeout import run as run_closeout

    return run_closeout(args_in, make_github)


if __name__ == "__main__":
    sys.exit(main())
