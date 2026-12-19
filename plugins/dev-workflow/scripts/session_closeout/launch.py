"""サブコマンド共通の起動: `--self-id` / `--repo` / `--cursor` の宣言、自分の id とリポの決め方、handoff の出し方。

各サブコマンドは自分の引数と `setup`（結果の出どころと `solve` を返す）だけを持つ（判断 0008）。
入力・通信の失敗は標準エラーに出して終了コード 1（`EXIT_HANDOFF`）。`call` / `rerun` / 終了コードの interface は loop.py のまま（判断 0018）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .environment import default_repo, default_self_id
from .loop import EXIT_HANDOFF, Handoff, Results, Solve, drive, require_self_id

CURSOR_HELP = "記録の起点（直前の `rerun --cursor <uuid>` が出した値）。初回は付けない（記録の最後のイベントを起点にする）"


@dataclass(frozen=True)
class Env:
    """呼び出し環境から決めた、自分の session id と対象リポ。リポは読んだときに決める（git remote を読めない環境でも、リポを使わない問い合わせは動く）。"""

    self_id: str | None
    repo_arg: str | None = None

    @property
    def repo(self) -> str:
        return self.repo_arg or default_repo()


def declare_common(ap: argparse.ArgumentParser, *, repo: bool = True) -> None:
    ap.add_argument("--self-id", default=default_self_id(), help="自分の session id（既定は環境変数から）")
    if repo:
        ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--cursor", help=CURSOR_HELP)


def launch(args: argparse.Namespace, setup: Callable[[Env], tuple[Results, Solve]], *,
           self_id: Literal["required", "optional"] = "optional", note: str = "") -> int:
    """自分の id を決め、`setup` で結果の出どころと `solve` を得て `drive` する。`setup` の失敗は handoff（`note` を末尾に足す）。"""
    try:
        env = Env(require_self_id(args.self_id) if self_id == "required" else args.self_id, getattr(args, "repo", None))
        results, solve = setup(env)
    except (OSError, ValueError, Handoff) as e:
        print(f"{e}{note}", file=sys.stderr)
        return EXIT_HANDOFF
    return drive(solve, results)
