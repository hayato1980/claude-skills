"""`session_closeout list-call`: 呼び出し地点が次に呼ぶ `list_sessions(...)` を 1 行で受け取る（#123）。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import pytest

from session_closeout.__main__ import main


def test_gate_gets_the_small_limit_call(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["list-call", "--for", "gate"])
    assert rc == 0
    assert capsys.readouterr().out == "list_sessions(mine=true, limit=20)\n"


def test_closeout_gets_the_bundling_limit_call(capsys: pytest.CaptureFixture[str]) -> None:
    # session-closeout の束ねは全ページを読むので 100 件で引く（束ねの理由は session-closeout スキル）。
    assert main(["list-call", "--for", "closeout"]) == 0
    assert capsys.readouterr().out == "list_sessions(mine=true, limit=100)\n"


def test_unknown_purpose_stops_with_input_failure(capsys: pytest.CaptureFixture[str]) -> None:
    # 終了コード 2 は「ページが足りない」の意味で使っているので、使い方の誤りは 1 にする。
    assert main(["list-call", "--for", "nope"]) == 1
    assert capsys.readouterr().out == ""
