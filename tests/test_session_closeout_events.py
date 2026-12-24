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


def _dump(tmp_path: Path, *contents: tuple[object, dict[str, object]]) -> Path:
    events = [{"user": {"internal_anthropic_catchall": {"message": {"content": content}, **extra}}} for content, extra in contents]
    path = tmp_path / "dump.txt"
    path.write_text(envelope({"data": events}), encoding="utf-8")
    return path


def test_prints_only_what_a_person_said_among_user_events(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dump = _dump(tmp_path,
                 ([{"type": "text", "text": "マージしてよい"}], {}),
                 ([{"type": "text", "text": "Base directory for this skill: x"}], {"isSynthetic": True}),
                 ("You are the Spec axis of a code review", {"parent_tool_use_id": "toolu_2"}),
                 ([{"type": "tool_result", "tool_use_id": "toolu_1", "content": "ツールの出力"}], {}))
    assert main(["events", str(dump)]) == 0
    assert capsys.readouterr().out.splitlines() == ["[user] マージしてよい"]
