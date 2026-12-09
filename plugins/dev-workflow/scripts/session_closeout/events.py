"""`events`: list_events の保存ファイルから assistant の文と result（ターンの終わり方）を時系列に出す。

`[result <subtype> is_error=<真偽>] <最終テキスト>` の 1 行が result。保存ファイルのラッパー行は読み飛ばす（行番号に頼らない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import results

_CATCHALL_KEY = "internal_anthropic_catchall"


def render(text: str) -> list[str]:
    lines: list[str] = []
    for ev in results.read_events(text).data:
        message = ((ev.get("assistant") or {}).get(_CATCHALL_KEY) or {}).get("message") or {}
        content = message.get("content")
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "text":
                lines.append(part["text"])
        result = (ev.get("result") or {}).get(_CATCHALL_KEY)
        if result:
            lines.append(f"[result {result.get('subtype')} is_error={str(result.get('is_error')).lower()}] {result.get('result')}")
    return lines


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh events", description=__doc__)
    ap.add_argument("dump", type=Path, help="list_events の保存ファイル")
    args = ap.parse_args(argv)
    try:
        lines = render(args.dump.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"{args.dump}: {e}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0
