"""`session_closeout events`: list_events の保存ファイルから人の文・assistant の文・result を時系列に出す。"""

from __future__ import annotations

from pathlib import Path

import pytest

from session_closeout.__main__ import main
from transcript_fixture import envelope

DUMP = Path(__file__).parent / "fixtures" / "list_events_dump.txt"


def test_prints_user_text_assistant_text_and_result_in_order(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["events", str(DUMP)]) == 0
    assert capsys.readouterr().out.splitlines() == ["[user] hi", "first reply", "second reply", "[result success is_error=false] final text"]


def test_unreadable_file_fails_with_its_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.txt"
    bad.write_text("no json here\n", encoding="utf-8")
    assert main(["events", str(bad)]) == 1
    assert str(bad) in capsys.readouterr().err


def test_plain_json_without_the_saved_file_wrapper_is_read_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    plain = tmp_path / "plain.json"
    plain.write_text('{"ccr":{"data":[{"result":{"internal_anthropic_catchall":{"subtype":"success","is_error":true,"result":"x"}}}]}}',
                     encoding="utf-8")
    assert main(["events", str(plain)]) == 0
    assert capsys.readouterr().out.strip() == "[result success is_error=true] x"


def _event(kind: str, content: object, **extra: object) -> dict[str, object]:
    return {kind: {"internal_anthropic_catchall": {"message": {"content": content}, **extra}}}


def _dump(tmp_path: Path, *events: dict[str, object]) -> Path:
    path = tmp_path / "dump.txt"
    path.write_text(envelope({"data": list(events)}), encoding="utf-8")
    return path


def test_prints_only_what_a_person_said_among_user_events(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dump = _dump(tmp_path,
                 _event("user", [{"type": "text", "text": "マージしてよい"}]),
                 _event("user", [{"type": "text", "text": "Base directory for this skill: x"}], isSynthetic=True),
                 _event("user", "You are the Spec axis of a code review", parent_tool_use_id="toolu_2"),
                 _event("user", [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "ツールの出力"}]))
    assert main(["events", str(dump)]) == 0
    assert capsys.readouterr().out.splitlines() == ["[user] マージしてよい"]


def test_prints_user_text_between_assistant_texts_in_the_order_of_the_events(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = {"result": {"internal_anthropic_catchall": {"subtype": "success", "is_error": False, "result": "完了"}}}
    dump = _dump(tmp_path,
                 _event("assistant", [{"type": "text", "text": "マージします"}]),
                 _event("user", "待って"),
                 _event("assistant", [{"type": "text", "text": "止めました"}]),
                 result)
    assert main(["events", str(dump)]) == 0
    assert capsys.readouterr().out.splitlines() == ["マージします", "[user] 待って", "止めました", "[result success is_error=false] 完了"]


def test_marks_every_line_of_a_multiline_user_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dump = _dump(tmp_path,
                 _event("user", "マージは待って。\n\n- 先に README を直す"),
                 _event("assistant", [{"type": "text", "text": "README を直しました"}]))
    assert main(["events", str(dump)]) == 0
    assert capsys.readouterr().out.splitlines() == ["[user] マージは待って。", "[user] ", "[user] - 先に README を直す", "README を直しました"]
