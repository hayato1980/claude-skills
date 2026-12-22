"""`session_closeout.transcript`: セッションの記録（jsonl）を `Call` の列として読む。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from session_closeout import transcript

P = "mcp__claude-code-remote__"


def _use(call_id: str, tool: str, inp: dict[str, Any] | None = None, uuid: str = "u") -> dict[str, Any]:
    return {"uuid": uuid, "message": {"content": [{"type": "tool_use", "id": call_id, "name": P + tool, "input": inp or {}}]}}


def _res(call_id: str, content: Any, *, is_error: bool = False, uuid: str = "r") -> dict[str, Any]:
    part = {"type": "tool_result", "tool_use_id": call_id, "content": content}
    if is_error:
        part["is_error"] = True
    return {"uuid": uuid, "message": {"content": [part]}}


def _lines(*events: dict[str, Any]) -> list[str]:
    return [json.dumps(e) for e in events]


def test_pairs_tool_use_with_result_in_order() -> None:
    calls = transcript.Record.from_lines(_lines(_use("a", "list_sessions", {"children": True}), _res("a", "x", uuid="r1"), _use("b", "get_session"), _res("b", [{"type": "text", "text": "y"}, {"type": "text", "text": "z"}], is_error=True))).calls("list_sessions")
    assert calls == [transcript.Call(id="a", tool="list_sessions", input={"children": True}, text="x", is_error=False, line=1)]


def test_blocks_are_joined_and_is_error_kept() -> None:
    (call,) = transcript.Record.from_lines(_lines(_use("b", "get_session"), _res("b", [{"type": "text", "text": "y"}, {"type": "text", "text": "z"}], is_error=True))).calls("get_session")
    assert (call.text, call.is_error) == ("y\nz", True)


def test_unreadable_content_shape_is_an_error() -> None:
    with pytest.raises(ValueError, match="content の形"):
        transcript.Record.from_lines(_lines(_use("a", "get_session"), _res("a", 5))).calls("get_session")


def test_saved_result_is_read_from_the_path_in_the_text(tmp_path: Path) -> None:
    saved = tmp_path / "out.json"
    saved.write_text('{"ccr": {"data": []}}', encoding="utf-8")
    assert transcript.result_text(f"Output has been saved to {saved}.") == '{"ccr": {"data": []}}'
    assert transcript.result_text("plain") == "plain"


def test_truncated_saved_result_is_refused() -> None:
    with pytest.raises(ValueError, match="打ち切られて"):
        transcript.result_text("persist limit; only the first 100 chars")


def test_record_is_found_by_session_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "projects" / "p").mkdir(parents=True)
    f = tmp_path / "projects" / "p" / "sid.jsonl"
    f.write_text("", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert transcript.record("sid") == f
    with pytest.raises(ValueError, match="記録が無い"):
        transcript.record("nope")


def test_calls_carry_the_position_of_their_result_line_in_the_whole_record_even_after_a_cut() -> None:
    record = transcript.Record.from_lines(_lines(_use("a", "get_session", uuid="u1"), _res("a", "x", uuid="r1"), _use("b", "get_session", uuid="u2"), _res("b", "y", uuid="r2")))
    assert [(c.id, c.line) for c in record.calls("get_session")] == [("a", 1), ("b", 3)]
    assert [(c.id, c.line) for c in record.after("r1").calls("get_session")] == [("b", 3)]
    assert record.last_uuid() == "r2"


def test_after_an_unknown_uuid_is_an_error() -> None:
    with pytest.raises(ValueError, match="起点 nope"):
        transcript.Record.from_lines(_lines(_use("a", "get_session"))).after("nope")


# `\n` のほかに `str.splitlines()` が割る文字のうち、JSON の文字列がエスケープせずに含められるもの（#525）。
UNESCAPED_BREAKS = ["\u2028", "\u2029", "\u0085"]


@pytest.mark.parametrize("char", UNESCAPED_BREAKS, ids=ascii)
def test_read_splits_the_record_only_at_newlines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, char: str) -> None:
    (tmp_path / "projects" / "p").mkdir(parents=True)
    events = [_use("a", "get_session"), _res("a", f"x{char}y"), _use("b", "get_session"), _res("b", "z")]
    (tmp_path / "projects" / "p" / "sid.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert [(c.id, c.text, c.line) for c in transcript.Record.read("sid").calls("get_session")] == [("a", f"x{char}y", 1), ("b", "z", 3)]
