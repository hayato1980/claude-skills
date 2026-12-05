"""`session_closeout pull`: セッションの記録（jsonl）から直近の MCP の結果を取り出し、ファイルに書く。

記録は一時ディレクトリに組む。形は実測（画面に返った結果は `<other-session …>` の封筒に包まれた `{"ccr":…}`、
保存された結果は本文に保存先のパスが残る）から起こしたもの。
"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import json
from pathlib import Path
from typing import Any

import pytest

from session_closeout.__main__ import main

SESSION_ID = "11111111-2222-3333-4444-555555555555"
PREFIX = "mcp__claude-code-remote__"


def _call(tool: str, call_id: str) -> dict[str, Any]:
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": call_id, "name": PREFIX + tool, "input": {}}]}}


def _result(call_id: str, text: str | list[dict[str, str]]) -> dict[str, Any]:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": call_id, "content": text}]}}


def _envelope(payload: dict[str, Any]) -> str:
    return f'<other-session id="x">\n{json.dumps({"ccr": payload}, ensure_ascii=False)}\n</other-session>'


def _transcript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: list[dict[str, Any]]) -> None:
    config = tmp_path / "config"
    project = config / "projects" / "-work-repo"
    project.mkdir(parents=True, exist_ok=True)
    (project / f"{SESSION_ID}.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)


def _pull(tmp_path: Path, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
    out_dir = tmp_path / "out"
    rc = main(["pull", *argv, "--out", str(out_dir)])
    cap = capsys.readouterr()
    return rc, cap.out.split(), cap.err


def test_result_returned_on_screen_is_written_as_the_same_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = {"data": [{"id": "session_a", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED"}], "has_more": False}
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", _envelope(payload))])
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths] == [{"ccr": payload}]


def test_result_saved_to_a_file_is_read_from_the_path_in_the_body(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = {"data": [{"id": "session_b"}], "has_more": True, "last_id": "session_b"}
    saved = tmp_path / "saved.txt"
    saved.write_text(_envelope(payload), encoding="utf-8")
    body = f"<persisted-output>\nOutput too large (48.1KB). Full output saved to: {saved}\n\nPreview (first 2KB):\n<other-session"
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", body)])
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths] == [{"ccr": payload}]


def test_last_n_returns_the_most_recent_n_results_in_fetch_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events: list[dict[str, Any]] = []
    for i in (1, 2, 3):
        events += [_call("list_sessions", f"t{i}"), _result(f"t{i}", _envelope({"data": [{"id": f"page{i}"}]}))]
    _transcript(tmp_path, monkeypatch, events)
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions", "--last", "2")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8"))["ccr"]["data"][0]["id"] for p in paths] == ["page2", "page3"]


def test_get_session_results_are_pulled_and_other_tools_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [_call("get_session", "t1"), _result("t1", _envelope({"id": "session_a"})),
              _call("list_sessions", "t2"), _result("t2", _envelope({"data": []}))]
    _transcript(tmp_path, monkeypatch, events)
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "get_session")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths] == [{"ccr": {"id": "session_a"}}]


def test_pulled_files_go_straight_into_counterpart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    row = {"id": "session_x", "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED",
           "tags": ["issue-49"], "title": "t"}
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", _envelope({"data": [row], "has_more": False}))])
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_unrelated")  # counterpart は自分の session id を環境から読む
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert rc == 0
    rc = main(["counterpart", "--repo", "acme/widgets", "--want", "reviewer", "--issue", "49", *paths])
    assert (rc, capsys.readouterr().err.count("session_x") > 0) == (3, True)


def test_missing_record_names_the_pattern_it_looked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert f"projects/*/{SESSION_ID}.jsonl" in err


def test_unset_session_id_names_the_missing_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert "CLAUDE_CODE_SESSION_ID" in err


def test_result_without_a_ccr_line_fails_with_a_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", "no ccr line here")])
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert "ccr" in err


@pytest.mark.parametrize("part", ["a string, not an object", {"type": "tool_result", "tool_use_id": "t1"}])
def test_unexpected_record_shape_fails_with_rc1_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], part: Any
) -> None:
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), {"type": "user", "message": {"content": [part]}}])
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert err.strip() != ""


@pytest.mark.parametrize("last", ["0", "-1"])
def test_last_must_be_one_or_more(tmp_path: Path, capsys: pytest.CaptureFixture[str], last: str) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["pull", "--tool", "list_sessions", "--last", last, "--out", str(tmp_path / "out")])
    assert exit_info.value.code == 2


def test_mcp_saved_result_with_trailing_period_after_the_path_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 実測（Claude Code 本体の文言）: MCP の結果が大きすぎるとき、保存先のパスの末尾に `.` が付く。保存先は text ブロックの JSON のこともある。
    payload = {"data": [{"id": "session_d"}], "has_more": False}
    saved = tmp_path / "mcp-result.json"
    saved.write_text(json.dumps([{"type": "text", "text": _envelope(payload)}]), encoding="utf-8")
    body = f"Error: result (120,000 characters) exceeds maximum allowed tokens. Output has been saved to {saved}.\nFormat: JSON array"
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", body)])
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths] == [{"ccr": payload}]


def test_truncated_saved_result_is_not_taken_as_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    saved = tmp_path / "cut.txt"
    saved.write_text('{"ccr":{"data":[{"id":"session_e"', encoding="utf-8")
    body = f"Output exceeded the 64KB persist limit; only the first 64KB were saved to: {saved}"
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", body)])
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert "打ち切" in err


def test_pulling_again_after_a_new_page_does_not_overwrite_the_earlier_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    first = [_call("list_sessions", "t1"), _result("t1", _envelope({"data": [{"id": "page1"}]}))]
    _transcript(tmp_path, monkeypatch, first)
    rc1, paths1, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    _transcript(tmp_path, monkeypatch, [*first, _call("list_sessions", "t2"), _result("t2", _envelope({"data": [{"id": "page2"}]}))])
    rc2, paths2, _ = _pull(tmp_path, capsys, "--tool", "list_sessions", "--last", "2")
    assert (rc1, rc2, len(set(paths2)), paths1[0] in paths2) == (0, 0, 2, True)
    assert [json.loads(Path(p).read_text(encoding="utf-8"))["ccr"]["data"][0]["id"] for p in paths2] == ["page1", "page2"]


def test_no_result_for_the_tool_fails_instead_of_printing_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _transcript(tmp_path, monkeypatch, [_call("get_session", "t1"), _result("t1", _envelope({"id": "s"}))])
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert "list_sessions" in err


def test_result_whose_content_is_a_list_of_text_blocks_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 実測: tool_result.content は文字列ではなく {"type": "text", "text": …} の配列で返ることがある。封筒内の行は字下げされる。
    payload = {"data": [{"id": "session_c"}], "has_more": False}
    indented = _envelope(payload).replace('{"ccr"', '    {"ccr"')
    blocks = [{"type": "text", "text": indented}, {"type": "text", "text": "More rows exist than this page shows."}]
    _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", blocks)])
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths] == [{"ccr": payload}]


def test_list_triggers_result_returned_without_a_ccr_wrapper_is_written_as_the_same_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = {"data": [{"name": "来週の払い出し", "enabled": True}], "has_more": False}
    _transcript(tmp_path, monkeypatch, [_call("list_triggers", "t1"), _result("t1", json.dumps(payload, ensure_ascii=False))])
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_triggers")
    assert rc == 0
    assert [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths] == [payload]
