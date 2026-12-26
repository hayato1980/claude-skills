"""`self-archive`: retro-closeout が自分をアーカイブしてよいかを判定する。

セッションの記録（jsonl）から `list_triggers` の結果を読み、足りなければ `call` 行で呼び足しを頼む（→ loop.py。ページの続きも同じ）。
標準出力: 自分を残すなら `keep-self <残す予約の名前>`（複数は `, ` で区切る）、アーカイブしてよいなら `archive-self`。
呼び足しは `call list_triggers {"enabled":true,"limit":<LIST_TRIGGERS_LIMIT>,"cursor":…}` と `rerun --cursor <値>`。
残す予約の規則: 自分宛て（`persistent_session_id` が自分）・有効・名前が `--pr` の往復の予約ではない（名前の規則は triggers.py）。
終了コード: 0 = 判定を出した / 2 = 呼び足しが要る / 1 = 自分の session id が決まらない・入力を読めない・人へ渡す（どれも自動では自分をアーカイブせず、承認表でオーナーに聞く）。再実行の引数が違うときも 1（聞く前に、`次:` 行に従ってやり直す）。
"""

from __future__ import annotations

import argparse

from . import results as results_mod
from .bundles import LIST_TRIGGERS_LIMIT
from .triggers import is_roundtrip
from .launch import Env, declare_common, launch
from .loop import Need, Solve, TranscriptResults, Verdict, open_results, require


def read_trigger_pages(results: TranscriptResults) -> list[results_mod.TriggersPage]:
    """`list_triggers` のページを、続きが無くなるまで先頭から順に読む。足りなければ `Ask`。"""
    pages: list[results_mod.TriggersPage] = []
    args: dict[str, object] = {"enabled": True, "limit": LIST_TRIGGERS_LIMIT}
    while True:
        body = require(results, Need("list_triggers", dict(args)), results_mod.TriggersPage)
        pages.append(body)
        if not body.continues:
            return pages
        if not body.next_cursor:
            raise ValueError("続きがあるのに next_cursor が無い")
        args["cursor"] = body.next_cursor


def solve(results: TranscriptResults, pr: int, self_id: str) -> Verdict:
    kept: list[str] = []
    for page in read_trigger_pages(results):
        for trigger in page.data:
            own_roundtrip = is_roundtrip(trigger.get("name", ""), pr)
            if trigger.get("enabled") and trigger.get("persistent_session_id") == self_id and not own_roundtrip:
                kept.append(trigger["name"])
    return Verdict("keep-self", (", ".join(kept),)) if kept else Verdict("archive-self")  # 名前は `, ` でつなぐ


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh self-archive", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pr", type=int, required=True, help="いま締める PR の番号")
    declare_common(ap, repo=False)
    args = ap.parse_args(argv)

    def setup(env: Env) -> tuple[TranscriptResults, Solve]:
        self_id = env.required_self_id  # 決まらないときの handoff に `note` が付くよう、`setup` の中で読む
        results = open_results(args.cursor)
        return results, lambda r: solve(r, args.pr, self_id)

    return launch(args, setup, note="。判定できないので、自動では自分をアーカイブせず、承認表でオーナーに聞く。")
