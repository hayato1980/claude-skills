"""`list-call`: 次に呼ぶ `list_sessions(...)` を 1 行で出す（呼び出し地点が件数を書かず、迷わず引くため。#123）。

`--for gate` は払い出し前の門・相手引き用（小さく取り、足りなければ `after_id` で呼び足す）。`--for closeout` は `session-closeout` の束ね用。
件数の正本は `bundles.LIST_SESSIONS_LIMIT`。終了コード: 0 = 出した / 1 = 用途が不明。
"""

from __future__ import annotations

import argparse
import sys

from .bundles import CLOSEOUT_LIST_SESSIONS_LIMIT, LIST_SESSIONS_LIMIT

_LIMITS = {"gate": LIST_SESSIONS_LIMIT, "closeout": CLOSEOUT_LIST_SESSIONS_LIMIT}


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh list-call", description=__doc__)
    ap.add_argument("--for", dest="purpose", required=True, help=f"呼び出しの用途（{' / '.join(sorted(_LIMITS))}）")
    args = ap.parse_args(argv)
    if args.purpose not in _LIMITS:
        print(f"用途が不明: {args.purpose}（{' / '.join(sorted(_LIMITS))}）", file=sys.stderr)
        return 1
    print(f"list_sessions(mine=true, limit={_LIMITS[args.purpose]})")
    return 0
