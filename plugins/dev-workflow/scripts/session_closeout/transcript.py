"""セッションの記録（jsonl）から MCP の呼び出しと結果を `Call` の列として読む。記録の形は Claude Code 内部のもので、想定と違えば ValueError。"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOL_PREFIX = "mcp__claude-code-remote__"
# 保存された結果の本文の文言（Claude Code 本体の実測）。MCP は末尾に `.` が付く。打ち切られた保存は JSON が欠けるので取り出さない。
_SAVED_PATTERNS = (re.compile(r"Output has been saved to (\S+?)\.?\s*$", re.MULTILINE),
                   re.compile(r"Full output saved to: (\S+)\s*$", re.MULTILINE))
_TRUNCATED_MARKERS = ("persist limit; only the first", "the saved file contains only the first")


@dataclass(frozen=True)
class Call:
    """1 回の MCP 呼び出し。`text` は結果のブロックをつないだ本文、`line` は結果の行の、元の記録全体の中での位置（0 始まり。`after` で切り出した後も変わらない）。"""

    id: str
    tool: str
    input: dict[str, Any]
    text: str
    is_error: bool
    line: int


def _blocks(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(b, dict) for b in content):
        return "\n".join(str(b.get("text", "")) for b in content)
    raise ValueError(f"tool_result の content の形が想定と違う: {type(content).__name__}")


class Record:
    """セッションの記録。行を最初に 1 回だけ JSON として読み、以降の問い（呼び出し・起点・位置）は読んだ結果から答える。"""

    def __init__(self, events: list[Any], first_line: int = 0) -> None:
        self._events = events
        self._first_line = first_line

    @classmethod
    def from_lines(cls, lines: list[str]) -> Record:
        return cls([json.loads(line) if line.strip() else None for line in lines])

    @classmethod
    def read(cls, session_id: str) -> Record:
        return cls.from_lines(record(session_id).read_text(encoding="utf-8").split("\n"))  # JSON の文字列は U+2028 などを素で含むので、`splitlines` は使わない

    def calls(self, tool: str) -> list[Call]:
        """MCP ツール `tool` の呼び出しのうち結果が返ったものを、記録の順に返す。"""
        return self._completed(tool, TOOL_PREFIX + tool)

    def bash_calls(self) -> list[Call]:
        """Bash の呼び出しのうち結果が返ったものを、記録の順に返す（`input` は `{"command": …}`）。"""
        return self._completed("Bash", "Bash")

    def last_uuid(self) -> str | None:
        """記録の最後のイベントの uuid。uuid の無い行は飛ばす。"""
        for event in reversed(self._events):
            uuid = event.get("uuid") if isinstance(event, dict) else None
            if uuid:
                return str(uuid)
        return None

    def after(self, uuid: str) -> Record:
        """uuid のイベントより後。そのイベントが記録に無ければ ValueError。"""
        for i, event in enumerate(self._events):
            if isinstance(event, dict) and event.get("uuid") == uuid:
                return Record(self._events[i + 1:], self._first_line + i + 1)
        raise ValueError(f"起点 {uuid} が記録に無い（サブエージェントの中、または別のセッションの記録を読んでいないか）")

    def _completed(self, tool: str, name: str) -> list[Call]:
        """結果が返った呼び出しを、結果の行の順に返す。呼び出しと結果は id で対にし、結果が呼び出しより前に並んでいても読む（#353）。"""
        uses: dict[str, dict[str, Any]] = {}
        results: list[tuple[int, dict[str, Any]]] = []
        for line, event in enumerate(self._events):
            message = event.get("message") if isinstance(event, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            for part in content if isinstance(content, list) else []:
                if not isinstance(part, dict):
                    raise ValueError(f"記録の content の要素の形が想定と違う: {type(part).__name__}")
                if part.get("type") == "tool_use" and part.get("name") == name:
                    uses[part["id"]] = part.get("input") or {}
                elif part.get("type") == "tool_result":
                    results.append((line, part))
        out: list[Call] = []
        for line, part in results:
            call_id = part.get("tool_use_id")
            if call_id not in uses:
                continue
            if "content" not in part:
                raise ValueError("tool_result に content が無い")
            out.append(Call(id=call_id, tool=tool, input=uses[call_id], text=_blocks(part["content"]),
                            is_error=bool(part.get("is_error")), line=self._first_line + line))
        return out


def _saved_text(path: str) -> str:
    raw = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    return _blocks(data) if isinstance(data, list) else raw


def result_text(text: str) -> str:
    """結果の本文。保存された結果なら保存先のファイルの中身を返す。打ち切られた保存は ValueError。"""
    if any(m in text for m in _TRUNCATED_MARKERS):
        raise ValueError("結果は途中で打ち切られて保存されている（JSON が欠けている）")
    for pattern in _SAVED_PATTERNS:
        found = pattern.search(text)
        if found:
            return _saved_text(found.group(1))
    return text


def record(session_id: str) -> Path:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    pattern = f"projects/*/{session_id}.jsonl"
    for found in config.glob(pattern):
        return found
    raise ValueError(f"セッションの記録が無い: {config / pattern}（セッションの本体の中で呼ぶ）")
