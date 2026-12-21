"""`session_closeout threads`: PR の未対応スレッドを役割別に出す。偽の GitHub port（`StubGitHub`）を差して CLI を呼ぶ。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from stub_github import StubGitHub

from session_closeout.__main__ import main
from session_closeout.threads import ReviewThread, ThreadComment

REPO = "acme/widgets"
PR = 7
APPROVAL = "[レビュー] 判断の変更の承認依頼（オーナー宛て。修正側は返信しない）"


def _thread(first_id: int, *bodies: str, resolved: bool = False, path: str = "a.py", line: int | None = 3) -> ReviewThread:
    """コメントの id は `first_id` から 1 ずつ増える（出力の `thread_id` は先頭のコメントの id）。"""
    return ReviewThread(path, line, resolved, tuple(ThreadComment(first_id + n, body) for n, body in enumerate(bodies)))


def _github(*threads: ReviewThread) -> StubGitHub:
    return StubGitHub(review_threads=lambda pr: list(threads))


def _run(github: StubGitHub, role: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, Any, str]:
    """(終了コード, 標準出力の JSON（出力が無ければ None）, 標準エラー)。"""
    code = main(["threads", "--pr", str(PR), "--role", role, "--repo", REPO], github=github)
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if captured.out.strip() else None, captured.err


def test_fixer_gets_threads_whose_last_word_is_not_their_own(capsys: pytest.CaptureFixture[str]) -> None:
    github = _github(
        _thread(11, "[レビュー] 直して"),
        _thread(21, "[レビュー] ここ", "[修正] 直した"),
        _thread(31, "[レビュー] 一", "[修正] 二", "[レビュー] 三やはり違う", path="b.py", line=None),
    )

    code, out, _ = _run(github, "fixer", capsys)

    assert code == 0
    assert out == [
        {"thread_id": 11, "path": "a.py", "line": 3, "comments": [{"id": 11, "body": "[レビュー] 直して"}]},
        {"thread_id": 31, "path": "b.py", "line": None, "comments": [
            {"id": 31, "body": "[レビュー] 一"}, {"id": 32, "body": "[修正] 二"}, {"id": 33, "body": "[レビュー] 三やはり違う"}]},
    ]


def test_fixer_skips_resolved_threads_and_the_owner_approval_request(capsys: pytest.CaptureFixture[str]) -> None:
    github = _github(
        _thread(11, "[レビュー] 済み", resolved=True),
        _thread(21, APPROVAL + "\n中身"),
        _thread(31, APPROVAL, "オーナー: 承認します"),
    )

    code, out, _ = _run(github, "fixer", capsys)

    assert (code, out) == (0, [])


def test_reviewer_gets_open_threads_whose_last_word_is_not_their_own_but_not_the_owner_approval_request(
        capsys: pytest.CaptureFixture[str]) -> None:
    # 承認依頼スレッドはオーナー宛てで、レビュー側は resolve せず合意の判定からも外す（runbook 7-1a）。差し戻しは人の返信なので、スレッドを直接読む。
    github = _github(
        _thread(11, "[レビュー] 未返信"),
        _thread(21, "[レビュー] ここ", "[修正] 直した"),
        _thread(31, "[レビュー] 済", "[修正] 直した", resolved=True),
        _thread(41, "[レビュー] 一", "[修正] 二", "[レビュー] やはり違う"),
        _thread(51, APPROVAL, "[修正] 返信してしまった"),
        _thread(61, "[レビュー] ここ", "オーナー: 人が書いたコメント"),
    )

    code, out, _ = _run(github, "reviewer", capsys)

    assert code == 0
    assert [t["thread_id"] for t in out] == [21, 61]


def test_a_failed_read_is_reported_and_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    def failing(pr: int) -> list[ReviewThread]:
        raise ValueError(f"PR #{pr} のレビュースレッドを取れない: boom")

    code, out, err = _run(StubGitHub(review_threads=failing), "fixer", capsys)

    assert (code, out) == (1, None)
    assert f"PR #{PR} のレビュースレッドを取れない" in err
