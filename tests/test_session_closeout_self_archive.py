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
    f.write_text(json.dumps({"triggers": triggers}), encoding="utf-8")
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
