"""child-tdd-seam.md: 払い出された修正側が PR 本文を書く前に、issue のコメントを全件読む手順を持つ。"""

from __future__ import annotations

from conftest import PLUGIN

DOC = PLUGIN / "skills" / "create-ccw-session" / "child-tdd-seam.md"


def test_PR本文を書く前にissueのコメントを全件読む手順がある() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert "PR 本文を書く前" in text
    assert "コメントを全件読む" in text


def test_未確認と書く項目は確認済みの記録を先に探す手順がある() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert "未確認" in text
    assert "確認済みの記録" in text
