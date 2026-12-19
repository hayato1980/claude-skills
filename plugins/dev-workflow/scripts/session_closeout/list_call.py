"""`list-call`: 次に呼ぶ `list_sessions(...)` を 1 行で出す（呼び出し地点が件数を書かず、迷わず引くため。#123）。

`--for page` は小さく取って足りなければ `after_id` で呼び足す用途（dispatch 前の門・相手探し）。
`--for closeout` は `session-closeout` の束ね用の件数（全ページを読むので大きく取る）。
#179 で既定の締めが `call` 行に件数を書くようになり、SKILL.md からは呼ばない。件数を手で確かめる用に残す（削除は別 issue で決める）。
件数の正本は `bundles.py` の `LIST_SESSIONS_LIMIT`（page）と `CLOSEOUT_LIST_SESSIONS_LIMIT`（closeout）。
用途を誤ると argparse が終了コード 2 で止まる（他のサブコマンドと同じ）。
"""

from __future__ import annotations

import argparse

from .bundles import CLOSEOUT_LIST_SESSIONS_LIMIT, LIST_SESSIONS_LIMIT

_LIMITS = {"page": LIST_SESSIONS_LIMIT, "closeout": CLOSEOUT_LIST_SESSIONS_LIMIT}


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh list-call", description=__doc__)
    ap.add_argument("--for", dest="purpose", required=True, choices=sorted(_LIMITS), help="呼び出しの用途")
    args = ap.parse_args(argv)
    print(f"list_sessions(mine=true, limit={_LIMITS[args.purpose]})")
    return 0
