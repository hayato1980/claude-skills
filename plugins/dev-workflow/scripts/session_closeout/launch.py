"""サブコマンド共通の起動: `--self-id` / `--repo` / `--cursor` の宣言、自分の id とリポの決め方、再実行の引数の照合、handoff の出し方。

各サブコマンドは自分の引数と `setup`（記録の読みと `solve` を返す）だけを持つ（issue #282）。
入力・通信の失敗は標準エラーに出して終了コード 1（`EXIT_HANDOFF`）。`call` / `rerun` / 終了コードの interface は loop.py のまま（判断 0018）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass

from .environment import default_repo, default_self_id
from .loop import HANDOFF_ERRORS, REDO_STEP, Cursor, Handoff, Solve, TranscriptResults, drive, hand_off, require_self_id

CURSOR_HELP = "記録の起点と実行の引数の指紋（直前の `rerun` 行の値をそのまま渡し、ほかの引数は最初の実行と同じにする）。初回は付けない（記録の最後のイベントを起点にする）"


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


def _arguments_mark(args: argparse.Namespace) -> str:
    """実行の引数の指紋。`--cursor` 以外の解釈後の値から作るので、引数を並べる順には依らない。"""
    given = sorted((k, v) for k, v in vars(args).items() if k != "cursor")
    return hashlib.sha256(json.dumps(given).encode()).hexdigest()[:12]


def launch(args: argparse.Namespace, setup: Callable[[Env], tuple[TranscriptResults, Solve]], *, note: str = "", with_verdict_steps: bool = False) -> int:
    """`setup` で記録の読みと `solve` を得て `drive` する。失敗は、`setup` でも `solve` でも handoff（`note` を末尾に足す）。`with_verdict_steps` は `drive` と同じ。
    再実行の引数が初回と違えば、`setup` の前に打ち直しを言う（引数を落とした再実行は、呼び足しが食い違わないまま違う判定になりうる）。"""
    mark = _arguments_mark(args)
    first = Cursor.parse(args.cursor).mark if args.cursor else ""  # 指紋の無い値は照らさない
    if first and first != mark:
        return hand_off(Handoff("再実行の引数が最初の実行と違う", step=REDO_STEP), note, True)
    try:
        results, solve = setup(Env(args.self_id, getattr(args, "repo", None)))
    except HANDOFF_ERRORS as e:
        return hand_off(e, note, with_verdict_steps)
    if not args.cursor:
        results.stamp(mark)
    return drive(solve, results, with_verdict_steps=with_verdict_steps, note=note)
