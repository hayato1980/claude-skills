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
    project.mkdir(parents=True)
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
    rc, paths, _ = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert rc == 0
    rc = main(["counterpart", "--repo", "acme/widgets", "--want", "reviewer", "--issue", "49", *paths])
    assert (rc, capsys.readouterr().err.count("session_x") > 0) == (3, True)


@pytest.mark.parametrize("content", [None, "no session record", "unreadable"])
def test_missing_or_unreadable_record_fails_with_a_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], content: str | None
) -> None:
    if content == "unreadable":
        _transcript(tmp_path, monkeypatch, [_call("list_sessions", "t1"), _result("t1", "no ccr line here")])
    else:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "empty"))
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION_ID)
    rc, paths, err = _pull(tmp_path, capsys, "--tool", "list_sessions")
    assert (rc, paths) == (1, [])
    assert err.strip() != ""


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
