"""`self-archive`: retro-closeout が自分をアーカイブしてよいかを判定する。

既定ではセッションの記録（jsonl）から `list_triggers` の結果を読み、足りなければ `call` 行で呼び足しを頼む（→ loop.py。ページの続きも同じ）。
結果ファイルを渡す入口は、記録を読めないとき（サブエージェントの中など）の予備（取得順。保存ファイルの `{"ccr":…}` の封筒つきでも素の JSON でも読む）。
標準出力: 自分を残すなら `keep-self <残す予約の名前>`（複数は `, ` で区切る）、アーカイブしてよいなら `archive-self`。
呼び足しは `call list_triggers {"enabled":true,"limit":<LIST_TRIGGERS_LIMIT>,"cursor":…}` と `rerun --cursor <uuid>`（ファイル渡しは `append-file`）。
残す予約の規則: 自分宛て（`persistent_session_id` が自分）・有効・名前が `--pr` の往復の予約ではない（名前の規則は triggers.py）。
終了コード: 0 = 判定を出した / 2 = 呼び足しが要る / 1 = 自分の session id が決まらない・入力を読めない・人へ渡す（どれも自分をアーカイブ対象にしない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import results as results_mod
from .bundles import LIST_TRIGGERS_LIMIT
from .environment import default_self_id
from .triggers import is_roundtrip
from .loop import EXIT_HANDOFF, Ask, Handoff, Need, Results, Verdict, drive, open_results, require_self_id


def first_trigger_need() -> Need:
    return Need("list_triggers", {"enabled": True, "limit": LIST_TRIGGERS_LIMIT})


def read_trigger_pages(results: Results) -> list[results_mod.TriggersPage]:
    """`list_triggers` のページを、続きが無くなるまで先頭から順に読む。足りなければ `Ask`。"""
    pages: list[results_mod.TriggersPage] = []
    first = first_trigger_need()
    args: dict[str, object] = dict(first.args)
    while True:
        need = Need(first.tool, dict(args))
        body = results.get(need)
        if body is None:
            raise Ask([need])
        assert isinstance(body, results_mod.TriggersPage)
        pages.append(body)
        if not body.has_more and not body.next_cursor:
            return pages
        if not body.next_cursor:
            raise ValueError("続きがあるのに next_cursor が無い")
        args["cursor"] = body.next_cursor


def solve(results: Results, pr: int, self_id: str) -> Verdict:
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
    ap.add_argument("pages", nargs="*", type=Path, help="list_triggers の結果ファイル（取得順）。記録を読めないときの予備。渡さなければ記録から読む")
    ap.add_argument("--pr", type=int, required=True, help="いま締める PR の番号")
    ap.add_argument("--self-id", default=default_self_id(), help="自分の session id（既定は環境変数から）")
    ap.add_argument("--cursor", help="記録の起点（直前の `rerun --cursor <uuid>` が出した値）。初回は付けない（記録の最後のイベントを起点にする）")
    args = ap.parse_args(argv)
    try:
        self_id = require_self_id(args.self_id)
        results, _ = open_results(pages=[], sessions=[], children=None, cursor=args.cursor, triggers=args.pages)
    except (ValueError, Handoff) as e:
        print(f"{e}。判定できないので、自分はアーカイブ対象にしない。", file=sys.stderr)
        return EXIT_HANDOFF
    return drive(lambda r: solve(r, args.pr, self_id), results)
