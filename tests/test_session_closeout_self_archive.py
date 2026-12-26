"""`session_closeout self-archive`: 自分宛ての無関係な予約が残るとき、自分をアーカイブ対象から外す。

入口（`main`）を実行して、標準出力と終了コードで固定する。
"""

from __future__ import annotations

from call_answerer import Triggers, answer_calls
from transcript_fixture import envelope, tool_call, tool_result, write_transcript

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import next_steps, unmarked

from session_closeout.__main__ import main

pytestmark = pytest.mark.usefixtures("record")

ME = "session_me"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")


def _trigger(name: str, session: str | None, *, enabled: bool = True) -> dict[str, Any]:
    return {"id": f"trig_{name}", "name": name, "enabled": enabled, "persistent_session_id": session}


def _run(capsys: pytest.CaptureFixture[str], triggers: list[dict[str, Any]], pr: int = 95) -> tuple[int, str]:
    rc = answer_calls(capsys, ["self-archive", "--pr", str(pr)], [Triggers({"data": triggers, "has_more": False})])
    return rc, capsys.readouterr().out.strip()


def test_unrelated_trigger_aimed_at_me_keeps_me(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(capsys, [_trigger("来週の dispatch", ME)])
    assert (rc, out) == (0, "keep-self 来週の dispatch")


def test_only_this_prs_roundtrip_check_in_does_not_keep_me(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(capsys, [_trigger("[往復] PR #95 チェックイン", ME)])
    assert (rc, out) == (0, "archive-self")


def test_roundtrip_of_another_pr_and_prefix_lookalike_keep_me(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(capsys, [_trigger("[往復] PR #9 チェックイン", ME), _trigger("[往復] PR #950 チェックイン", ME)])
    assert (rc, out) == (0, "keep-self [往復] PR #9 チェックイン, [往復] PR #950 チェックイン")


def test_triggers_for_others_or_disabled_do_not_keep_me(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(capsys, [_trigger("他人宛て", "session_other"), _trigger("停止中", ME, enabled=False),
                                      _trigger("新規セッション", None)])
    assert (rc, out) == (0, "archive-self")


def test_missing_self_id_stops_instead_of_guessing(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE_SESSION_ID")
    rc = answer_calls(capsys, ["self-archive", "--pr", "95"], [Triggers({"data": [_trigger("新規セッション", None)], "has_more": False})])
    cap = capsys.readouterr()
    assert (rc, cap.out) == (1, "")
    assert "session id" in cap.err
    assert cap.err.strip().endswith("判定できないので、自動では自分をアーカイブせず、承認表でオーナーに聞く。")


def test_result_wrapped_in_the_saved_envelope_is_read(capsys: pytest.CaptureFixture[str]) -> None:
    body = json.dumps({"ccr": {"data": [_trigger("来週の dispatch", ME)], "has_more": False}})
    wrapped = f'<other-session nonce="x" untrusted="true">\nデータ\n    {body}\n</other-session nonce="x">\n'
    rc = answer_calls(capsys, ["self-archive", "--pr", "95"], [Triggers(wrapped)])
    assert (rc, capsys.readouterr().out.strip()) == (0, "keep-self 来週の dispatch")


@pytest.mark.parametrize("text", ["これは JSON ではない", json.dumps({"ccr": {"triggers": []}})])
def test_unreadable_input_is_reported_with_exit_1(capsys: pytest.CaptureFixture[str], text: str) -> None:
    rc = answer_calls(capsys, ["self-archive", "--pr", "95"], [Triggers(text)])
    cap = capsys.readouterr()
    assert (rc, cap.out) == (1, "")
    assert cap.err.strip()


def test_unfinished_paging_asks_for_the_next_page_with_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    page = Triggers({"data": [_trigger("他人宛て", "session_other")], "has_more": True, "next_cursor": "CUR1"})
    rc = answer_calls(capsys, ["self-archive", "--pr", "95"], [page])
    cap = capsys.readouterr()
    assert (rc, unmarked(cap.out.splitlines())) == (2, ['call list_triggers {"enabled":true,"limit":100,"cursor":"CUR1"}', "rerun --cursor start"])


def test_trigger_on_a_later_page_is_not_missed(capsys: pytest.CaptureFixture[str]) -> None:
    p1 = Triggers({"data": [_trigger("他人宛て", "session_other")], "has_more": True, "next_cursor": "CUR1"})
    p2 = Triggers({"data": [_trigger("来週の dispatch", ME)], "has_more": False})
    rc = answer_calls(capsys, ["self-archive", "--pr", "95"], [p1, p2])
    assert (rc, capsys.readouterr().out.strip()) == (0, "keep-self 来週の dispatch")


# --- 呼び足し: 記録から読み、足りなければ `call` 行で頼む ---

START = {"type": "user", "uuid": "start", "message": {"content": "begin"}}
CALL_PAGE_1 = 'call list_triggers {"enabled":true,"limit":100}'
PAGE_1_ARGS = {"enabled": True, "limit": 100}


def _self_archive(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
    rc = main(["self-archive", "--pr", "95", *argv])
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def test_first_run_asks_for_the_trigger_list_and_names_the_cursor_to_rerun_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _self_archive(capsys)
    assert (rc, unmarked(out)) == (2, [CALL_PAGE_1, "rerun --cursor start"])


def test_a_call_says_to_call_the_lines_and_rerun_with_the_rerun_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, _, err = _self_archive(capsys)
    steps = next_steps(err)
    assert rc == 2 and len(steps) == 1 and "引数のまま" in steps[0] and "rerun 行" in steps[0]


def test_a_verdict_adds_no_next_step_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    result = envelope({"data": [_trigger("来週の dispatch", ME)], "has_more": False})
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_triggers", "t1", PAGE_1_ARGS), tool_result("t1", result)])
    rc, _, err = _self_archive(capsys, "--cursor", "start")
    assert rc == 0 and next_steps(err) == []


def test_rerun_reads_the_result_from_the_record_and_decides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = envelope({"data": [_trigger("来週の dispatch", ME)], "has_more": False})
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_triggers", "t1", PAGE_1_ARGS), tool_result("t1", result)])
    rc, out, _ = _self_archive(capsys, "--cursor", "start")
    assert (rc, out) == (0, ["keep-self 来週の dispatch"])


def test_rerun_asks_for_the_next_page_with_the_cursor_and_does_not_decide_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = envelope({"data": [_trigger("他人宛て", "session_other")], "has_more": True, "next_cursor": "CUR1"})
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_triggers", "t1", PAGE_1_ARGS), tool_result("t1", result)])
    rc, out, _ = _self_archive(capsys, "--cursor", "start")
    assert (rc, out) == (2, ['call list_triggers {"enabled":true,"limit":100,"cursor":"CUR1"}', "rerun --cursor start"])


def test_trigger_on_the_second_page_is_found_through_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    p1 = envelope({"data": [_trigger("他人宛て", "session_other")], "has_more": True, "next_cursor": "CUR1"})
    p2 = envelope({"data": [_trigger("来週の dispatch", ME)], "has_more": False})
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_triggers", "t1", PAGE_1_ARGS), tool_result("t1", p1),
                                        tool_call("list_triggers", "t2", {**PAGE_1_ARGS, "cursor": "CUR1"}), tool_result("t2", p2)])
    rc, out, _ = _self_archive(capsys, "--cursor", "start")
    assert (rc, out) == (0, ["keep-self 来週の dispatch"])


def test_missing_self_id_stops_before_asking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE_SESSION_ID")
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _self_archive(capsys)
    assert (rc, out) == (1, [])
    assert "session id" in err


def test_pull_is_no_longer_a_word_of_the_cli(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["pull", "--tool", "list_triggers", "--out", "x"])
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("name", ["[往復] PR #95 チェックイン 2/4", "[往復] PR #95 → レビュー側"])
def test_stepped_check_in_and_poke_of_this_pr_do_not_keep_me(capsys: pytest.CaptureFixture[str], name: str) -> None:
    rc, out = _run(capsys, [_trigger(name, ME)])
    assert (rc, out) == (0, "archive-self")


def test_stepped_check_in_of_another_pr_keeps_me(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(capsys, [_trigger("[往復] PR #950 チェックイン 1/4", ME)])
    assert (rc, out) == (0, "keep-self [往復] PR #950 チェックイン 1/4")
