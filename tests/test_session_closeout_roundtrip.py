"""`session_closeout roundtrip close|wait|end`: 往復の閉じ方と待ちの判定（#152）。

入口（`main`）を、セッションの記録（jsonl）を与えて実行し、標準出力と終了コードで固定する。
`do` 行は書く・実行して終わり、`call` 行は読む・結果を見て再実行。
"""

from __future__ import annotations

from transcript_fixture import envelope, tool_call, tool_result, write_transcript

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ADD_TARGET, REDO, next_steps
from stub_github import StubGitHub, pull_of

from session_closeout.__main__ import main
from session_closeout.bundles import LIST_SESSIONS_LIMIT
from session_closeout.judge import PullRequest
from session_closeout.threads import APPROVAL_REQUEST_MARK, ReviewThread, ThreadComment

REPO = "acme/widgets"
REPO_URL = "https://github.com/acme/widgets"
BRANCH = "claude/issue-49"
NOW = "2026-12-12T10:00:00Z"
START = {"type": "user", "uuid": "start", "message": {"content": "begin"}}
ROUND_PROMPT = "PR #95 のレビュー往復で相手がラウンドを終えた。review-dialogue スキルの runbook の自分の手順を実行せよ。"
MERGED_PROMPT = "PR #95 がマージされた。dev-workflow の retro-closeout スキルを実行せよ。"
START_REQUEST = "PR #95 のレビューを始めてほしい。"
QUESTION = "PR #95 に未対応のスレッドが 3 件残ったまま、チェックインを使い切った。まだ待つべきか返答がほしい。"


@pytest.fixture(autouse=True)
def _own_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")


def _x(call_id: str, tool: str, args: dict[str, Any], text: str) -> list[dict[str, Any]]:
    return [tool_call(tool, call_id, args), tool_result(call_id, text)]


def _self_detail(parent: str | None = None) -> str:
    body: dict[str, Any] = {"id": "session_me", "created_at": "2026-12-06T05:40:36Z",
                            "session_context": {"sources": [{"git_repository": {"url": REPO_URL}}]}}
    if parent:
        body["parent_session_id"] = parent
    return envelope(body)


def _detail(sid: str, revision: str, tags: list[str]) -> str:
    return envelope({"id": sid, "tags": tags, "session_context": {"sources": [{"git_repository": {"url": REPO_URL, "revision": revision}}]}})


def _row(sid: str, tags: list[str]) -> dict[str, Any]:
    return {"id": sid, "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED", "tags": tags,
            "title": sid, "created_at": "2026-12-06T06:00:00Z"}


def _fixer_found() -> list[dict[str, Any]]:
    """自分（レビュー側）の親の修正側が確かめられる記録。"""
    return [START, *_x("g", "get_session", {}, _self_detail(parent="session_fix")),
            *_x("p", "get_session", {"session_id": "session_fix"}, _detail("session_fix", "main", ["issue-49"]))]


def _no_counterpart(listing: list[dict[str, Any]], details: dict[str, str]) -> list[dict[str, Any]]:
    """修正側から見て、子が無く、ページの行を詳細で確かめて決まる記録。"""
    events = [START, *_x("g", "get_session", {}, _self_detail()),
              *_x("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"has_more": False})),
              *_x("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"data": listing, "has_more": False, "last_id": "z"}))]
    for sid, revision in details.items():
        events += _x(f"d-{sid}", "get_session", {"session_id": sid}, _detail(sid, revision, ["issue-49"]))
    return [*events]


def _never_fetch(reason: str) -> Callable[[int], list[ReviewThread]]:
    """呼ばれたら失敗する取得関数。差し込み忘れで本物の GitHub に落ちず、読んではいけない場面で読んだこともテストで見える。"""
    def fetch(pr: int) -> list[ReviewThread]:
        raise AssertionError(reason)

    return fetch


def _labelled(*labels: str) -> Callable[[int], frozenset[str]]:
    return lambda pr: frozenset(labels)


def _mergeable(*states: str) -> Callable[[int], str]:
    """読むたびに次の値を返す。渡した回数より多く読んだら失敗する。"""
    remaining = list(states)

    def read(pr: int) -> str:
        assert pr == 95 and remaining, "mergeable_state を読みすぎた"
        return remaining.pop(0)

    return read


def _roundtrip(capsys: pytest.CaptureFixture[str], action: str, *extra: str,
               review_threads: Callable[[int], list[ReviewThread]] | None = None,
               labels: Callable[[int], frozenset[str]] = _labelled(),
               head: str = BRANCH,
               mergeable_state: Callable[[int], str] | None = None,
               pull: Callable[[int], PullRequest] | None = None) -> tuple[int, list[str], str]:
    """`review_threads` を渡さなければ、スレッドを読んだ時点で `StubGitHub` が失敗する（読まない前提のテスト）。
    PR の読み 1 回の値は `labels`（既定はラベル無し）・`head`・`mergeable_state`（既定は `clean`）から組み、どれかが `ValueError` を投げれば、その読みが失敗する。`pull` を渡せば、読みそのものを差し替える。"""
    state = mergeable_state or (lambda _pr: "clean")

    def composed(number: int) -> PullRequest:
        return pull_of(number, head=head, labels=labels(number), mergeable_state=state(number))

    rc = main(["roundtrip", action, "--repo", REPO, "--pr", "95", "--cursor", "start", "--now", NOW, *extra],
              github=StubGitHub(pull=pull or composed, review_threads=review_threads))
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def _do(line: str) -> tuple[str, dict[str, Any]]:
    assert line.startswith("do ")
    tool, payload = line[3:].split(" ", 1)
    return tool, json.loads(payload)


def test_the_reviewers_close_only_resets_its_checkin_without_poking_or_looking_up_the_fixer(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 3, "trig_old"), START])  # 相手を引く結果は記録に無い
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--issue", "49")
    assert rc == 0
    assert _do(out[0]) == ("delete_trigger", {"trigger_id": "trig_old"})
    assert _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 1/4" and out[2:] == ["next-checkin 2026-12-12T10:05:00Z"]


@pytest.mark.parametrize("action,role,extra", [("close", "fixer", []), ("wait", "reviewer", []), ("end", "reviewer", []),
                                               ("close", "reviewer", ["--no-poke"])])
def test_poke_is_only_for_a_close_by_the_reviewer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                  action: str, role: str, extra: list[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_a"), START])
    rc, out, err = _roundtrip(capsys, action, "--role", role, "--issue", "49", "--poke", *extra)
    assert (rc, out) == (1, []) and "--poke" in err


@pytest.mark.parametrize("label", ["needs-owner-merge", "ready-for-human"])
def test_the_reviewers_close_pokes_on_a_pr_labelled_as_waiting_for_the_owner(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], label: str) -> None:
    """このラベルがあると、修正側の `wait` は `hold` してチェックインを消している。"""
    write_transcript(tmp_path, monkeypatch, _fixer_found())
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--issue", "49", labels=_labelled(label))
    assert rc == 0
    assert [_do(line)[0] for line in out[:-1]] == ["create_trigger", "send_later"]
    assert _do(out[0])[1]["persistent_session_id"] == "session_fix"


def test_the_reviewers_close_pokes_when_the_labels_cannot_be_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _fixer_found())
    rc, out, err = _roundtrip(capsys, "close", "--role", "reviewer", "--issue", "49", labels=_unreadable)
    assert rc == 0 and _do(out[0])[0] == "create_trigger"
    assert "ラベルを読めない" in err


def test_the_reviewers_close_with_no_poke_does_not_poke_a_labelled_pr(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--issue", "49", "--no-poke", pull=_reading(None)[1])
    assert rc == 0 and [line.split(" ", 2)[:2] for line in out[:-1]] == [["do", "send_later"]]


def test_close_pokes_the_counterpart_and_always_sets_the_first_checkin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _fixer_found())
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 0
    tool, poke = _do(out[0])
    assert (tool, poke["name"], poke["persistent_session_id"], poke["run_once_at"]) == ("create_trigger", "[往復] PR #95 → 修正側", "session_fix", "2026-12-12T10:02:00Z")
    tool, checkin = _do(out[1])
    assert (tool, checkin["name"], checkin["delay_minutes"]) == ("send_later", "[往復] PR #95 チェックイン 1/4", 5)
    assert out[2:] == ["next-checkin 2026-12-12T10:05:00Z"]


@pytest.mark.parametrize("role", ["fixer", "reviewer"])
def test_close_checkin_message_tells_the_wait_command_with_my_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                   capsys: pytest.CaptureFixture[str], role: str) -> None:
    write_transcript(tmp_path, monkeypatch, _fixer_found() if role == "reviewer" else _no_counterpart([], {}))
    _, out, _ = _roundtrip(capsys, "close", "--role", role, "--issue", "49")
    assert f"`roundtrip wait --pr 95 --role {role}`" in _do(out[-2])[1]["message"]


def test_close_deletes_my_old_checkin_first_even_when_it_was_at_a_later_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                              capsys: pytest.CaptureFixture[str]) -> None:
    old = [*_sent("s1", 3, "trig_old"), *_sent("s2", 1, "trig_other", pr=9)]
    write_transcript(tmp_path, monkeypatch, [*old, *_fixer_found()])
    _, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert not any(line.startswith("call ") for line in out)  # list_triggers を頼まない（#196）
    assert _do(out[0]) == ("delete_trigger", {"trigger_id": "trig_old"})
    assert _do(out[1])[0] == "create_trigger" and _do(out[2])[1]["name"].endswith("チェックイン 1/4") and len(out) == 4


# --- 起動前のラウンドのポークを消す（#549）---

AFTER_NOW = "2026-12-12T10:01:00Z"


def _failed(call_id: str, tool: str, args: dict[str, Any]) -> list[dict[str, Any]]:
    return [tool_call(tool, call_id, args), tool_result(call_id, "failed", is_error=True)]


def _round_poke_args(run_once_at: str = AFTER_NOW, *, pr: int = 95, prompt: str = ROUND_PROMPT) -> dict[str, Any]:
    return {"name": f"[往復] PR #{pr} → 修正側", "persistent_session_id": "session_fix", "run_once_at": run_once_at,
            "initiation": "own_followup", "prompt": prompt}


def _round_poke(call_id: str, tid: str, run_once_at: str = AFTER_NOW, *, pr: int = 95, prompt: str = ROUND_PROMPT) -> list[dict[str, Any]]:
    """前の `close` / `end --merged` が張ったポーク。`run_once_at` が `NOW` より後なら起動前。"""
    return _x(call_id, "create_trigger", _round_poke_args(run_once_at, pr=pr, prompt=prompt), envelope({"trigger": {"id": tid}}))


def test_close_deletes_the_round_poke_that_has_not_fired_before_poking_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_round_poke("k1", "trig_poke1"), *_sent("s1", 1, "trig_c1"), *_fixer_found()])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 0
    assert [_do(line)[0] for line in out[:-1]] == ["delete_trigger", "delete_trigger", "create_trigger", "send_later"]
    assert [_do(line)[1]["trigger_id"] for line in out[:2]] == ["trig_c1", "trig_poke1"]


@pytest.mark.parametrize("earlier", [
    pytest.param(_round_poke("k1", "trig_x", NOW), id="起動済み"),
    pytest.param([*_round_poke("k1", "trig_x"), *_x("d1", "delete_trigger", {"trigger_id": "trig_x"}, envelope({}))], id="削除済み"),
    pytest.param(_round_poke("k1", "trig_x", prompt=MERGED_PROMPT), id="マージ通知"),
    pytest.param(_round_poke("k1", "trig_x", pr=9), id="別の PR"),
    pytest.param(_failed("k1", "create_trigger", _round_poke_args()), id="失敗した呼び出し"),
])
def test_close_leaves_pokes_that_are_not_an_unfired_round_poke_of_this_pr(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], earlier: list[dict[str, Any]]) -> None:
    write_transcript(tmp_path, monkeypatch, [*earlier, *_sent("s1", 1, "trig_c1"), *_fixer_found()])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 0
    assert [_do(line)[0] for line in out[:-1]] == ["delete_trigger", "create_trigger", "send_later"]
    assert _do(out[0])[1] == {"trigger_id": "trig_c1"}


@pytest.mark.parametrize("extra,found", [(["--no-poke"], True), ([], False)])
def test_close_that_sends_no_new_poke_keeps_the_unfired_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                            capsys: pytest.CaptureFixture[str], extra: list[str], found: bool) -> None:
    record = _fixer_found() if found else _no_counterpart([], {})
    write_transcript(tmp_path, monkeypatch, [*_round_poke("k1", "trig_poke1"), *_sent("s1", 1, "trig_c1"), *record])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49", *extra)
    assert rc == 0
    assert [line for line in out if line.startswith("do delete_trigger")] == ['do delete_trigger {"trigger_id":"trig_c1"}']


def test_close_without_a_counterpart_does_not_poke_but_still_checks_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _no_counterpart([], {}))
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert rc == 0
    assert out[0] == "none" and _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 1/4"
    assert not any(line.startswith("do create_trigger") for line in out)


def test_close_with_two_candidates_hands_off_without_poking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    listing = [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])]
    write_transcript(tmp_path, monkeypatch, _no_counterpart(listing, {"session_a": "main", "session_b": "main"}))
    rc, out, err = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert (rc, out) == (1, [])
    assert "ambiguous" in err and "session_a,session_b" in err


def test_close_without_poke_only_resets_the_ladder_to_step_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 4, "trig_old")])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--no-poke")
    assert rc == 0
    assert _do(out[0]) == ("delete_trigger", {"trigger_id": "trig_old"})
    assert _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 1/4" and out[2:] == ["next-checkin 2026-12-12T10:05:00Z"]
    assert not any("create_trigger" in line or line == "none" for line in out)


@pytest.mark.parametrize("argv", [
    pytest.param(["end", "--role", "reviewer", "--merged"], id="end-merged"),
    pytest.param(["close", "--role", "fixer"], id="close"),
])
def test_a_first_run_without_issue_or_head_is_told_to_add_the_target_not_to_hand_off(
        argv: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc = main(["roundtrip", *argv, "--repo", REPO, "--pr", "95"], github=StubGitHub())
    cap = capsys.readouterr()
    assert (rc, cap.out) == (1, "")
    assert "--head" in cap.err.splitlines()[0] and next_steps(cap.err) == [ADD_TARGET]


def test_open_threads_is_refused_for_the_reviewer_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "reviewer", "--issue", "49", "--open-threads", "2")
    assert (rc, out) == (1, []) and "--open-threads" in err and "fixer" in err


# --- wait ---

POKE_ARGS = {"name": "[往復] PR #95 → レビュー側", "persistent_session_id": "session_rev", "run_once_at": "2026-12-12T09:00:00Z",
             "initiation": "own_followup", "prompt": "p"}


def _sent(call_id: str, step: int, tid: str | None = None, pr: int = 95) -> list[dict[str, Any]]:
    """`tid` があれば結果に予約 id を持つ（実測の形）。無ければ `ok` だけ（`wait` の判定はこの id を読まない）。"""
    return _x(call_id, "send_later", {"delay_minutes": 5, "message": "m", "name": f"[往復] PR #{pr} チェックイン {step}/4"}, envelope({"trigger_id": tid}) if tid else "ok")


def _poked(call_id: str, tid: str) -> list[dict[str, Any]]:
    return _x(call_id, "create_trigger", POKE_ARGS, envelope({"trigger": {"id": tid}}))


def _trigger_state(last_run_status: str | None, ended_reason: str | None = None) -> str:
    body: dict[str, Any] = {"id": "trig_poke1", "ended_reason": ended_reason}
    if last_run_status:
        body["last_run"] = {"status": f"ROUTINE_RUN_STATUS_{last_run_status}"}  # 実測の形（#152）
    return envelope({"trigger": body})


def _waiting(step: int, state: str | None, *, pokes: int = 1) -> list[dict[str, Any]]:
    """`close` が出す順（ポーク → 1/4）、撃ち直しと次の段は `wait` が出す順（ポーク → 次の段）で組む。"""
    events = [*_poked("k1", "trig_poke1"), *_sent("s1", 1)]
    for i in range(2, pokes + 1):
        events += [*_poked(f"k{i}", f"trig_poke{i}"), *_sent(f"s{i}", min(i, step))]
    for s in range(pokes + 1, step + 1):
        events += _sent(f"s{s}", s)
    events.append(START)
    if state is not None:
        events += _x("gt", "get_trigger", {"trigger_id": f"trig_poke{pokes}"}, state.replace("trig_poke1", f"trig_poke{pokes}"))
    return events


@pytest.mark.parametrize("role", ["fixer", "reviewer"])
def test_close_without_poke_checkin_message_tells_the_wait_command_with_my_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                capsys: pytest.CaptureFixture[str], role: str) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    _, out, _ = _roundtrip(capsys, "close", "--role", role, "--no-poke")
    assert f"`roundtrip wait --pr 95 --role {role}`" in _do(out[0])[1]["message"]


@pytest.mark.parametrize("role", ["fixer", "reviewer"])
def test_wait_checkin_message_tells_the_wait_command_with_my_role(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str], role: str) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    _, out, _ = _roundtrip(capsys, "wait", "--role", role, "--issue", "49")
    assert f"`roundtrip wait --pr 95 --role {role}`" in _do(out[0])[1]["message"]


def test_wait_parses_each_record_line_a_constant_number_of_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    filler = [{"type": "user", "uuid": f"f{i}", "message": {"content": "x"}} for i in range(1000)]
    events = [*filler, *_waiting(2, _trigger_state("SUCCEEDED"))]
    write_transcript(tmp_path, monkeypatch, events)
    real_loads = json.loads
    parsed = 0

    def counting(*args: Any, **kwargs: Any) -> Any:
        nonlocal parsed
        parsed += 1
        return real_loads(*args, **kwargs)

    monkeypatch.setattr(json, "loads", counting)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out[-1].split()[0]) == (0, "next-checkin")
    assert parsed <= 2 * len(events)


def test_wait_reads_the_record_file_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(2, _trigger_state("SUCCEEDED")))
    real_read_text = Path.read_text
    reads: list[Path] = []

    def spy(self: Path, *args: Any, **kwargs: Any) -> str:
        reads.append(self)
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy)
    rc, _, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0 and [p.suffix for p in reads].count(".jsonl") == 1


def test_wait_asks_for_the_last_poke_before_deciding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, None))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out[0]) == (2, 'call get_trigger {"trigger_id":"trig_poke1"}')


def test_wait_delivered_poke_moves_to_the_next_step_of_the_ladder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0
    tool, checkin = _do(out[0])
    assert (tool, checkin["name"], checkin["delay_minutes"]) == ("send_later", "[往復] PR #95 チェックイン 2/4", 10)
    assert out[1] == "next-checkin 2026-12-12T10:10:00Z"


def test_wait_reads_a_trigger_result_that_the_record_wrote_before_its_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                           capsys: pytest.CaptureFixture[str]) -> None:
    # 再起動後の記録で、結果の行が呼び出しの行より前に並んでも、同じ `call get_trigger` を返し続けず判定する（#353 項目 2 の仮説。実物の記録では未確認）。
    events = _waiting(1, None)
    events += [tool_result("gt", _trigger_state("SUCCEEDED")), tool_call("get_trigger", "gt", {"trigger_id": "trig_poke1"})]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0
    assert _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 2/4"


def test_wait_after_step_four_gives_up_as_exhausted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_fetching([]))
    assert (rc, out) == (0, ["give-up exhausted"])


def test_wait_after_step_four_with_open_threads_asks_the_partner_instead_of_giving_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                      capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--open-threads", "2")
    assert rc == 0
    tool, ask = _do(out[0])
    assert (tool, ask["session_id"]) == ("send_message", "session_rev")
    assert _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 4/4"


def test_wait_after_asking_the_partner_with_threads_still_open_gives_up_as_unanswered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    asked = [*_x("ask", "send_message", {"session_id": "session_rev", "message": QUESTION}, "ok"), *_sent("s5", 4)]
    events = [*_waiting(4, None)[:-1], *asked, START, *_x("gt", "get_trigger", {"trigger_id": "trig_poke1"}, _trigger_state("SUCCEEDED"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--open-threads", "2")
    assert (rc, out) == (0, ["give-up unanswered"])


def _thread(*bodies: str, resolved: bool = False) -> ReviewThread:
    return ReviewThread("a.py", 3, resolved, tuple(ThreadComment(i, b) for i, b in enumerate(bodies, start=1)))


def _fetching(threads: list[ReviewThread]) -> Callable[[int], list[ReviewThread]]:
    return lambda pr: threads if pr == 95 else []


def test_wait_counts_the_open_threads_itself_including_the_reviewers_turn_and_asks_the_partner(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    threads = [_thread("[レビュー] 一", "[修正] 直した"),  # レビュー側の番（修正側が返信済み）も未対応に数える
               _thread("[レビュー] 直して"),
               _thread("[レビュー] 済", resolved=True),
               _thread(APPROVAL_REQUEST_MARK + "（オーナー宛て）")]  # 承認依頼スレッドは数えない
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_fetching(threads))
    assert rc == 0
    tool, ask = _do(out[0])
    assert (tool, ask["session_id"]) == ("send_message", "session_rev")
    assert "2 件" in ask["message"]


def test_wait_uses_the_given_open_threads_and_never_reads_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    boom = _never_fetch("--open-threads があるのに GitHub を読んだ")
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--open-threads", "0", review_threads=boom)
    assert (rc, out) == (0, ["give-up exhausted"])
    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--open-threads", "2", review_threads=boom)
    assert rc == 0 and _do(out[0])[0] == "send_message"


def test_wait_does_not_read_github_before_the_ladder_is_used_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(2, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_never_fetch("段が残っているのに GitHub を読んだ"))
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 3/4"


def test_wait_hands_off_when_the_open_threads_cannot_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    def failing(pr: int) -> list[ReviewThread]:
        raise ValueError("PR #95 のレビュースレッドを取れない")

    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=failing)
    assert (rc, out) == (1, []) and "レビュースレッドを取れない" in err


def test_wait_owner_merge_pending_deletes_my_checkin_and_holds_without_asking_for_the_poke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    events = [*_poked("k1", "trig_poke1"), *_sent("s1", 1, "trig_c1"), *_sent("s2", 2, "trig_c2"), START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--owner-merge-pending")
    assert (rc, out) == (0, ['do delete_trigger {"trigger_id":"trig_c2"}', "hold owner-merge"])


def test_wait_owner_merge_pending_says_to_delete_and_wait_for_the_merged_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                              capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_c1"), START])
    rc, _, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--owner-merge-pending")
    steps = next_steps(err)
    assert rc == 0 and len(steps) == 2 and "引数のまま" in steps[0] and "merged" in steps[1] and "チェックインを張らない" in steps[1]


def test_wait_owner_merge_pending_without_a_checkin_in_the_record_only_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                            capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--owner-merge-pending")
    assert (rc, out) == (0, ["hold owner-merge"])


@pytest.mark.parametrize("action,role,extra", [("wait", "reviewer", []), ("close", "fixer", []), ("end", "fixer", []),
                                               ("wait", "fixer", ["--open-threads", "1"])])
def test_owner_merge_pending_is_refused_outside_a_fixer_wait_without_open_threads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                 capsys: pytest.CaptureFixture[str], action: str, role: str,
                                                                                 extra: list[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_c1"), START])
    rc, out, err = _roundtrip(capsys, action, "--role", role, "--issue", "49", "--owner-merge-pending", *extra)
    assert (rc, out) == (1, []) and "--owner-merge-pending" in err


def test_an_explicit_zero_open_threads_is_accepted_wherever_it_was_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                        capsys: pytest.CaptureFixture[str]) -> None:
    # 0 は「付けていない」と同じ扱いで検査を通る（前から通っていた組み合わせを拒否しない）。
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_c1"), START])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--open-threads", "0", "--owner-merge-pending")
    assert (rc, out[-1]) == (0, "hold owner-merge")
    write_transcript(tmp_path, monkeypatch, _waiting(2, _trigger_state("SUCCEEDED")))
    rc, _, _ = _roundtrip(capsys, "wait", "--role", "reviewer", "--issue", "49", "--open-threads", "0")
    assert rc == 0
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_c1"), START])
    rc, _, _ = _roundtrip(capsys, "end", "--role", "fixer", "--issue", "49", "--open-threads", "0")
    assert rc == 0


def test_wait_holds_on_a_needs_owner_merge_pr_with_no_open_threads_without_the_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_poked("k1", "trig_poke1"), *_sent("s1", 1), *_sent("s4", 4, "trig_c4"), START])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", labels=_labelled("needs-owner-merge"),
                            review_threads=_fetching([_thread("[レビュー] 済", resolved=True), _thread(APPROVAL_REQUEST_MARK + "（オーナー宛て）")]))
    assert (rc, out) == (0, ['do delete_trigger {"trigger_id":"trig_c4"}', "hold owner-merge"])


def test_wait_holds_on_a_ready_for_human_pr_with_no_open_threads_without_saying_it_waits_for_a_merge(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_poked("k1", "trig_poke1"), *_sent("s4", 4, "trig_c4"), START])
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", labels=_labelled("ready-for-human"),
                              review_threads=_fetching([_thread("[レビュー] 済", resolved=True)]))
    assert (rc, out) == (0, ['do delete_trigger {"trigger_id":"trig_c4"}', "hold owner"])
    hold = next_steps(err)[-1]
    assert "オーナー待ち" in hold and "マージや判断" in hold and "チェックインを張らない" in hold


def test_wait_on_a_ready_for_human_pr_with_open_threads_still_asks_the_partner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                               capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", labels=_labelled("ready-for-human"),
                            review_threads=_fetching([_thread("[レビュー] 直して")]))
    assert rc == 0
    assert _do(out[0])[0] == "send_message" and _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 4/4"


def test_wait_on_a_pr_with_both_labels_does_not_say_it_waits_only_for_a_merge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_c1"), START])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49",
                            labels=_labelled("needs-owner-merge", "ready-for-human"), review_threads=_fetching([]))
    assert (rc, out[-1]) == (0, "hold owner")


def _unreadable(pr: int) -> frozenset[str]:
    raise ValueError("PR #95 のラベルを取れない")


def test_wait_keeps_climbing_the_ladder_when_the_labels_cannot_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(2, _trigger_state("SUCCEEDED")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", labels=_unreadable)
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 3/4"
    assert "PR #95 のラベルを取れない" in err


def test_wait_hands_off_instead_of_giving_up_when_the_labels_cannot_be_read_at_the_last_step(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", labels=_unreadable, review_threads=_fetching([]))
    assert (rc, out) == (1, []) and "PR #95 のラベルを取れない" in err


def test_wait_hands_off_instead_of_saying_the_partner_is_gone_when_the_labels_cannot_be_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("FAILED", "auto_disabled_session_gone")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", labels=_unreadable)
    assert (rc, out) == (1, []) and "PR #95 のラベルを取れない" in err


def test_wait_gives_up_at_once_when_the_partner_session_is_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("FAILED", "auto_disabled_session_gone")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out) == (0, ["give-up partner-gone"])


def test_wait_pokes_again_after_the_first_failed_delivery_then_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("FAILED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0
    tool, poke = _do(out[0])
    assert (tool, poke["name"], poke["persistent_session_id"], poke["run_once_at"]) == ("create_trigger", POKE_ARGS["name"], "session_rev", "2026-12-12T10:02:00Z")
    assert _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 2/4"


def test_wait_gives_up_when_the_second_poke_also_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(2, _trigger_state("FAILED"), pokes=2))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out) == (0, ["give-up delivery-failed"])


def test_wait_without_a_poke_just_advances_the_ladder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1), START])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 2/4"


@pytest.mark.parametrize("step", [1, 2, 3, 4])
def test_the_reviewers_wait_without_a_poke_record_climbs_the_ladder_without_judging_the_fixer(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], step: int) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", step), START])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "reviewer", "--issue", "49")
    assert rc == 0 and not any(line.startswith(("call ", "do create_trigger", "give-up partner-gone")) for line in out)
    if step == 4:
        assert out == ["give-up exhausted"]
    else:
        assert _do(out[0])[1]["name"] == f"[往復] PR #95 チェックイン {step + 1}/4"


def test_wait_without_any_checkin_in_the_record_hands_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out) == (1, []) and "close" in err


# --- 段を使い切ったら、打ち切る前にレビュー側の状態を見る（判断 0002 の 8、#499）---

def _reviewers(*reviewers: tuple[str, str]) -> list[dict[str, Any]]:
    """dispatch した子（レビュー側）を `counterpart` の規則で引く呼び足し一式。引数は (session id, session_status) の列。"""
    events = [*_x("g", "get_session", {}, _self_detail()),
              *_x("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT},
                  envelope({"data": [_row(sid, ["issue-49"]) for sid, _ in reviewers], "has_more": False} if reviewers else {"has_more": False})),
              *_x("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"data": [], "has_more": False, "last_id": "z"}))]
    for sid, status in reviewers:
        detail = {"id": sid, "session_status": status, "parent_session_id": "session_me", "tags": ["issue-49"],
                  "session_context": {"sources": [{"git_repository": {"url": REPO_URL, "revision": BRANCH}}]}}
        events += _x(f"d-{sid}", "get_session", {"session_id": sid}, envelope(detail))
    return events


def _used_up(status: str, *before_cursor: dict[str, Any]) -> list[dict[str, Any]]:
    """ポーク済みで 4/4 まで使い切った記録。`before_cursor` は起点より前に足す呼び出し。"""
    waiting = _waiting(4, _trigger_state("SUCCEEDED"))
    cut = waiting.index(START)
    return [*waiting[:cut], *before_cursor, *waiting[cut:], *_reviewers(("session_rev", status))]


def _exhaust(capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, list[str], str]:
    return _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", *extra, review_threads=_fetching([]))


def test_wait_gives_up_on_a_pending_reviewer_that_was_already_asked_to_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                            capsys: pytest.CaptureFixture[str]) -> None:
    asked = [*_x("ask", "send_message", {"session_id": "session_rev", "message": START_REQUEST}, "ok"), *_sent("s5", 4)]
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_PENDING", *asked))
    rc, out, _ = _exhaust(capsys)
    assert (rc, out) == (0, ["give-up exhausted"])


def test_wait_asks_a_pending_reviewer_to_start_instead_of_giving_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_PENDING"))
    rc, out, _ = _exhaust(capsys)
    assert rc == 0
    tool, ask = _do(out[0])
    assert (tool, ask) == ("send_message", {"session_id": "session_rev", "message": START_REQUEST})
    assert _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 4/4" and out[2:] == ["next-checkin 2026-12-12T10:40:00Z"]


def test_wait_rerun_after_the_checkin_failed_following_the_start_request_only_sets_the_checkin(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    asked = [*_x("ask", "send_message", {"session_id": "session_rev", "message": START_REQUEST}, "ok"), *_failed_send_later("s5", 4)]
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_PENDING", *asked))
    rc, out, _ = _exhaust(capsys)
    assert rc == 0
    assert [_do(line)[0] for line in out if line.startswith("do ")] == ["send_later"] and out[-1].startswith("next-checkin ")


def test_wait_does_not_take_the_start_request_for_the_question_about_open_threads(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    asked = [*_x("ask", "send_message", {"session_id": "session_rev", "message": START_REQUEST}, "ok"), *_sent("s5", 4)]
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE", *asked))
    rc, out, _ = _exhaust(capsys, "--open-threads", "2")
    assert rc == 0 and _do(out[0])[0] == "send_message" and "2 件" in _do(out[0])[1]["message"]


def test_wait_keeps_waiting_for_a_running_reviewer_at_the_same_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_RUNNING"))
    rc, out, _ = _exhaust(capsys)
    assert rc == 0
    assert [_do(line)[0] for line in out if line.startswith("do ")] == ["send_later"]
    assert _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 4/4" and out[1:] == ["next-checkin 2026-12-12T10:40:00Z"]


def _rechecks_until_give_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                            *before_cursor: dict[str, Any]) -> tuple[int, list[str]]:
    """`wait` が出したチェックインを、そのまま呼んだことにして記録に足し、`give-up` が出るまで呼び直す。待ち直した回数と最後の出力を返す。"""
    called = list(before_cursor)
    for count in range(10):
        write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_RUNNING", *called))
        rc, out, _ = _exhaust(capsys)
        assert rc == 0, out
        if not out[0].startswith("do "):
            return count, out
        called += _x(f"re{count}-{len(called)}", "send_later", _do(out[0])[1], "ok")
    pytest.fail("RUNNING の相手を打ち切らずに待ち続ける")


def test_wait_gives_up_on_a_reviewer_that_stays_running_past_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    assert _rechecks_until_give_up(tmp_path, monkeypatch, capsys) == (2, ["give-up exhausted"])


def test_wait_counts_the_running_rechecks_from_the_last_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_RUNNING"))
    recheck = _do(_exhaust(capsys)[1][0])[1]
    earlier_round = [*_x("o1", "send_later", recheck, "ok"), *_x("o2", "send_later", recheck, "ok"),
                     *_poked("k9", "trig_poke1"), *_sent("c1", 1), *_sent("c2", 2), *_sent("c3", 3), *_sent("c4", 4)]
    assert _rechecks_until_give_up(tmp_path, monkeypatch, capsys, *earlier_round)[0] == 2


def _never_poked(*reviewers: tuple[str, str]) -> list[dict[str, Any]]:
    """最初の `close` から一度もポークしていない 4/4。"""
    return [*_sent("s1", 1), *_sent("s2", 2), *_sent("s3", 3), *_sent("s4", 4), START, *_reviewers(*reviewers)]


def test_wait_looks_up_the_reviewer_it_has_never_poked_from_the_prs_head(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    # チェックインの文面どおり `--issue` を付けずに呼ぶ。
    write_transcript(tmp_path, monkeypatch, _never_poked(("session_rev", "SESSION_STATUS_PENDING")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", review_threads=_fetching([]), head=BRANCH)
    assert rc == 0
    assert _do(out[0]) == ("send_message", {"session_id": "session_rev", "message": START_REQUEST})


def test_wait_gives_up_when_no_reviewer_can_be_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _never_poked())
    rc, out, _ = _exhaust(capsys)
    assert (rc, out) == (0, ["give-up exhausted"])


@pytest.mark.parametrize("step", [1, 2, 3])
def test_wait_never_asks_a_pending_reviewer_to_start_before_the_ladder_is_used_up(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], step: int) -> None:
    write_transcript(tmp_path, monkeypatch, [*_waiting(step, _trigger_state("SUCCEEDED")), *_reviewers(("session_rev", "SESSION_STATUS_PENDING"))])
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0 and [_do(line)[0] for line in out if line.startswith("do ")] == ["send_later"]


@pytest.mark.parametrize("status", ["SESSION_STATUS_IDLE", "SESSION_STATUS_ARCHIVED"])
def test_wait_gives_up_on_a_reviewer_that_is_neither_pending_nor_running(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], status: str) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up(status))
    assert _exhaust(capsys)[:2] == (0, ["give-up exhausted"])


def test_the_reviewers_wait_does_not_look_at_the_fixers_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_PENDING"))
    assert _roundtrip(capsys, "wait", "--role", "reviewer", "--issue", "49")[:2] == (0, ["give-up exhausted"])


def test_wait_looks_at_the_reviewer_counterpart_finds_not_the_one_it_last_poked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # ポークした相手がアーカイブされ、代わりのレビュー側が未起動。
    waiting = _waiting(4, _trigger_state("SUCCEEDED"))
    write_transcript(tmp_path, monkeypatch, [*waiting, *_reviewers(("session_rev", "SESSION_STATUS_ARCHIVED"), ("session_new", "SESSION_STATUS_PENDING"))])
    rc, out, _ = _exhaust(capsys)
    assert rc == 0 and _do(out[0]) == ("send_message", {"session_id": "session_new", "message": START_REQUEST})


def test_wait_names_the_candidates_when_the_reviewer_is_ambiguous(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    listing = [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])]
    details = [_x(f"d-{sid}", "get_session", {"session_id": sid}, _detail(sid, BRANCH, ["issue-49"])) for sid in ("session_a", "session_b")]
    events = [*_sent("s1", 4), START, *_x("g", "get_session", {}, _self_detail()),
              *_x("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"has_more": False})),
              *_x("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"data": listing, "has_more": False, "last_id": "z"})),
              *details[0], *details[1]]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, err = _exhaust(capsys)
    assert (rc, out) == (0, ["give-up exhausted"])
    assert "ambiguous" in err and "session_a,session_b" in err


def test_wait_does_not_take_another_message_to_the_reviewer_for_the_question_about_open_threads(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # 二次レート制限の知らせも、修正側が相手へ送る `send_message`。
    notice = [*_x("n", "send_message", {"session_id": "session_rev", "message": "PR #95: GitHub の二次レート制限で投稿が止まっている。"}, "ok"), *_sent("s5", 4)]
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE", *notice))
    rc, out, _ = _exhaust(capsys, "--open-threads", "2")
    assert rc == 0 and _do(out[0])[0] == "send_message"


# --- end ---

def test_end_with_nothing_to_delete_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].split()[0] == "nothing"


def test_wait_ignores_the_poke_of_an_earlier_round_when_this_round_had_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                            capsys: pytest.CaptureFixture[str]) -> None:
    events = [*_poked("k1", "trig_old"), *_sent("s1", 1), *_sent("s2", 2), *_sent("s3", 1), START]  # 2 回目の close は none（ポークなし）
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 2/4"


def test_head_overrides_the_issue_branch_while_the_issue_tag_still_finds_the_partner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    events = [START, *_x("g", "get_session", {}, _self_detail(parent="session_fix")),
              *_x("p", "get_session", {"session_id": "session_fix"}, _detail("session_fix", "main", ["issue-49"]))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49", "--head", "feature/owner-branch")
    assert rc == 0 and _do(out[0])[1]["persistent_session_id"] == "session_fix"


def test_missing_session_env_is_reported_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out) == (1, []) and "CLAUDE_CODE_SESSION_ID" in err and "未設定" in err


def test_close_asks_for_my_session_and_the_children_in_one_output_for_a_fixer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """修正側が最初に頼むのは、自分の `get_session` と dispatch した子の一覧。互いに独立なので 1 回の出力にまとめる（#204）。"""
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_old"), START])  # 前のラウンドがある
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert rc == 2
    assert out == ["call get_session {}", f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor start"]


def test_the_fixers_first_close_on_a_pr_does_not_poke_a_reviewer_that_has_only_just_started(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """記録にこの PR の段 1 の send_later が無い修正側の `close` は、相手を探さずポークを張らない（#352）。チェックインだけ張る。"""
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert rc == 0
    assert out[0] == "none" and _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 1/4"
    assert not any(line.startswith(("call ", "do create_trigger")) for line in out)


def test_the_fixers_first_close_says_why_nobody_is_poked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """最初の `close` の `none` は仕様。相手を引けなかった `none` と読み分けられる `次:` 行を出す（#399）。"""
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert (rc, out[0]) == (0, "none")
    step = next_steps(err)[0]
    assert "最初の `close`" in step and "相手を探さず" in step and "PR の購読で起きる" in step and "相手はいない" not in step
    assert "ポークする" not in step  # レビュー側は R1 の投稿後もポークしない


def test_a_first_close_on_another_pr_does_not_count_as_this_prs_earlier_round(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_other", pr=9), START])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert (rc, out[0]) == (0, "none")


def test_close_asks_for_the_parent_as_soon_as_my_own_session_is_known(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_x("g", "get_session", {}, _self_detail(parent="session_fix"))])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert (rc, out) == (2, ['call get_session {"session_id":"session_fix"}', "rerun --cursor start"])


# --- 自分のチェックインの id は記録の send_later の結果から引く（#196）---

def test_end_deletes_the_checkin_found_in_the_record_without_listing_triggers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 2, "trig_a"), *_sent("s2", 1, "trig_other", pr=9)])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert (rc, out) == (0, ['do delete_trigger {"trigger_id":"trig_a"}'])


def test_end_deletes_only_the_last_checkin_when_earlier_steps_have_already_fired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_1"), *_sent("s2", 2, "trig_2"), *_sent("s3", 3, "trig_3")])
    assert _roundtrip(capsys, "end", "--role", "fixer")[:2] == (0, ['do delete_trigger {"trigger_id":"trig_3"}'])


def test_end_does_not_delete_a_checkin_the_record_already_deleted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    events = [START, *_sent("s1", 1, "trig_a"), *_x("d1", "delete_trigger", {"trigger_id": "trig_a"}, envelope({}))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].split()[0] == "nothing"


def test_end_hands_off_when_the_last_checkin_result_has_no_trigger_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1)])
    rc, out, err = _roundtrip(capsys, "end", "--role", "fixer")
    assert (rc, out) == (1, []) and "予約の id を読めない" in err


# --- 往復用でない同じセッションの予約は消す対象に出さない（#224）---

def _other_send_later(call_id: str, tid: str, name: str | None) -> list[dict[str, Any]]:
    args: dict[str, Any] = {"delay_minutes": 30, "message": "長い学習の完了を確かめる"}
    if name is not None:
        args["name"] = name
    return _x(call_id, "send_later", args, envelope({"trigger_id": tid}))


@pytest.mark.parametrize("name", [None, "学習の完了待ち", POKE_ARGS["name"]])
def test_end_ignores_a_later_send_later_that_is_not_my_checkin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str], name: str | None) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_a"), *_other_send_later("o1", "trig_wait", name)])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0] == 'do delete_trigger {"trigger_id":"trig_a"}' and all(line.startswith("warn trig_wait ") for line in out[1:])


def test_end_says_nothing_when_the_only_send_later_is_not_a_checkin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_other_send_later("o1", "trig_wait", "学習の完了待ち")])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0].split()[0] == "nothing" and all(line.startswith("warn trig_wait ") for line in out[1:])


def test_close_says_to_call_the_do_lines_in_order_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _fixer_found())
    rc, _, err = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 0
    steps = next_steps(err)
    assert len(steps) == 2 and "引数のまま" in steps[0] and "run_once_at" in steps[0] and "next-checkin" in steps[1] and "要約" in steps[1]


def test_the_reviewers_close_without_poke_says_the_fixer_is_woken_by_its_subscription(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    _, out, err = _roundtrip(capsys, "close", "--role", "reviewer", "--issue", "49")
    waiting = [step for step in next_steps(err) if "next-checkin" in step]
    assert out[-1].startswith("next-checkin ") and len(waiting) == 1
    assert "ポークしていない" in waiting[0] and "PR の購読" in waiting[0] and "ポーク済み" not in waiting[0]


def test_close_without_a_partner_says_the_poke_is_skipped_and_the_do_lines_are_called(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_old"), *_no_counterpart([], {})])  # 前のラウンドがあるので相手を引く
    rc, out, err = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert rc == 0 and out[1] == "none"
    steps = next_steps(err)
    assert len(steps) == 3 and "ポークは飛ばす" in steps[0] and "引数のまま" in steps[1] and "next-checkin" in steps[2]


def test_close_asks_say_to_call_and_rerun(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_old"), START])
    rc, out, err = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49")
    assert rc == 2 and out[-1].startswith("rerun --cursor")
    assert len(next_steps(err)) == 1 and "rerun" in next_steps(err)[0]


def test_ambiguous_handoff_ends_with_the_hand_off_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    listing = [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])]
    write_transcript(tmp_path, monkeypatch, _no_counterpart(listing, {"session_a": "main", "session_b": "main"}))
    rc, _, err = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 1
    assert len(next_steps(err)) == 1 and "人へ渡す" in err.splitlines()[-1]


def test_wait_give_up_says_to_hand_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_fetching([]))
    assert (rc, out) == (0, ["give-up exhausted"])
    assert len(next_steps(err)) == 1 and "人へ渡す" in next_steps(err)[0]


def test_wait_advancing_says_to_call_the_do_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0 and out[0].startswith("do send_later")
    steps = next_steps(err)
    assert len(steps) == 2 and "引数のまま" in steps[0] and "next-checkin" in steps[1]


def test_end_with_nothing_says_there_is_nothing_to_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].split()[0] == "nothing"
    assert len(next_steps(err)) == 1 and "消すもの" in next_steps(err)[0]


def test_wait_without_a_checkin_says_to_start_from_close_not_to_hand_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out) == (1, [])
    steps = next_steps(err)
    assert len(steps) == 1 and "close" in steps[0] and "人へ渡す" not in steps[0]


    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0].split()[0] == "nothing" and all(line.startswith("warn trig_wait ") for line in out[1:])


# --- send_later の結果は、他の予約を `other_reminders` に先に並べ、自分の id を末尾の `trigger_id` に置く（#214）---

def _sent_among_others(call_id: str, step: int, own: str, *others: str) -> list[dict[str, Any]]:
    """実測の形: 他の予約が `other_reminders` に並び、自分の id は末尾の `trigger_id`。"""
    result = {"fire_at": "2026-12-19T08:04:00Z", "now": "2026-12-19T07:58:09Z",
              "other_reminders": [{"trigger_id": t, "fire_at": "2026-12-19T08:02:00Z", "message": "m"} for t in others],
              "other_reminders_note": "cancel it with delete_trigger.", "trigger_id": own}
    return _x(call_id, "send_later", {"delay_minutes": 5, "message": "m", "name": f"[往復] PR #95 チェックイン {step}/4"}, json.dumps(result))


def test_end_deletes_my_checkin_not_the_other_reminder_listed_before_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    events = [START, *_sent("s1", 1, "trig_old"), *_sent_among_others("s2", 1, "trig_mine", "trig_old"),
              *_x("d1", "delete_trigger", {"trigger_id": "trig_old"}, envelope({}))]
    write_transcript(tmp_path, monkeypatch, events)
    assert _roundtrip(capsys, "end", "--role", "fixer")[:2] == (0, ['do delete_trigger {"trigger_id":"trig_mine"}'])


def test_close_deletes_my_previous_checkin_when_its_result_listed_another_reminder_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    events = [*_sent_among_others("s1", 1, "trig_prev", "trig_safety"), *_x("d1", "delete_trigger", {"trigger_id": "trig_safety"}, envelope({})),
              START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--no-poke")
    assert (rc, _do(out[0])) == (0, ("delete_trigger", {"trigger_id": "trig_prev"}))


# --- `nothing` のときは、拾えない理由を出力に含める（#214）---

def test_end_nothing_says_the_record_has_no_checkin_of_this_pr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_other", pr=9)])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].startswith("nothing ") and "PR #95 のチェックイン（send_later）が無い" in out[0]


def test_end_nothing_names_the_checkin_the_record_already_deleted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    events = [START, *_sent("s1", 1, "trig_a"), *_x("d1", "delete_trigger", {"trigger_id": "trig_a"}, envelope({}))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].startswith("nothing ") and "trig_a" in out[0] and "delete_trigger 済み" in out[0]


# --- 規則の外の名前の予約は拾えないので、出力で警告する（#214）---
# 警告するのは、記録の中で消されていない、名前が規則の外の `send_later` のうち、まだ起動していないもの（アーカイブ後に届くのは起動前の予約だけ）。

def _manual_checkin(call_id: str, tid: str, name: str | None, fire_at: str | None = None) -> list[dict[str, Any]]:
    args: dict[str, Any] = {"delay_minutes": 20, "message": "CI を見る"}
    if name is not None:
        args["name"] = name
    result: dict[str, Any] = {"trigger_id": tid}
    if fire_at:
        result["fire_at"] = fire_at
    return _x(call_id, "send_later", args, envelope(result))


@pytest.mark.parametrize("name", ["チェックイン（CI 待ちの保険）", None])
@pytest.mark.parametrize("fire_at", [None, "2026-12-12T10:20:00Z"])
def test_end_warns_about_a_pending_reminder_whose_name_is_outside_the_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                           capsys: pytest.CaptureFixture[str], name: str | None, fire_at: str | None) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_a"), *_manual_checkin("m1", "trig_manual", name, fire_at)])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0] == 'do delete_trigger {"trigger_id":"trig_a"}'
    assert len(out) == 2 and out[1].startswith("warn trig_manual ") and "delete_trigger" in out[1]


def test_end_does_not_warn_about_an_outside_reminder_that_has_already_fired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                            capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_manual_checkin("m1", "trig_manual", "保険", "2026-12-12T09:59:00Z")])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].startswith("nothing ")


def test_end_warns_even_when_it_has_no_checkin_of_its_own_to_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_manual_checkin("m1", "trig_manual", "保険")])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 2 and out[0].startswith("nothing ") and out[1].startswith("warn trig_manual ")


def test_end_does_not_warn_about_an_outside_reminder_the_record_already_deleted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                capsys: pytest.CaptureFixture[str]) -> None:
    events = [START, *_manual_checkin("m1", "trig_manual", "保険"), *_x("d1", "delete_trigger", {"trigger_id": "trig_manual"}, envelope({}))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and len(out) == 1 and out[0].startswith("nothing ")


def test_end_warns_without_failing_when_an_outside_reminders_saved_result_was_truncated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    truncated = _x("m1", "send_later", {"delay_minutes": 20, "message": "m", "name": "保険"}, "persist limit; only the first 100 bytes are shown")
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_a"), *truncated])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0] == 'do delete_trigger {"trigger_id":"trig_a"}' and len(out) == 2 and out[1].startswith("warn (id を読めない) ")


def test_end_warns_without_failing_when_an_outside_reminders_saved_result_is_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    gone = _x("m1", "send_later", {"delay_minutes": 20, "message": "m", "name": "保険"}, f"Full output saved to: {tmp_path / 'gone.txt'}")
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_a"), *gone])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0] == 'do delete_trigger {"trigger_id":"trig_a"}' and len(out) == 2 and out[1].startswith("warn (id を読めない) ")


def test_end_warn_says_to_delete_a_roundtrip_reminder_by_hand_or_ignore_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                          capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_other_send_later("o1", "trig_wait", "学習の完了待ち")])
    rc, out, err = _roundtrip(capsys, "end", "--role", "fixer")
    assert rc == 0 and out[0].split()[0] == "nothing" and out[1].startswith("warn trig_wait ")
    steps = next_steps(err)
    assert len(steps) == 2 and "拾えない" in steps[0] and "消すものは無い" in steps[1]


# --- 失敗した呼び出しは、今ラウンドの事実に数えない ---

def _failed_send_later(call_id: str, step: int) -> list[dict[str, Any]]:
    return _failed(call_id, "send_later", {"delay_minutes": 5, "message": "m", "name": f"[往復] PR #95 チェックイン {step}/4"})


def test_wait_does_not_count_a_failed_checkin_as_the_last_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    events = [*_waiting(2, None)[:-1], *_failed_send_later("s3", 3), START,
              *_x("gt", "get_trigger", {"trigger_id": "trig_poke1"}, _trigger_state("SUCCEEDED"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 3/4"


def test_wait_does_not_count_a_failed_poke_as_the_last_poke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    events = [*_poked("k1", "trig_poke1"), *_sent("s1", 1), *_failed("k2", "create_trigger", POKE_ARGS), START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out[0]) == (2, 'call get_trigger {"trigger_id":"trig_poke1"}')


def test_wait_finds_the_poke_when_a_failed_first_checkin_comes_right_before_the_retried_one(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    events = [*_poked("k1", "trig_poke1"), *_failed_send_later("s0", 1), *_sent("s1", 1), START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert (rc, out[0]) == (2, 'call get_trigger {"trigger_id":"trig_poke1"}')


def test_wait_asks_the_partner_again_when_the_earlier_confirmation_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                           capsys: pytest.CaptureFixture[str]) -> None:
    failed_ask = _failed("ask", "send_message", {"session_id": "session_rev", "message": "m"})
    events = [*_waiting(4, None)[:-1], *failed_ask, START,
              *_x("gt", "get_trigger", {"trigger_id": "trig_poke1"}, _trigger_state("SUCCEEDED"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", "--open-threads", "2")
    assert rc == 0 and _do(out[0])[0] == "send_message" and _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 4/4"


def test_close_rerun_does_not_poke_again_when_the_poke_succeeded_but_the_checkin_failed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    first_run = [*_sent("s0", 3, "trig_old"), *_x("del", "delete_trigger", {"trigger_id": "trig_old"}, "ok"),
                 *_x("k1", "create_trigger", {**POKE_ARGS, "name": "[往復] PR #95 → 修正側", "persistent_session_id": "session_fix"}, envelope({"trigger": {"id": "trig_poke1"}})),
                 *_failed_send_later("s1", 1)]
    write_transcript(tmp_path, monkeypatch, [*first_run, *_fixer_found()])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 0
    assert [_do(line)[0] for line in out if line.startswith("do ")] == ["send_later"]
    assert out[-1] == "next-checkin 2026-12-12T10:05:00Z"


def test_wait_rerun_after_a_failed_retry_poke_fires_the_retry_and_the_next_step_again(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # 撃ち直しの `create_trigger` が失敗して止まった記録（次の段の `send_later` は呼んでいない）。
    events = [*_waiting(1, None)[:-1], *_failed("k2", "create_trigger", POKE_ARGS), START,
              *_x("gt", "get_trigger", {"trigger_id": "trig_poke1"}, _trigger_state("FAILED"))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49")
    assert rc == 0
    assert [_do(line)[0] for line in out if line.startswith("do ")] == ["create_trigger", "send_later"]
    assert _do(out[1])[1]["name"] == "[往復] PR #95 チェックイン 2/4"


def test_close_rerun_after_a_failed_delete_deletes_the_same_checkin_and_pokes_once(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # 1 回目の `close` は最初の `delete_trigger` が失敗して止まった記録（ポークと 1/4 は呼んでいない）。
    first_run = [*_sent("s0", 3, "trig_old"), *_failed("del", "delete_trigger", {"trigger_id": "trig_old"})]
    write_transcript(tmp_path, monkeypatch, [*first_run, *_fixer_found()])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert rc == 0
    assert _do(out[0]) == ("delete_trigger", {"trigger_id": "trig_old"})
    assert [_do(line)[0] for line in out if line.startswith("do ")] == ["delete_trigger", "create_trigger", "send_later"]


def test_the_do_lines_next_step_says_to_stop_at_the_first_failed_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _fixer_found())
    _, _, err = _roundtrip(capsys, "close", "--role", "reviewer", "--poke", "--issue", "49")
    assert "最初に失敗した" in next_steps(err)[0]


# --- マージ後の閉じ方: `end --merged` は修正側を retro-closeout でポークし、自分のチェックインを消す ---

def test_end_merged_pokes_the_fixer_for_retro_closeout_then_deletes_my_checkin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                               capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 2, "trig_a"), *_fixer_found()])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "reviewer", "--issue", "49", "--merged")
    assert rc == 0 and len(out) == 2
    assert _do(out[0]) == ("create_trigger", {"name": "[往復] PR #95 → 修正側", "persistent_session_id": "session_fix",
                                              "run_once_at": "2026-12-12T10:02:00Z", "initiation": "own_followup", "prompt": MERGED_PROMPT})
    assert _do(out[1]) == ("delete_trigger", {"trigger_id": "trig_a"})


@pytest.mark.parametrize("action,extra,prompt", [("end", ["--merged"], MERGED_PROMPT), ("close", ["--poke"], ROUND_PROMPT)])
def test_the_poke_goes_to_the_tagged_fixer_not_to_the_parent_without_any_tag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str],
                                                                             action: str, extra: list[str], prompt: str) -> None:
    # 親はレビューを dispatch しただけで、修正側は別にいる（#571）。
    events = [START, *_x("g", "get_session", {}, _self_detail(parent="session_parent")),
              *_x("p", "get_session", {"session_id": "session_parent"}, _detail("session_parent", "main", [])),
              *_x("l", "list_sessions", {"mine": True, "limit": LIST_SESSIONS_LIMIT},
                  envelope({"data": [_row("session_fix", ["issue-49"])], "has_more": False, "last_id": "z"})),
              *_x("d", "get_session", {"session_id": "session_fix"}, _detail("session_fix", "main", ["issue-49"]))]
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_a"), *events])
    rc, out, _ = _roundtrip(capsys, action, "--role", "reviewer", "--issue", "49", *extra)
    assert rc == 0
    pokes = [args for tool, args in (_do(line) for line in out if line.startswith("do ")) if tool == "create_trigger"]
    assert [(p["persistent_session_id"], p["prompt"]) for p in pokes] == [("session_fix", prompt)]


def test_end_merged_without_a_fixer_skips_the_poke_but_still_deletes_my_checkin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                                capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_a"), *_no_counterpart([], {})])
    rc, out, _ = _roundtrip(capsys, "end", "--role", "reviewer", "--issue", "49", "--merged")
    assert (rc, out) == (0, ["none", 'do delete_trigger {"trigger_id":"trig_a"}'])


def test_end_merged_with_two_candidates_hands_off_without_poking_or_deleting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str]) -> None:
    listing = [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])]
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_a"), *_no_counterpart(listing, {"session_a": "main", "session_b": "main"})])
    rc, out, err = _roundtrip(capsys, "end", "--role", "reviewer", "--issue", "49", "--merged")
    assert (rc, out) == (1, [])
    assert "ambiguous" in err and "session_a,session_b" in err


def test_end_merged_rerun_after_the_poke_succeeded_does_not_poke_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    merged_poke = {**POKE_ARGS, "name": "[往復] PR #95 → 修正側", "persistent_session_id": "session_fix", "prompt": MERGED_PROMPT}
    events = [*_sent("s1", 1, "trig_a"), *_fixer_found(), *_x("m1", "create_trigger", merged_poke, envelope({"trigger": {"id": "trig_m"}}))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "end", "--role", "reviewer", "--issue", "49", "--merged")
    assert (rc, out) == (0, ['do delete_trigger {"trigger_id":"trig_a"}'])


def test_end_merged_notifies_the_merge_even_when_only_the_rounds_poke_is_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str]) -> None:
    # `close` はポークまで成功してチェックインに失敗し、再実行せずに `end --merged` へ進んだ記録。
    round_poke = {**POKE_ARGS, "name": "[往復] PR #95 → 修正側", "persistent_session_id": "session_fix",
                  "prompt": ROUND_PROMPT}
    events = [*_sent("s0", 3, "trig_old"), *_x("del", "delete_trigger", {"trigger_id": "trig_old"}, "ok"),
              *_x("k1", "create_trigger", round_poke, envelope({"trigger": {"id": "trig_poke1"}})), *_failed_send_later("s1", 1), *_fixer_found()]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, "end", "--role", "reviewer", "--issue", "49", "--merged")
    assert rc == 0 and _do(out[0])[0] == "create_trigger" and _do(out[0])[1]["prompt"] == MERGED_PROMPT
    assert len(out) == 2 and out[1].startswith("nothing ")


@pytest.mark.parametrize("action,role", [("wait", "reviewer"), ("close", "reviewer"), ("end", "fixer")])
def test_merged_is_only_for_end_by_the_reviewer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                action: str, role: str) -> None:
    write_transcript(tmp_path, monkeypatch, [*_sent("s1", 1, "trig_a"), *_fixer_found()])
    rc, out, err = _roundtrip(capsys, action, "--role", role, "--issue", "49", "--merged")
    assert (rc, out) == (1, []) and "--merged" in err


# --- 再実行で初回の引数を落とす ---

@pytest.mark.parametrize(("action", "given", "dropped", "before", "answers", "poke"), [
    pytest.param("close", ["--role", "fixer", "--issue", "49", "--head", "feature/widgets"], ["--role", "fixer", "--issue", "49"],
                 _sent("s1", 1, "trig_a"), _no_counterpart([_row("session_rev", ["issue-49"])], {"session_rev": "feature/widgets"})[1:],
                 ("session_rev", ROUND_PROMPT), id="close-without-head"),
    pytest.param("end", ["--role", "reviewer", "--issue", "49", "--merged"], ["--role", "reviewer", "--issue", "49"],
                 _sent("s1", 1, "trig_a"), _fixer_found()[1:], ("session_fix", MERGED_PROMPT), id="end-without-merged"),
])
def test_a_rerun_without_a_first_argument_is_told_to_give_it_again_instead_of_skipping_the_poke(
    action: str, given: list[str], dropped: list[str], before: list[dict[str, Any]], answers: list[dict[str, Any]], poke: tuple[str, str],
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def run(*argv: str) -> tuple[int, list[str], str]:
        rc = main(["roundtrip", action, "--repo", REPO, "--pr", "95", "--now", NOW, *argv], github=StubGitHub())
        cap = capsys.readouterr()
        return rc, cap.out.splitlines(), cap.err

    events = [*before, START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = run(*given)
    assert rc == 2
    cursor = out[-1].split()[1:]
    write_transcript(tmp_path, monkeypatch, [*events, *answers])
    rc, out, err = run(*dropped, *cursor)
    assert (rc, out, next_steps(err)) == (1, [], [REDO])
    rc, out, _ = run(*given, *cursor)
    assert rc == 0
    tool, args = _do(next(line for line in out if line.startswith("do create_trigger ")))
    assert (args["persistent_session_id"], args["prompt"]) == poke


# --- --child（dispatch したレビュー側の id）---


def _own_reviewer() -> str:
    """自分（`session_me`）が dispatch したレビュー側の `get_session` の結果。"""
    return envelope({"id": "session_rev", "tags": ["issue-49"], "parent_session_id": "session_me",
                     "session_context": {"sources": [{"git_repository": {"url": REPO_URL, "revision": BRANCH}}]}})


def test_close_with_child_asks_only_for_the_child_and_finishes_on_the_next_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                               capsys: pytest.CaptureFixture[str]) -> None:
    before = [*_sent("s1", 1, "trig_c1"), START]
    write_transcript(tmp_path, monkeypatch, before)
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49", "--child", "session_rev")
    assert (rc, out) == (2, ['call get_session {"session_id":"session_rev"}', "rerun --cursor start"])
    write_transcript(tmp_path, monkeypatch, [*before, *_x("d", "get_session", {"session_id": "session_rev"}, _own_reviewer())])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49", "--child", "session_rev")
    assert rc == 0
    assert [_do(line)[0] for line in out[:-1]] == ["delete_trigger", "create_trigger", "send_later"]
    assert _do(out[1])[1]["persistent_session_id"] == "session_rev"


@pytest.mark.parametrize("action,extra,events", [
    pytest.param("close", [], [START, *_x("d", "get_session", {"session_id": "session_rev"}, _own_reviewer())], id="最初の close"),
    pytest.param("close", ["--no-poke"], [START], id="close --no-poke"),
    pytest.param("wait", [], _waiting(1, _trigger_state("SUCCEEDED")), id="wait"),
])
def test_checkin_message_passes_the_child_on_to_wait(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                     action: str, extra: list[str], events: list[dict[str, Any]]) -> None:
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _roundtrip(capsys, action, "--role", "fixer", "--issue", "49", "--child", "session_rev", *extra)
    assert rc == 0
    assert "`roundtrip wait --pr 95 --role fixer --child session_rev`" in _do(out[-2])[1]["message"]


def test_wait_counts_the_running_rechecks_whether_or_not_they_named_the_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                              capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_RUNNING"))
    recheck = _do(_exhaust(capsys)[1][0])[1]  # --child なしで出た待ち直し
    called = [*_x("o1", "send_later", recheck, "ok"), *_x("o2", "send_later", recheck, "ok")]
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_RUNNING", *called))
    rc, out, _ = _exhaust(capsys, "--child", "session_rev")
    assert (rc, out) == (0, ["give-up exhausted"])


def test_close_with_a_child_that_is_not_confirmed_finds_the_reviewer_from_the_listing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    other = _x("d", "get_session", {"session_id": "session_gone"}, _detail("session_gone", "main", ["issue-49"]))
    before = [*_sent("s1", 1, "trig_c1"), START, *other]
    write_transcript(tmp_path, monkeypatch, before)
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49", "--child", "session_gone")
    assert (rc, out) == (2, ["call get_session {}", f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor start"])
    listed = [*_x("g", "get_session", {}, _self_detail()),
              *_x("c", "list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}, envelope({"data": [_row("session_rev", ["issue-49"])]})),
              *_x("r", "get_session", {"session_id": "session_rev"}, _own_reviewer())]
    write_transcript(tmp_path, monkeypatch, [*before, *listed])
    rc, out, _ = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49", "--child", "session_gone")
    assert rc == 0
    assert _do(out[1])[1]["persistent_session_id"] == "session_rev"


@pytest.mark.parametrize("action,role", [("close", "reviewer"), ("wait", "reviewer"), ("end", "fixer")])
def test_child_is_refused_outside_close_and_wait_of_the_fixer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str], action: str, role: str) -> None:
    write_transcript(tmp_path, monkeypatch, [START])
    rc, out, err = _roundtrip(capsys, action, "--role", role, "--issue", "49", "--child", "session_rev")
    assert (rc, out) == (1, []) and "--child" in err and "fixer" in err


def test_close_whose_child_lookup_failed_hands_off_and_says_to_drop_the_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                            capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, [START, *_sent("s1", 1, "trig_c1"), *_failed("d", "get_session", {"session_id": "session_gone"})])
    rc, out, err = _roundtrip(capsys, "close", "--role", "fixer", "--issue", "49", "--child", "session_gone")
    assert (rc, out) == (1, [])
    assert next_steps(err) == ["次: `--child` と `--cursor` を外して同じコマンドを再実行する（人へは渡さない）"]


def test_wait_with_child_asks_only_for_the_child_when_the_ladder_is_used_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                           capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(4, _trigger_state("SUCCEEDED")))
    rc, out, _ = _exhaust(capsys, "--child", "session_rev")
    assert (rc, out) == (2, ['call get_session {"session_id":"session_rev"}', "rerun --cursor start"])


# --- コンフリクト（#501）---


def test_wait_on_a_dirty_pr_says_there_is_a_conflict_and_still_checks_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", mergeable_state=_mergeable("dirty"))
    assert rc == 0
    assert _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 2/4"
    assert out[1].startswith("conflict ") and "dirty" in out[1] and out[2] == "next-checkin 2026-12-12T10:10:00Z"
    assert any("4. CI 赤・マージコンフリクトを自分で直す" in step for step in next_steps(err))


def test_wait_does_not_give_up_on_a_dirty_pr_without_telling_the_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_fetching([]),
                              mergeable_state=_mergeable("dirty"))
    assert rc == 0
    assert out[0].startswith("conflict ") and out[1:] == ["give-up exhausted"]
    conflict_step, give_up_step = next_steps(err)
    assert "give-up も出ていれば" in conflict_step and "ラウンドは閉じず" in conflict_step and "打ち切り" in give_up_step


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """取り直しの前の待ちを、実際には待たずに記録する。"""
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    return waits


@pytest.mark.parametrize("second,head", [("dirty", "conflict "), ("clean", None)])
def test_wait_reads_an_unknown_mergeable_state_again_after_a_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                   capsys: pytest.CaptureFixture[str], slept: list[float],
                                                                   second: str, head: str | None) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", mergeable_state=_mergeable("unknown", second))
    assert rc == 0 and len(slept) == 1 and slept[0] > 0
    notes = [line for line in out if not line.startswith(("do ", "next-checkin "))]
    assert len(notes) == (1 if head else 0) and all(line.startswith(head or "") for line in notes)


def test_wait_says_it_could_not_check_when_the_mergeable_state_stays_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str], slept: list[float]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_fetching([]),
                              mergeable_state=_mergeable("unknown", "unknown"))
    assert rc == 0
    assert out[0].startswith("unchecked ") and "unknown" in out[0] and "確かめられなかった" in out[0] and out[1:] == ["give-up exhausted"]
    assert "確かめられなかった" in next_steps(err)[0]


def test_wait_keeps_deciding_when_the_mergeable_state_cannot_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    def failing(pr: int) -> str:
        raise ValueError("PR #95 の mergeable_state を取れない")

    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", mergeable_state=failing)
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 2/4"
    assert out[1].startswith("unchecked ") and "確かめられなかった" in out[1]
    assert "mergeable_state を取れない" in err


@pytest.mark.parametrize("role,labels,states", [("reviewer", (), ()), ("fixer", ("needs-owner-merge",), ("dirty",))],
                         ids=["レビュー側", "オーナー待ち"])
def test_wait_says_nothing_about_conflicts_outside_a_fixer_waiting_for_the_reviewer(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], role: str, labels: tuple[str, ...],
        states: tuple[str, ...]) -> None:
    record = [*_sent("s1", 1, "trig_c1"), START] if labels else _waiting(1, _trigger_state("SUCCEEDED"))
    write_transcript(tmp_path, monkeypatch, record)
    rc, out, _ = _roundtrip(capsys, "wait", "--role", role, "--issue", "49", labels=_labelled(*labels),
                            review_threads=_fetching([]), mergeable_state=_mergeable(*states))  # レビュー側は 1 回でも読めば失敗する
    assert rc == 0 and not any(line.startswith(("conflict ", "unchecked ")) for line in out)


def _failing_threads(pr: int) -> list[ReviewThread]:
    raise ValueError("PR #95 のレビュースレッドを取れない")


def test_wait_that_hands_off_still_tells_the_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _used_up("SESSION_STATUS_IDLE"))
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", review_threads=_failing_threads,
                              mergeable_state=_mergeable("dirty"))
    assert (rc, out) == (1, []) and "レビュースレッドを取れない" in err
    assert any(line.startswith("conflict ") and "dirty" in line for line in err.splitlines())
    conflict_step, hand_off_step = next_steps(err)
    assert "4. CI 赤・マージコンフリクトを自分で直す" in conflict_step and "人へ渡す" in hand_off_step


def _reading(*results: PullRequest | None) -> tuple[list[int], Callable[[int], PullRequest]]:
    """読むたびに次の値を返す PR の読み（None は読み取りの失敗）と、読んだ番号の記録。渡した回数より多く読んだら失敗する。"""
    seen: list[int] = []

    def read(number: int) -> PullRequest:
        assert len(seen) < len(results), "PR を読みすぎた"
        result = results[len(seen)]
        seen.append(number)
        if result is None:
            raise ValueError("PR #95 を取れない")
        return result

    return seen, read


@pytest.mark.parametrize("states", [("clean",), ("unknown", "clean")], ids=["1 回", "unknown は取り直して 2 回"])
def test_wait_decides_the_owner_wait_the_conflict_and_the_head_from_one_read_of_the_pr(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], slept: list[float],
        states: tuple[str, ...]) -> None:
    # `--issue` を付けずに段を使い切ったので、ラベル・head・mergeable_state の 3 つとも要る。
    write_transcript(tmp_path, monkeypatch, _never_poked(("session_rev", "SESSION_STATUS_PENDING")))
    seen, pull = _reading(*(pull_of(95, head=BRANCH, mergeable_state=state) for state in states))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", review_threads=_fetching([]), pull=pull)
    assert rc == 0 and _do(out[0])[0] == "send_message"
    assert len(seen) == len(states)


def test_wait_with_an_unreadable_pr_says_unchecked_while_steps_remain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                      capsys: pytest.CaptureFixture[str]) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(2, _trigger_state("SUCCEEDED")))
    seen, pull = _reading(None)  # 同じ判定の中で読み直さない
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", pull=pull)
    assert rc == 0 and _do(out[0])[1]["name"] == "[往復] PR #95 チェックイン 3/4"
    assert out[1].startswith("unchecked ") and len(seen) == 1


@pytest.mark.parametrize("record,target", [
    pytest.param(_used_up("SESSION_STATUS_IDLE"), ("--issue", "49"), id="相手は issue から引ける"),
    pytest.param(_never_poked(("session_rev", "SESSION_STATUS_IDLE")), (), id="相手を引くのにも PR の head が要る"),
])
def test_wait_with_an_unreadable_pr_hands_off_instead_of_giving_up_and_says_unchecked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
        record: list[dict[str, Any]], target: tuple[str, ...]) -> None:
    write_transcript(tmp_path, monkeypatch, record)
    seen, pull = _reading(None)
    rc, out, err = _roundtrip(capsys, "wait", "--role", "fixer", *target, review_threads=_fetching([]), pull=pull)
    assert (rc, out) == (1, []) and "PR #95 を取れない" in err and len(seen) == 1
    assert any(line.startswith("unchecked ") for line in err.splitlines())
    assert "人へ渡す" in next_steps(err)[-1]


@pytest.mark.parametrize("state", ["clean", "blocked", "draft", "behind", "unstable"])
def test_wait_adds_no_line_for_a_mergeable_state_other_than_dirty_or_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str], state: str) -> None:
    write_transcript(tmp_path, monkeypatch, _waiting(1, _trigger_state("SUCCEEDED")))
    rc, out, _ = _roundtrip(capsys, "wait", "--role", "fixer", "--issue", "49", mergeable_state=_mergeable(state))
    assert rc == 0 and [line.split(" ", 1)[0] for line in out] == ["do", "next-checkin"]
