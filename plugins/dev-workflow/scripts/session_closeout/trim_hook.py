"""PostToolUse hook（`list_sessions`）の本体: 結果のテキストを `results.trim_sessions` で絞って `updatedMCPToolOutput` に返す（#130）。

項目の規則は `results.py` の 1 か所（判断 0008 / 0016）。ここは入出力の形だけを持つ。
絞れるものが無い・入力が読めない・想定外の形のときは、何も出さず終了コード 0（元の出力をそのまま通す。情報を落とさない）。
"""

from __future__ import annotations

import json
import sys
from typing import Any

from . import results


def _trim_blocks(response: Any) -> list[dict[str, Any]] | None:
    if not isinstance(response, list) or not response:
        return None
    blocks: list[dict[str, Any]] = []
    changed = False
    for block in response:
        if not isinstance(block, dict) or not isinstance(block.get("text"), str):
            return None
        text = results.trim_sessions(block["text"])
        changed = changed or text != block["text"]
        blocks.append({**block, "text": text})
    return blocks if changed else None


def render(stdin: str) -> str:
    try:
        payload = json.loads(stdin)
    except json.JSONDecodeError:
        return ""
    blocks = _trim_blocks(payload.get("tool_response") if isinstance(payload, dict) else None)
    if blocks is None:
        return ""
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedMCPToolOutput": blocks}}, ensure_ascii=False)


def run(argv: list[str]) -> int:
    sys.stdout.write(render(sys.stdin.read()))
    return 0
