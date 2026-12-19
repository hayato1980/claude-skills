"""`session_closeout.transcript` から結果を読む道筋（記録 → `result_text` → `results.read`）を、実際の記録の形で固定する。

記録は一時ディレクトリに組む。形は実測（画面に返った結果は `<other-session …>` の封筒に包まれた `{"ccr":…}`、
保存された結果は本文に保存先のパスが残る）から起こしたもの。旧 `pull` のテストの引き継ぎ。
"""

from __future__ import annotations

import sys

from conftest import SCRIPTS
from transcript_fixture import SESSION_ID
from transcript_fixture import envelope, tool_call, tool_result, write_transcript

sys.path.insert(0, str(SCRIPTS))

import json
from pathlib import Path
from typing import Any

import pytest

from session_closeout import results, transcript


def _read(tool: str) -> list[results.Body]:
    """記録の `tool` の結果を、取得順に `results.read` で読む。"""
    lines = transcript.record(SESSION_ID).read_text(encoding="utf-8").splitlines()
    return [results.read(tool, transcript.result_text(c.text), {}) for c in transcript.Record.from_lines(lines).calls(tool)]


def test_result_returned_on_screen_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"data": [{"id": "session_a"}], "has_more": False}
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), tool_result("t1", envelope(payload))])
    assert [p.rows for p in _read("list_sessions")] == [payload["data"]]  # type: ignore[union-attr]


def test_result_saved_to_a_file_is_read_from_the_path_in_the_body(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saved = tmp_path / "saved.txt"
    saved.write_text(envelope({"data": [{"id": "session_b"}], "has_more": True, "last_id": "session_b"}), encoding="utf-8")
    body = f"<persisted-output>\nOutput too large (48.1KB). Full output saved to: {saved}\n\nPreview (first 2KB):\n<other-session"
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), tool_result("t1", body)])
    [page] = _read("list_sessions")
    assert (page.rows, page.has_more, page.last_id) == ([{"id": "session_b"}], True, "session_b")  # type: ignore[union-attr]


def test_mcp_saved_result_with_trailing_period_after_the_path_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 実測（Claude Code 本体の文言）: MCP の結果が大きすぎるとき、保存先のパスの末尾に `.` が付く。保存先は text ブロックの JSON のこともある。
    saved = tmp_path / "mcp-result.json"
    saved.write_text(json.dumps([{"type": "text", "text": envelope({"data": [{"id": "session_d"}], "has_more": False})}]), encoding="utf-8")
    body = f"Error: result (120,000 characters) exceeds maximum allowed tokens. Output has been saved to {saved}.\nFormat: JSON array"
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), tool_result("t1", body)])
    assert [p.rows for p in _read("list_sessions")] == [[{"id": "session_d"}]]  # type: ignore[union-attr]


def test_result_whose_content_is_a_list_of_text_blocks_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 実測: tool_result.content は文字列ではなく {"type": "text", "text": …} の配列で返ることがある。封筒内の行は字下げされる。
    indented = envelope({"data": [{"id": "session_c"}], "has_more": False}).replace('{"ccr"', '    {"ccr"')
    blocks = [{"type": "text", "text": indented}, {"type": "text", "text": "More rows exist than this page shows."}]
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), tool_result("t1", blocks)])
    assert [p.rows for p in _read("list_sessions")] == [[{"id": "session_c"}]]  # type: ignore[union-attr]


def test_list_triggers_result_without_a_ccr_wrapper_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"data": [{"name": "来週の dispatch", "enabled": True}], "has_more": False}
    write_transcript(tmp_path, monkeypatch, [tool_call("list_triggers", "t1"), tool_result("t1", json.dumps(payload, ensure_ascii=False))])
    assert [p.data for p in _read("list_triggers")] == [payload["data"]]  # type: ignore[union-attr]


def test_only_the_asked_tool_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events = [tool_call("get_session", "t1"), tool_result("t1", envelope({"id": "session_a", "session_context": {}})),
              tool_call("list_sessions", "t2"), tool_result("t2", envelope({"data": []}))]
    write_transcript(tmp_path, monkeypatch, events)
    assert [s.id for s in _read("get_session")] == ["session_a"]  # type: ignore[union-attr]


def test_missing_record_names_the_pattern_it_looked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "empty"))
    with pytest.raises(ValueError, match=f"projects/\\*/{SESSION_ID}.jsonl"):
        transcript.record(SESSION_ID)


def test_result_without_a_ccr_line_is_refused_with_a_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), tool_result("t1", "no ccr line here")])
    with pytest.raises(ValueError, match="ccr|読めない"):
        _read("list_sessions")


@pytest.mark.parametrize("part", ["a string, not an object", {"type": "tool_result", "tool_use_id": "t1"}])
def test_unexpected_record_shape_is_a_value_error_not_a_traceback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part: Any) -> None:
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), {"type": "user", "message": {"content": [part]}}])
    with pytest.raises(ValueError):
        _read("list_sessions")


def test_truncated_saved_result_is_not_taken_as_a_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saved = tmp_path / "cut.txt"
    saved.write_text('{"ccr":{"data":[{"id":"session_e"', encoding="utf-8")
    body = f"Output exceeded the 64KB persist limit; only the first 64KB were saved to: {saved}"
    write_transcript(tmp_path, monkeypatch, [tool_call("list_sessions", "t1"), tool_result("t1", body)])
    with pytest.raises(ValueError, match="打ち切"):
        _read("list_sessions")
