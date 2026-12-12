"""共有テストの定数と補助。ネットワークにも GitHub にも触れない。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "lib"
PLUGIN = REPO_ROOT / "plugins" / "dev-workflow"
SCRIPTS = PLUGIN / "scripts"
HOOKS = PLUGIN / "hooks"
TEMPLATES = PLUGIN / "templates"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # jq が無い環境で黙って緑にしない: 全件 skip ではなく明示的に失敗させる。
    if shutil.which("jq") is None:
        raise pytest.UsageError("jq が必要です（スクリプトも hook も jq に依存する）")


# --- セッションの記録（jsonl）の fixture。`transcript` の読みのテストと、`counterpart`・`gate`・`self-archive`（記録モード）のテストが共有する ---

SESSION_ID = "11111111-2222-3333-4444-555555555555"
MCP_PREFIX = "mcp__claude-code-remote__"


def _call(tool: str, call_id: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": "assistant", "uuid": f"u-{call_id}",
            "message": {"content": [{"type": "tool_use", "id": call_id, "name": MCP_PREFIX + tool, "input": args or {}}]}}


def _result(call_id: str, text: str | list[dict[str, str]], *, is_error: bool = False) -> dict[str, Any]:
    part: dict[str, Any] = {"type": "tool_result", "tool_use_id": call_id, "content": text}
    if is_error:
        part["is_error"] = True
    return {"type": "user", "uuid": f"r-{call_id}", "message": {"content": [part]}}


def _bash(call_id: str, command: str) -> dict[str, Any]:
    return {"type": "assistant", "uuid": f"u-{call_id}",
            "message": {"content": [{"type": "tool_use", "id": call_id, "name": "Bash", "input": {"command": command}}]}}


def _envelope(payload: dict[str, Any]) -> str:
    return f'<other-session id="x">\n{json.dumps({"ccr": payload}, ensure_ascii=False)}\n</other-session>'


def _transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    config = tmp_path / "config"
    project = config / "projects" / "-work-repo"
    project.mkdir(parents=True, exist_ok=True)
    (project / f"{SESSION_ID}.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)
