"""既定の締め（先頭の語なし）の呼び足し: 結果ファイルを渡さず、記録から読む（#179）。

入口（`main`）を実行して、標準出力と終了コードで固定する。GitHub は偽の取得関数を注入する。
"""

from __future__ import annotations

from transcript_fixture import envelope, tool_call, tool_result, write_transcript
from stub_github import StubGitHub

from pathlib import Path
from typing import Any

import pytest

from session_closeout.__main__ import main
from session_closeout.bundles import CLOSEOUT_LIST_SESSIONS_LIMIT
from session_closeout.judge import IssueState, PullRequest

REPO = "acme/widgets"
START = {"type": "user", "uuid": "start", "message": {"content": "begin"}}
LIST_ARGS = {"mine": True, "limit": CLOSEOUT_LIST_SESSIONS_LIMIT}
CALL_LIST = f'call list_sessions {{"mine":true,"limit":{CLOSEOUT_LIST_SESSIONS_LIMIT}}}'


def _row(sid: str, tags: list[str], *, context: bool = True, revision: str | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {"id": sid, "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED",
                           "tags": tags, "title": sid}
    if context:
        repo: dict[str, Any] = {"url": "https://github.com/acme/widgets"}
        if revision:
            repo["revision"] = revision
        row["session_context"] = {"sources": [{"git_repository": repo}]}
    return row


def _merged(issue: int) -> IssueState:
    return IssueState(state="closed", prs=[PullRequest(number=issue + 100, state="closed", merged=True, draft=False)])


def _closeout(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
    rc = main(["--repo", REPO, "--self-id", "me", *argv], github=StubGitHub(issue=_merged))
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def test_first_run_asks_for_the_session_list_and_names_the_cursor_to_rerun_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _closeout(capsys)
    assert (rc, out) == (2, [CALL_LIST, "rerun --cursor start"])


def _next_steps(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("次:")]


def test_a_call_says_to_call_the_lines_and_rerun_with_the_rerun_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, _, err = _closeout(capsys)
    steps = _next_steps(err)
    assert rc == 2 and len(steps) == 1 and "引数のまま" in steps[0] and "rerun 行" in steps[0]


def test_the_table_adds_no_next_step_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    result = _page([_row("impl", ["tdd", "issue-7"])])
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_sessions", "l1", LIST_ARGS), tool_result("l1", result)])
    rc, _, err = _closeout(capsys, "--cursor", "start")
    assert rc == 0 and _next_steps(err) == []


def _page(rows: list[dict[str, Any]], *, has_more: bool = False, last_id: str = "x") -> str:
    return envelope({"data": rows, "has_more": has_more, "last_id": last_id})


def test_rerun_reads_the_session_list_from_the_record_and_prints_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = _page([_row("impl", ["tdd", "issue-7"])])
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_sessions", "l1", LIST_ARGS), tool_result("l1", result)])
    rc, out, _ = _closeout(capsys, "--cursor", "start")
    assert rc == 0
    assert out[2] == "| #7 | 終了 | PR #107 merged | closed | #107(merged) | impl（修正側 / completed） |"


def test_rerun_asks_for_the_next_page_with_after_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = _page([_row("impl", ["issue-7"])], has_more=True, last_id="session_X")
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_sessions", "l1", LIST_ARGS), tool_result("l1", result)])
    rc, out, _ = _closeout(capsys, "--cursor", "start")
    assert (rc, out) == (2, [f'call list_sessions {{"mine":true,"limit":{CLOSEOUT_LIST_SESSIONS_LIMIT},"after_id":"session_X"}}', "rerun --cursor start"])


def test_rows_without_session_context_ask_for_get_session_and_use_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [_row("impl", ["tdd", "issue-7"], context=False), _row("rev", ["review-dialogue", "issue-7"], context=False)]
    listing = [START, tool_call("list_sessions", "l1", LIST_ARGS), tool_result("l1", _page(rows))]
    write_transcript(tmp_path, monkeypatch, listing)
    rc, out, _ = _closeout(capsys, "--cursor", "start")
    assert (rc, out) == (2, ['call get_session {"session_id":"impl"}', 'call get_session {"session_id":"rev"}', "rerun --cursor start"])

    def detail(sid: str, revision: str | None) -> str:
        repo = {"url": "https://github.com/acme/widgets", **({"revision": revision} if revision else {})}
        return envelope({"id": sid, "session_context": {"sources": [{"git_repository": repo}]}})

    write_transcript(tmp_path, monkeypatch, [*listing, tool_call("get_session", "g1", {"session_id": "impl"}), tool_result("g1", detail("impl", None)),
                                        tool_call("get_session", "g2", {"session_id": "rev"}), tool_result("g2", detail("rev", "claude/issue-7"))])
    rc, out, _ = _closeout(capsys, "--cursor", "start")
    assert rc == 0
    assert out[2] == ("| #7 | 終了 | PR #107 merged | closed | #107(merged) | "
                      "impl（修正側 / completed）<br>rev（レビュー側 / completed） |")


def test_a_call_whose_arguments_were_rewritten_is_handed_off_with_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_sessions", "l1", {"mine": True, "limit": 5}), tool_result("l1", _page([]))])
    rc, out, err = _closeout(capsys, "--cursor", "start")
    assert (rc, out) == (1, [])
    assert "引数が書き換えられた" in err
