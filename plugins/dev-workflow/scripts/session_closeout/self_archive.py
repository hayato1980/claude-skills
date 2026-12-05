"""`self-archive`: retro-closeout が自分をアーカイブしてよいかを判定する。

標準出力: 自分を残すなら `keep-self <残す予約の名前>`（複数は `, ` で区切る）、アーカイブしてよいなら `archive-self`。
入力は `list_triggers` の結果ファイル（`{"triggers": [...]}` か配列）。終了コード: 0 = 判定を出した / 1 = 入力の失敗。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from .environment import default_self_id


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh self-archive", description=__doc__)
    ap.add_argument("pages", nargs="+", type=Path, help="list_triggers の結果ファイル")
    ap.add_argument("--pr", type=int, required=True, help="いま締める PR の番号")
    ap.add_argument("--self-id", default=default_self_id(), help="自分の session id（既定は環境変数から）")
    args = ap.parse_args(argv)
    kept: list[str] = []
    for page in args.pages:
        data = json.loads(page.read_text(encoding="utf-8"))
        for t in data["triggers"] if isinstance(data, dict) else data:
            own_roundtrip = re.match(rf"\[往復\] PR #{args.pr}(?!\d)", t.get("name", "")) is not None
            if t.get("enabled") and t.get("persistent_session_id") == args.self_id and not own_roundtrip:
                kept.append(t["name"])
    print(f"keep-self {', '.join(kept)}" if kept else "archive-self")
    return 0
