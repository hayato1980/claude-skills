"""`session_closeout.environment`: 呼び出し環境から読む自分のセッションの識別子。

公開関数を実行して、返す値と失敗の言葉で固定する。
"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import pytest

from session_closeout.environment import current_session_id


def test_current_session_id_is_the_local_uuid_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0b8f1c52-aaaa-bbbb-cccc-1234567890ab")
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_unrelated")
    assert current_session_id() == "0b8f1c52-aaaa-bbbb-cccc-1234567890ab"


def test_a_missing_variable_is_reported_in_words(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with pytest.raises(ValueError, match="CLAUDE_CODE_SESSION_ID.*未設定"):
        current_session_id()
