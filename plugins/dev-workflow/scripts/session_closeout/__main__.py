"""CLI（締めの判定）。先頭の語が `SUBCOMMANDS` にあれば別の問い合わせ（語と同じ名前のモジュール。`-` は `_`）になり、無ければ既定の締め（closeout.py）になる。

どの問い合わせも、GitHub の読み書きは port.GitHub（本物は github.py の adapter。token は github.py が読む）を通す。対象リポは `--repo`、無ければ `git remote origin`。
呼び出しは各リポの中継スクリプト経由（許可ルールが固定パスを指すため）。サブコマンドごとの引数・終了コードは、それぞれの `--help` が正本。
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from importlib import import_module

from .github import from_env
from .port import GitHub


Make = Callable[[str], GitHub]
# サブコマンドの `run` へ渡すもの。
Inputs = Callable[[list[str], Make], tuple[object, ...]]


def _argv(argv: list[str], _make_github: Make) -> tuple[object, ...]:
    return (argv,)


def _argv_github(argv: list[str], make_github: Make) -> tuple[object, ...]:
    return (argv, make_github)


def _stdin_github(_argv: list[str], make_github: Make) -> tuple[object, ...]:
    return (sys.stdin.read(), make_github)


# 先頭の語の一覧はここだけ。振り分けと `--help` の両方がこの表を読む。
SUBCOMMANDS: dict[str, Inputs] = {
    "counterpart": _argv,
    "body-check": _argv_github,
    "threads": _argv_github,
    "trim-hook": _argv,
    "record-hook": _stdin_github,
    "self-archive": _argv,
    "roundtrip": _argv_github,
    "events": _argv,
    "dispatch-record": _argv_github,
    "gate": _argv_github,
    "dispatch-args": _argv_github,
}


def _help_epilog() -> str:
    names = "".join(f"\n  {name}" for name in SUBCOMMANDS)
    return f"サブコマンド（先頭の語）。引数は `<サブコマンド> --help`（hook が呼ぶものは stdin を読むだけで、`--help` を持たない）:{names}"


def main(argv: list[str] | None = None, github: GitHub | None = None) -> int:
    """`github` を渡すと、対象リポを問わず、その port を全サブコマンドが使う（テストの差し替えの口。本番は渡さず、環境の token で `from_env`）。"""
    make_github: Make = (lambda _repo: github) if github is not None else from_env
    args_in = sys.argv[1:] if argv is None else argv
    name = args_in[0] if args_in else None
    if name in SUBCOMMANDS:
        run = import_module(f".{name.replace('-', '_')}", __package__).run
        return run(*SUBCOMMANDS[name](args_in[1:], make_github))
    from .closeout import run as run_closeout

    return run_closeout(args_in, make_github, epilog=_help_epilog())


if __name__ == "__main__":
    sys.exit(main())
