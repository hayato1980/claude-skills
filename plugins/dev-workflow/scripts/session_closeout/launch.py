"""サブコマンド共通の起動: `--self-id` / `--repo` / `--cursor` の宣言、自分の id とリポの決め方、handoff の出し方。

各サブコマンドは自分の引数と `setup`（結果の出どころと `solve` を返す）だけを持つ（issue #282）。
入力・通信の失敗は標準エラーに出して終了コード 1（`EXIT_HANDOFF`）。`call` / `rerun` / 終了コードの interface は loop.py のまま（判断 0018）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass

from .environment import default_repo, default_self_id
from .loop import EXIT_HANDOFF, HANDOFF_ERRORS, HANDOFF_STEP, Handoff, Results, Solve, drive, require_self_id, say_next_steps

CURSOR_HELP = "記録の起点（直前の `rerun --cursor <uuid>` が出した値）。初回は付けない（記録の最後のイベントを起点にする）"


@dataclass(frozen=True)
class Env:
    """呼び出し環境から決めた、自分の session id と対象リポ。リポは読んだときに決める（git remote を読めない環境でも、リポを使わない問い合わせは動く）。"""

    self_id: str | None
    repo_arg: str | None = None

    @property
    def required_self_id(self) -> str:
        """自分の id が要る問い合わせが読む。決まっていなければ（自分の除外が黙って無効になるので）ValueError。"""
        return require_self_id(self.self_id)

    @property
    def repo(self) -> str:
        return self.repo_arg or default_repo()


def declare_common(ap: argparse.ArgumentParser, *, repo: bool = True, self_id_help: str = "自分の session id（既定は環境変数から）") -> None:
    ap.add_argument("--self-id", default=default_self_id(), help=self_id_help)
    if repo:
        ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--cursor", help=CURSOR_HELP)


def launch(args: argparse.Namespace, setup: Callable[[Env], tuple[Results, Solve]], *, note: str = "", with_verdict_steps: bool = False) -> int:
    """`setup` で結果の出どころと `solve` を得て `drive` する。失敗は、`setup` でも `solve` でも handoff（`note` を末尾に足す）。`with_verdict_steps` は `drive` と同じ。"""
    try:
        results, solve = setup(Env(args.self_id, getattr(args, "repo", None)))
    except (*HANDOFF_ERRORS, Handoff) as e:
        print(f"{e}{note}", file=sys.stderr)
        say_next_steps(with_verdict_steps, e.step if isinstance(e, Handoff) else HANDOFF_STEP)
        return EXIT_HANDOFF
    return drive(solve, results, with_verdict_steps=with_verdict_steps, note=note)
