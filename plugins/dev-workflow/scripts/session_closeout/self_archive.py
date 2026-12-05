"""`self-archive`: retro-closeout が自分をアーカイブしてよいかを判定する。

標準出力: 自分を残すなら `keep-self <残す予約の名前>`（複数は `, ` で区切る）、アーカイブしてよいなら `archive-self`。
入力は `list_triggers(enabled=true, limit=100)` の結果ファイル（取得順。実際の形は `{"data": […], "has_more": …, "next_cursor": …}`。
`pull --tool list_triggers` で取り出せる。保存ファイルの `{"ccr":…}` の封筒つきでも素の JSON でも読む）。
残す予約の規則: 自分宛て（`persistent_session_id` が自分）・有効・名前が `[往復] PR #<--pr>` で始まらない（番号は最後まで一致）。
`[往復] PR #<番号> → …` の名前の形は review-dialogue の runbook が決めている。
終了コード: 0 = 判定を出した / 2 = 最後のページに `has_more` / `next_cursor` が残っている（stderr に出す）/
1 = 自分の session id が決まらない、または入力を読めない（どれも自分をアーカイブ対象にしない）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from .bundles import EXIT_INCOMPLETE
from .envelope import ccr_line
from .environment import default_self_id


def _read_page(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    line = ccr_line(text)
    payload = json.loads(line) if line is not None else json.loads(text)
    body = payload.get("ccr", payload) if isinstance(payload, dict) else None
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise ValueError("list_triggers の結果として読めない: data の配列が無い")
    return body


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh self-archive", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pages", nargs="+", type=Path, help="list_triggers の結果ファイル（取得順）")
    ap.add_argument("--pr", type=int, required=True, help="いま締める PR の番号")
    ap.add_argument("--self-id", default=default_self_id(), help="自分の session id（既定は環境変数から）")
    args = ap.parse_args(argv)
    if not args.self_id:
        print("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
              "判定できないので、自分はアーカイブ対象にしない。", file=sys.stderr)
        return 1
    try:
        bodies = [_read_page(page) for page in args.pages]
    except (OSError, ValueError) as e:
        print(f"結果ファイルを読めない: {e}", file=sys.stderr)
        return 1
    if bodies[-1].get("has_more") or bodies[-1].get("next_cursor"):
        print(f"続きのページがある。list_triggers を cursor={bodies[-1].get('next_cursor')} で呼び足し、"
              "保存したファイルを末尾に足して再実行する。", file=sys.stderr)
        return EXIT_INCOMPLETE
    kept: list[str] = []
    for body in bodies:
        for trigger in body["data"]:
            own_roundtrip = re.match(rf"\[往復\] PR #{args.pr}(?!\d)", trigger.get("name", "")) is not None
            if trigger.get("enabled") and trigger.get("persistent_session_id") == args.self_id and not own_roundtrip:
                kept.append(trigger["name"])
    print(f"keep-self {', '.join(kept)}" if kept else "archive-self")
    return 0
