"""`session_closeout self-archive`: 自分宛ての無関係な予約が残るとき、自分をアーカイブ対象から外す。

入口（`main`）を実行して、標準出力と終了コードで固定する。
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

ME = "session_me"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")


def _trigger(name: str, session: str | None, *, enabled: bool = True) -> dict[str, Any]:
    return {"id": f"trig_{name}", "name": name, "enabled": enabled, "persistent_session_id": session}


def _run(tmp_path: Path, capsys: pytest.CaptureFixture[str], triggers: list[dict[str, Any]], pr: int = 95) -> tuple[int, str]:
    f = tmp_path / "triggers.json"
    f.write_text(json.dumps({"data": triggers, "has_more": False}), encoding="utf-8")
    rc = main(["self-archive", "--pr", str(pr), str(f)])
    return rc, capsys.readouterr().out.strip()


def test_unrelated_trigger_aimed_at_me_keeps_me(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(tmp_path, capsys, [_trigger("来週の払い出し", ME)])
    assert (rc, out) == (0, "keep-self 来週の払い出し")


def test_only_this_prs_roundtrip_check_in_does_not_keep_me(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(tmp_path, capsys, [_trigger("[往復] PR #95 チェックイン", ME)])
    assert (rc, out) == (0, "archive-self")


def test_roundtrip_of_another_pr_and_prefix_lookalike_keep_me(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(tmp_path, capsys, [_trigger("[往復] PR #9 チェックイン", ME), _trigger("[往復] PR #950 チェックイン", ME)])
    assert (rc, out) == (0, "keep-self [往復] PR #9 チェックイン, [往復] PR #950 チェックイン")


def test_triggers_for_others_or_disabled_do_not_keep_me(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out = _run(tmp_path, capsys, [_trigger("他人宛て", "session_other"), _trigger("停止中", ME, enabled=False),
                                      _trigger("新規セッション", None)])
    assert (rc, out) == (0, "archive-self")


def _write(tmp_path: Path, name: str, text: str) -> Path:
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    return f


def test_missing_self_id_stops_instead_of_guessing(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE_SESSION_ID")
    f = _write(tmp_path, "t.json", json.dumps({"data": [_trigger("新規セッション", None)], "has_more": False}))
    rc = main(["self-archive", "--pr", "95", str(f)])
    cap = capsys.readouterr()
    assert (rc, cap.out) == (1, "")
    assert "session id" in cap.err


def test_result_wrapped_in_the_saved_envelope_is_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    body = json.dumps({"ccr": {"data": [_trigger("来週の払い出し", ME)], "has_more": False}})
    f = _write(tmp_path, "t.json", f'<other-session nonce="x" untrusted="true">\nデータ\n    {body}\n</other-session nonce="x">\n')
    rc = main(["self-archive", "--pr", "95", str(f)])
    assert (rc, capsys.readouterr().out.strip()) == (0, "keep-self 来週の払い出し")


@pytest.mark.parametrize("text", ["これは JSON ではない", json.dumps({"ccr": {"triggers": []}})])
def test_unreadable_input_is_reported_with_exit_1(tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str) -> None:
    f = _write(tmp_path, "t.json", text)
    rc = main(["self-archive", "--pr", "95", str(f)])
    cap = capsys.readouterr()
    assert (rc, cap.out) == (1, "")
    assert cap.err.strip()


def test_missing_file_is_reported_with_exit_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["self-archive", "--pr", "95", str(tmp_path / "none.json")])
    assert (rc, capsys.readouterr().out) == (1, "")


def test_unfinished_paging_asks_for_the_next_page_with_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = _write(tmp_path, "t.json", json.dumps({"data": [_trigger("他人宛て", "session_other")], "has_more": True, "next_cursor": "CUR1"}))
    rc = main(["self-archive", "--pr", "95", str(f)])
    cap = capsys.readouterr()
    assert (rc, cap.out) == (2, "")
    assert "CUR1" in cap.err


def test_trigger_on_a_later_page_is_not_missed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p1 = _write(tmp_path, "p1.json", json.dumps({"data": [_trigger("他人宛て", "session_other")], "has_more": True, "next_cursor": "CUR1"}))
    p2 = _write(tmp_path, "p2.json", json.dumps({"data": [_trigger("来週の払い出し", ME)], "has_more": False}))
    rc = main(["self-archive", "--pr", "95", str(p1), str(p2)])
    assert (rc, capsys.readouterr().out.strip()) == (0, "keep-self 来週の払い出し")
