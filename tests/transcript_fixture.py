"""セッションの記録（jsonl）の fixture。`transcript` の読みのテストと、`counterpart`・`gate`・`roundtrip`・`self-archive`（記録モード）のテストが共有する。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

SESSION_ID = "11111111-2222-3333-4444-555555555555"
MCP_PREFIX = "mcp__claude-code-remote__"


def tool_call(tool: str, call_id: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": "assistant", "uuid": f"u-{call_id}",
            "message": {"content": [{"type": "tool_use", "id": call_id, "name": MCP_PREFIX + tool, "input": args or {}}]}}


def tool_result(call_id: str, text: str | list[dict[str, str]], *, is_error: bool = False) -> dict[str, Any]:
    part: dict[str, Any] = {"type": "tool_result", "tool_use_id": call_id, "content": text}
    if is_error:
        part["is_error"] = True
    return {"type": "user", "uuid": f"r-{call_id}", "message": {"content": [part]}}


def bash_call(call_id: str, command: str) -> dict[str, Any]:
    return {"type": "assistant", "uuid": f"u-{call_id}",
            "message": {"content": [{"type": "tool_use", "id": call_id, "name": "Bash", "input": {"command": command}}]}}


def envelope(payload: dict[str, Any]) -> str:
    return f'<other-session id="x">\n{json.dumps({"ccr": payload}, ensure_ascii=False)}\n</other-session>'


def write_transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    config = tmp_path / "config"
    project = config / "projects" / "-work-repo"
    project.mkdir(parents=True, exist_ok=True)
    (project / f"{SESSION_ID}.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)
