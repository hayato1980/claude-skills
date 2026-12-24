"""`events`: list_events の保存ファイルから人の文・assistant の文・result（ターンの終わり方）を時系列に出す。

`[user] <文>` が人の文（ハーネスが足した文・サブエージェントへの指示・ツールの結果は出さない）。`[result <subtype> is_error=<真偽>] <最終テキスト>` の 1 行が result。保存ファイルのラッパー行は読み飛ばす（行番号に頼らない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from . import results

def _texts(inner: dict[str, Any]) -> list[str]:
    content = (inner.get("message") or {}).get("content")
    if isinstance(content, str):
        return [content] if content else []
    return [part["text"] for part in content if part.get("type") == "text"] if isinstance(content, list) else []


def render(text: str) -> list[str]:
    lines: list[str] = []
    for ev in results.read_events(text).data:
        user = (ev.get("user") or {}).get(results.CATCHALL_KEY) or {}
        if not results.is_injected(user):
            lines.extend(f"[user] {said}" for said in _texts(user))
        lines.extend(_texts((ev.get("assistant") or {}).get(results.CATCHALL_KEY) or {}))
        result = (ev.get("result") or {}).get(results.CATCHALL_KEY)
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
