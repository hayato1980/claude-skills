"""PostToolUse hook（`list_sessions` / `list_events` / `list_triggers`）の本体: 結果のテキストを `results` の `trim_*` で絞って `updatedMCPToolOutput` に返す。

残すものの規則は `results.py` の 1 か所（判断 0008 / 0016）。ここは入出力の形と、ツール名での振り分けだけを持つ。
絞れるものが無い・入力が読めない・想定外の形のときは、何も出さず終了コード 0（元の出力をそのまま通す。情報を落とさない）。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

from . import results

LIST_EVENTS = "mcp__claude-code-remote__list_events"
TRIMMERS: dict[str, Callable[[str], str]] = {
    "mcp__claude-code-remote__list_sessions": results.trim_sessions,
    LIST_EVENTS: results.trim_events,
    "mcp__claude-code-remote__list_triggers": results.trim_triggers,
}


def _trim_blocks(response: Any, trim: Callable[[str], str]) -> list[dict[str, Any]] | None:
    if not isinstance(response, list) or not response:
        return None
    blocks: list[dict[str, Any]] = []
    changed = False
    for block in response:
        if not isinstance(block, dict) or not isinstance(block.get("text"), str):
            return None
        text = trim(block["text"])
        changed = changed or text != block["text"]
        blocks.append({**block, "text": text})
    return blocks if changed else None


def render(stdin: str) -> str:
    try:
        payload = json.loads(stdin)
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    tool = str(payload.get("tool_name"))
    if tool == LIST_EVENTS and results.measures_usage(payload.get("tool_input")):
        return ""
    trim = TRIMMERS.get(tool)
    blocks = _trim_blocks(payload.get("tool_response"), trim) if trim else None
    if blocks is None:
        return ""
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedMCPToolOutput": blocks}}, ensure_ascii=False)


def run(argv: list[str]) -> int:
    sys.stdout.write(render(sys.stdin.read()))
    return 0
