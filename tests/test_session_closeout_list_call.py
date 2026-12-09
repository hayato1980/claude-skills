"""`session_closeout list-call`: 呼び出し地点が次に呼ぶ `list_sessions(...)` を 1 行で受け取る（#123）。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import pytest

from session_closeout.__main__ import main


def test_page_gets_the_small_limit_call(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["list-call", "--for", "page"])
    assert rc == 0
    assert capsys.readouterr().out == "list_sessions(mine=true, limit=20)\n"


def test_closeout_gets_the_bundling_limit_call(capsys: pytest.CaptureFixture[str]) -> None:
    # session-closeout の束ねは全ページを読むので 100 件で引く（束ねの理由は session-closeout スキル）。
    assert main(["list-call", "--for", "closeout"]) == 0
    assert capsys.readouterr().out == "list_sessions(mine=true, limit=100)\n"


def test_unknown_purpose_is_rejected_before_printing(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["list-call", "--for", "nope"])
    assert capsys.readouterr().out == ""
