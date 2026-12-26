"""`session_closeout counterpart` の呼び足し: 記録（jsonl）から結果を読み、足りなければ `call` 行で呼び足しを頼む。

終了コード 2 = 呼び足しが要る / 0 = 判定 / 1 = 人へ渡す。stdout の行頭の語は `call` / `rerun` / `found` / `none` / `ambiguous`。
"""

from __future__ import annotations

from transcript_fixture import bash_call, envelope, tool_call, tool_result, write_transcript

from pathlib import Path
from typing import Any

import pytest
from conftest import REDO, unmarked

from session_closeout.__main__ import main
from session_closeout.bundles import LIST_SESSIONS_LIMIT

REPO = "acme/widgets"
REPO_URL = "https://github.com/acme/widgets"
ISSUE_BRANCH = "claude/issue-49"
START = {"type": "user", "uuid": "start", "message": {"content": "begin"}}


@pytest.fixture(autouse=True)
def _own_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")


def _counterpart(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
    rc = main(["counterpart", "--repo", REPO, *argv])
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def _self_detail(created_at: str = "2026-12-06T05:40:36Z", parent: str | None = None) -> str:
    body: dict[str, Any] = {"id": "session_me", "created_at": created_at, "session_context": {"sources": [{"git_repository": {"url": REPO_URL}}]}}
    if parent:
        body["parent_session_id"] = parent
    return envelope(body)


def test_first_run_asks_for_get_session_and_names_the_cursor_to_rerun_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49")
    assert rc == 2
    assert unmarked(out) == ["call get_session {}", f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor r-t0"]


def _row(sid: str, tags: list[str], *, created_at: str = "2026-12-06T06:00:00Z") -> dict[str, Any]:
    return {"id": sid, "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED", "tags": tags,
            "title": sid, "created_at": created_at}


def _detail(sid: str, revision: str | None, *, parent: str | None = None, tags: list[str] | None = None) -> str:
    repo: dict[str, Any] = {"url": REPO_URL}
    if revision:
        repo["revision"] = revision
    body: dict[str, Any] = {"id": sid, "tags": tags or [], "session_context": {"sources": [{"git_repository": repo}]}}
    if parent:
        body["parent_session_id"] = parent
    return envelope(body)


def _listing(rows: list[dict[str, Any]], *, has_more: bool = False) -> str:
    return envelope({"data": rows, "has_more": has_more, "last_id": rows[-1]["id"] if rows else None})


def _exchange(call_id: str, tool: str, args: dict[str, Any], text: str, *, is_error: bool = False) -> list[dict[str, Any]]:
    return [tool_call(tool, call_id, args), tool_result(call_id, text, is_error=is_error)]


def test_reviewer_asks_for_the_children_listing_after_its_own_get_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [START, *_exchange("g", "get_session", {}, _self_detail())]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert rc == 2
    assert out == [f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor start"]


def test_reviewer_is_settled_by_the_only_child_without_reading_the_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [START, *_exchange("g", "get_session", {}, _self_detail()),
              *_exchange("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, _listing([_row("session_rev", ["issue-49"])])),
              *_exchange("d", "get_session", {"session_id": "session_rev"}, _detail("session_rev", ISSUE_BRANCH, parent="session_me", tags=["issue-49"]))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (0, ["found session_rev"])


def test_fixer_asks_for_its_parent_from_its_own_get_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [START, *_exchange("g", "get_session", {}, _self_detail(parent="session_fix"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--want", "fixer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (2, ['call get_session {"session_id":"session_fix"}', "rerun --cursor start"])
    events += _exchange("p", "get_session", {"session_id": "session_fix"}, _detail("session_fix", "main", tags=["issue-49"]))
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--want", "fixer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (0, ["found session_fix"])


def _no_children_flow(extra: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """子の無いセッション: children=true は data の無い短い結果を返す。続けて mine=true の一覧を頼む。"""
    return [START, *_exchange("g", "get_session", {}, _self_detail()),
            *_exchange("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"has_more": False})), *extra]


def test_counterpart_is_found_by_reading_the_pages_and_confirming_each_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    extra = [*_exchange("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, _listing([_row("session_rev", ["issue-49"])]))]
    write_transcript(tmp_path, monkeypatch, _no_children_flow(extra))
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (2, ['call get_session {"session_id":"session_rev"}', "rerun --cursor start"])
    extra += _exchange("d", "get_session", {"session_id": "session_rev"}, _detail("session_rev", ISSUE_BRANCH))
    write_transcript(tmp_path, monkeypatch, _no_children_flow(extra))
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (0, ["found session_rev"])


def test_next_page_is_asked_with_after_id_when_more_pages_are_needed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    extra = [*_exchange("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT},
                        _listing([_row("session_x", ["issue-7"], created_at="2026-12-06T07:00:00Z")], has_more=True))]
    write_transcript(tmp_path, monkeypatch, _no_children_flow(extra))
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert rc == 2
    assert out[0] == f'call list_sessions {{"mine":true,"limit":{LIST_SESSIONS_LIMIT},"after_id":"session_x"}}'


def test_results_before_the_cursor_are_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 前のラウンドで取った自分の get_session の結果が記録に残っていても、起点より前なので使わず、改めて頼む。
    old = _exchange("old", "get_session", {}, _self_detail())
    write_transcript(tmp_path, monkeypatch, [*old, START])
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49")
    assert (rc, unmarked(out)) == (2, ["call get_session {}", f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor start"])


def test_a_call_with_different_arguments_is_handed_to_a_human_showing_the_actual_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [START, *_exchange("g", "get_session", {"session_id": "session_other"}, _detail("session_other", "main"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert '{"session_id": "session_other"}' in err


def test_a_failed_call_is_handed_to_a_human_not_read_as_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [START, *_exchange("g", "get_session", {}, "permission denied", is_error=True)]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert "get_session" in err


def test_a_cursor_missing_from_the_record_is_handed_to_a_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "elsewhere")
    assert (rc, out) == (1, [])
    assert "elsewhere" in err


def test_asking_for_the_same_call_three_times_without_a_matching_result_is_handed_to_a_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rerun = "session_closeout.sh counterpart --want reviewer --issue 49 --cursor start"
    reruns = [e for i in range(3) for e in (bash_call(f"b{i}", rerun), tool_result(f"b{i}", "call get_session {}\n" + f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}' + "\nrerun --cursor start"))]
    write_transcript(tmp_path, monkeypatch, [START, *reruns])
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert "get_session" in err
    write_transcript(tmp_path, monkeypatch, [START, *reruns[:4]])
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert rc == 2


def test_reruns_whose_output_was_saved_to_a_file_are_counted_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 前の再実行の出力が保存ファイルに落ちても、その本文で「同じ呼び足し」を数える（数えないと 3 回で人へ渡す安全側が効かない）。
    rerun = "session_closeout.sh counterpart --want reviewer --issue 49 --cursor start"
    body = "call get_session {}\n" + f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}' + "\nrerun --cursor start"
    events = [START]
    for i in range(3):
        saved = tmp_path / f"out{i}.txt"
        saved.write_text(body, encoding="utf-8")
        events += [bash_call(f"b{i}", rerun), tool_result(f"b{i}", f"Output has been saved to {saved}.\nFormat: text")]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert "get_session" in err


def test_a_rerun_whose_saved_output_cannot_be_read_is_not_counted_as_the_same_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 保存先が消えている前の再実行は「同じ呼び足し」に数えない。読めないことで、呼び足しの代わりに人へ渡さない。
    rerun = "session_closeout.sh counterpart --want reviewer --issue 49 --cursor start"
    body = "call get_session {}\n" + f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}' + "\nrerun --cursor start"
    events = [START]
    for i, name in enumerate(["out0.txt", "out1.txt", "gone.txt"]):
        saved = tmp_path / name
        if name != "gone.txt":
            saved.write_text(body, encoding="utf-8")
        events += [bash_call(f"b{i}", rerun), tool_result(f"b{i}", f"Output has been saved to {saved}.\nFormat: text")]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out[-1]) == (2, "rerun --cursor start")


def test_a_multi_stage_flow_reaches_a_verdict_even_with_many_reruns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 呼び足しが毎回進んでいる列は、再実行が 3 回を超えても人へ渡さない（頼む中身が変わるので「同じ呼び足し」ではない）。
    rerun = "session_closeout.sh counterpart --want reviewer --issue 49 --cursor start"
    stages = [("g", "get_session", {}, _self_detail(), "call get_session {}"),
              ("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"has_more": False}),
               f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}'),
              ("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, _listing([_row("session_rev", ["issue-49"])]),
               f'call list_sessions {{"mine":true,"limit":{LIST_SESSIONS_LIMIT}}}'),
              ("d", "get_session", {"session_id": "session_rev"}, _detail("session_rev", ISSUE_BRANCH),
               'call get_session {"session_id":"session_rev"}')]
    events = [START]
    for i, (cid, tool, args, text, line) in enumerate(stages):
        events += [bash_call(f"b{i}", rerun), tool_result(f"b{i}", f"{line}\nrerun --cursor start"), *_exchange(cid, tool, args, text)]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (0, ["found session_rev"])


@pytest.mark.parametrize("argv", [
    pytest.param(["counterpart", "--want", "reviewer", "--issue", "49", "rerun", "--cursor", "start"], id="appended"),
    pytest.param(["counterpart", "rerun", "--cursor", "start"], id="in-place-of-the-arguments"),
    pytest.param(["rerun", "--cursor", "start"], id="in-place-of-the-command"),
    pytest.param(["roundtrip", "wait", "--pr", "1", "--role", "fixer", "rerun", "--cursor", "start"], id="roundtrip"),
    pytest.param(["self-archive", "--pr", "1", "rerun", "--cursor", "start"], id="self-archive"),
])
def test_a_rerun_that_keeps_the_word_rerun_is_told_how_to_type_it(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(argv)
    cap = capsys.readouterr()
    assert (rc, cap.out) == (2, "")
    assert cap.err.splitlines()[-1] == REDO


@pytest.mark.parametrize(("first", "dropped", "called"), [
    pytest.param(["--want", "reviewer", "--child", "session_rev", "--since", "2026-12-06T05:40:36Z"], ["--want", "reviewer"],
                 ("get_session", {"session_id": "session_rev"}), id="child-and-since"),
    pytest.param(["--want", "fixer", "--parent", "session_rev"], ["--want", "fixer"],
                 ("get_session", {"session_id": "session_rev"}), id="parent"),
])
def test_a_rerun_without_the_first_arguments_is_told_to_give_them_again(
    first: list[str], dropped: list[str], called: tuple[str, dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str]
) -> None:
    # 起点は初回の Bash 呼び出しの行になる。初回の出力は起点より後に結果だけが並ぶ。
    events = [START, bash_call("b0", "session_closeout.sh counterpart")]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, "--issue", "49", *first)
    assert (rc, unmarked(out)[-1]) == (2, "rerun --cursor u-b0")
    cursor = out[-1].split()[1:]
    events += [tool_result("b0", "\n".join(out)), *_exchange("d", *called, _detail("session_rev", ISSUE_BRANCH, parent="session_me"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--issue", "49", *dropped, *cursor)
    assert (rc, out) == (1, [])
    assert err.splitlines()[-1] == REDO


def test_a_call_no_run_asked_for_is_still_handed_to_a_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 前の実行の出力が記録にあっても、そこで頼んでいない引数の呼び出しは、呼び方の誤りにしない。
    events = [START, bash_call("b0", "session_closeout.sh counterpart"), tool_result("b0", "call get_session {}\nrerun --cursor start"),
              *_exchange("g", "get_session", {"session_id": "session_other"}, _detail("session_other", "main"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert err.splitlines()[-1] == "次: 機械では進められない。上の理由を伝えて人へ渡す"


def test_a_pr_rerun_without_head_is_told_to_give_the_arguments_again(capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--pr", "95", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert err.splitlines()[-1] == REDO


def test_following_the_redo_step_gets_out_after_a_wrong_rerun_has_already_been_answered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 引数を落とした再実行が新しい call 行を出し、呼び手がそれも呼んだ後。同じ起点のままでは、その結果が残り続ける。
    args = ["--want", "reviewer", "--issue", "49", "--since", "2026-12-06T05:40:36Z"]
    children = {"children": True, "limit": LIST_SESSIONS_LIMIT}
    events = [START, bash_call("b0", "counterpart"),
              tool_result("b0", f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}\nrerun --cursor start'),
              *_exchange("c", "list_sessions", children, envelope({"has_more": False})),
              *_exchange("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, _listing([_row("session_rev", ["issue-49"])])),
              bash_call("b1", "counterpart"), tool_result("b1", "call get_session {}\nrerun --cursor start"),
              *_exchange("g", "get_session", {}, _self_detail())]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, *args, "--cursor", "start")
    assert (rc, out, err.splitlines()[-1]) == (1, [], REDO)
    rc, out, _ = _counterpart(capsys, *args)
    assert (rc, unmarked(out)) == (2, [f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor r-g"])


def test_an_unreadable_call_line_in_an_earlier_output_keeps_the_reason_for_the_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events = [START, bash_call("b0", "counterpart"), tool_result("b0", 'call get_session {"session_id":"sess\nrerun --cursor start'),
              *_exchange("g", "get_session", {"session_id": "session_other"}, _detail("session_other", "main"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", "--cursor", "start")
    assert (rc, out) == (1, [])
    assert "引数が書き換えられた" in err and err.splitlines()[-1] == "次: 機械では進められない。上の理由を伝えて人へ渡す"


@pytest.mark.parametrize("argv", [
    pytest.param(["body-check", "--pr", "1"], id="body-check"),
    pytest.param(["threads", "--pr", "1", "--role", "fixer"], id="threads"),
    pytest.param(["dispatch-args", "--issue", "1", "--flow", "tdd"], id="dispatch-args"),
    pytest.param(["dispatch-record", "--issue", "1", "--session", "s", "--flow", "tdd"], id="dispatch-record"),
])
def test_a_subcommand_that_takes_no_cursor_is_not_told_to_redo(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main([*argv, "--cursor", "start"])
    assert "次:" not in capsys.readouterr().err


def test_a_rerun_without_head_is_told_to_give_the_first_arguments_instead_of_answering_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 落としても呼ぶ呼び出しは変わらず、対象ブランチだけが claude/issue-49 に戻る形。
    args = ["--want", "reviewer", "--issue", "49", "--head", "feature/widgets"]
    events = [START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _counterpart(capsys, *args)
    assert rc == 2
    cursor = out[-1].split()[1:]
    events += [*_exchange("g", "get_session", {}, _self_detail()),
               *_exchange("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"has_more": False})),
               *_exchange("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, _listing([_row("session_rev", ["issue-49"])])),
               *_exchange("d", "get_session", {"session_id": "session_rev"}, _detail("session_rev", "feature/widgets"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, "--want", "reviewer", "--issue", "49", *cursor)
    assert (rc, out, err.splitlines()[-1]) == (1, [], REDO)
    rc, out, _ = _counterpart(capsys, *args, *cursor)
    assert (rc, out) == (0, ["found session_rev"])


def test_a_rerun_with_the_first_arguments_is_still_handed_to_a_human_after_the_same_calls_are_asked_three_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["--want", "reviewer", "--issue", "49"]
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _counterpart(capsys, *args)
    assert rc == 2
    command = " ".join(["session_closeout.sh counterpart", *args, out[-1].removeprefix("rerun ")])
    reruns = [e for i in range(3) for e in (bash_call(f"b{i}", command), tool_result(f"b{i}", "\n".join(out)))]
    write_transcript(tmp_path, monkeypatch, [START, *reruns])
    rc, second, err = _counterpart(capsys, *args, *out[-1].split()[1:])
    assert (rc, second) == (1, [])
    assert "3 回頼んだ" in err and err.splitlines()[-1] == "次: 機械では進められない。上の理由を伝えて人へ渡す"


def test_a_rerun_with_other_arguments_is_told_to_redo_also_where_no_verdict_step_is_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    assert main(["self-archive", "--pr", "1"]) == 2
    cursor = capsys.readouterr().out.splitlines()[-1].split()[1:]
    assert main(["self-archive", "--pr", "2", *cursor]) == 1
    cap = capsys.readouterr()
    assert (cap.out, cap.err.splitlines()[-1]) == ("", REDO)


def test_a_call_asked_by_another_run_from_the_same_start_is_told_to_redo_not_handed_to_a_human(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 2 つの初回を並べて呼ぶと、同じ起点で指紋の違う `rerun` 行が出る。相手の呼び出しは、引数の書き換えではない。
    runs = [["--want", "reviewer", "--issue", "49", "--child", "session_a"], ["--want", "reviewer", "--issue", "50", "--child", "session_b"]]
    write_transcript(tmp_path, monkeypatch, [START])
    outputs = [_counterpart(capsys, *args)[1] for args in runs]
    events = [START]
    for i, (out, sid) in enumerate(zip(outputs, ["session_a", "session_b"])):
        events += [bash_call(f"b{i}", "counterpart"), tool_result(f"b{i}", "\n".join(out)),
                   *_exchange(f"d{i}", "get_session", {"session_id": sid}, _detail(sid, "main"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _counterpart(capsys, *runs[0], *outputs[0][-1].split()[1:])
    assert (rc, out, err.splitlines()[-1]) == (1, [], REDO)
