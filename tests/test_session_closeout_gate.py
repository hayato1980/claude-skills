"""`session_closeout gate`: dispatch する前の門。止まる条件と通る条件を、実行して出力・終了コードで固定する。

GitHub の取得だけ偽物を注入する。フロー語の SKILL.md はファイルシステム上に実物を置いて探させる。
"""

from __future__ import annotations

from call_answerer import Detail, answer_calls
from transcript_fixture import envelope, tool_call, tool_result, write_transcript

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import next_steps

from session_closeout.__main__ import main
from session_closeout.dispatch_record import DispatchRecord
from session_closeout.judge import IssueState, PullRequest
from stub_github import gate_github

START = {"type": "user", "uuid": "start", "message": {"content": "begin"}}

pytestmark = pytest.mark.usefixtures("record")

REPO = "acme/widgets"
REPO_URL = "https://github.com/acme/widgets"
EXIT_STOP = 4


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 自分の session id・対象リポの根・プラグインのキャッシュの場所を、テストごとに隔離する。
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(tmp_path / "repo"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))


def _skill(root: Path, relative: str, frontmatter: str = "name: x\ndescription: y") -> None:
    path = root / relative / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter}\n---\n\n本文\n", encoding="utf-8")


def _repo_skill(tmp_path: Path, flow: str, frontmatter: str = "name: x\ndescription: y") -> None:
    _skill(tmp_path / "repo", f".claude/skills/{flow}", frontmatter)


def _detail(sid: str, revision: str | None = None) -> dict[str, Any]:
    repo: dict[str, Any] = {"url": REPO_URL}
    if revision is not None:
        repo["revision"] = revision
    return {"id": sid, "session_status": "SESSION_STATUS_IDLE", "session_context": {"sources": [{"git_repository": repo}]}}


def _open_issue(issue: int) -> IssueState:
    return IssueState(state="open", prs=[])


def _gate(capsys: pytest.CaptureFixture[str], flow: str, records: tuple[DispatchRecord, ...] = (),
          *extra: str, issue: Callable[[int], IssueState] = _open_issue) -> tuple[int, str, str]:
    details = [Detail(_detail(r.session_id)) for r in records]
    rc = answer_calls(capsys, ["gate", "--repo", REPO, "--issue", "72", "--flow", flow, *extra], details, github=gate_github(issue, records))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def _running(flow: str) -> tuple[DispatchRecord, ...]:
    """`flow` で dispatch した、動いている session_A の記録。"""
    return (DispatchRecord("session_A", flow, "2026-12-14T00:00:00Z"),)


def test_existing_flow_with_nothing_running_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    rc, out, _ = _gate(capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


def test_unknown_flow_stops_and_does_not_guess_a_near_word(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "review-dialogue")
    rc, out, _ = _gate(capsys, "review-dialoge")
    assert rc == EXIT_STOP
    assert out.strip().startswith("stop flow-not-found ")


def test_flow_installed_as_a_plugin_is_found_under_any_version_and_category(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _skill(tmp_path / "config", "plugins/cache/vendor/plug/1.2.3/skills/engineering/tdd")
    rc, out, _ = _gate(capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


def test_flow_that_cannot_be_called_from_the_skill_tool_stops(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "grill-with-docs", "name: g\ndescription: y\ndisable-model-invocation: true")
    rc, out, _ = _gate(capsys, "grill-with-docs")
    assert rc == EXIT_STOP
    assert out.strip().startswith("stop flow-not-invocable ")


def test_disable_model_invocation_false_still_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd", "name: t\ndisable-model-invocation: false")
    rc, out, _ = _gate(capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


def test_the_words_in_the_body_do_not_count_as_the_setting(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "repo" / ".claude" / "skills" / "tdd" / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: t\n---\n\ndisable-model-invocation: true の語は dispatch しない\n", encoding="utf-8")
    rc, out, _ = _gate(capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


class TestSpecIssue:
    @pytest.fixture(autouse=True)
    def _flow(self, tmp_path: Path) -> None:
        _repo_skill(tmp_path, "tdd")
        _repo_skill(tmp_path, "review-dialogue")

    @staticmethod
    def _merged_but_open(issue: int) -> IssueState:
        return IssueState(state="open", prs=[PullRequest(number=90, state="closed", merged=True, draft=False)])

    def test_open_issue_with_a_merged_pr_is_a_spec_and_stops_with_the_to_tickets_hint(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc, out, _ = _gate(capsys, "tdd", issue=self._merged_but_open)
        assert rc == EXIT_STOP
        assert out.strip().startswith("stop spec-issue ")
        assert "/to-tickets" in out

    def test_owner_saying_go_ahead_lets_it_through(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(capsys, "tdd", (), "--allow-spec", issue=self._merged_but_open)
        assert (rc, out.strip()) == (0, "pass")

    def test_open_issue_whose_pr_is_not_merged_passes(self, capsys: pytest.CaptureFixture[str]) -> None:
        def draft_only(issue: int) -> IssueState:
            return IssueState(state="open", prs=[PullRequest(number=90, state="open", merged=False, draft=True)])

        rc, out, _ = _gate(capsys, "tdd", issue=draft_only)
        assert (rc, out.strip()) == (0, "pass")

    def test_closed_issue_with_a_merged_pr_passes(self, capsys: pytest.CaptureFixture[str]) -> None:
        def done(issue: int) -> IssueState:
            return IssueState(state="closed", prs=[PullRequest(number=90, state="closed", merged=True, draft=False)])

        rc, out, _ = _gate(capsys, "tdd", issue=done)
        assert (rc, out.strip()) == (0, "pass")

    def test_review_of_a_follow_up_pr_is_not_blocked_by_an_earlier_merged_pr(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc, out, _ = _gate(capsys, "review-dialogue", issue=self._merged_but_open)
        assert (rc, out.strip()) == (0, "pass")

    def test_every_reason_is_reported_when_several_stop_it(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(capsys, "tdd", _running("tdd"), issue=self._merged_but_open)
        assert rc == EXIT_STOP
        assert [line.split()[1] for line in out.strip().splitlines()] == ["duplicate-session", "spec-issue"]

    def test_github_failure_is_an_input_failure_not_a_pass(self, capsys: pytest.CaptureFixture[str]) -> None:
        def broken(issue: int) -> IssueState:
            raise ValueError("boom")

        rc, out, err = _gate(capsys, "tdd", issue=broken)
        assert (rc, out) == (1, "")
        assert "boom" in err


class TestAllowDuplicate:
    @pytest.fixture(autouse=True)
    def _flow(self, tmp_path: Path) -> None:
        _repo_skill(tmp_path, "tdd")

    def test_owner_choosing_to_go_ahead_lets_a_duplicate_through(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(capsys, "tdd", _running("tdd"), "--allow-duplicate")
        assert (rc, out.strip()) == (0, "pass")

    def test_it_does_not_lift_the_other_stops(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(capsys, "no-such-flow", _running("no-such-flow"), "--allow-duplicate")
        assert rc == EXIT_STOP
        assert [line.split()[1] for line in out.strip().splitlines()] == ["flow-not-found"]


# --- 呼び足し: 記録から読み、足りなければ `call` 行で頼む ---


def _record_gate(capsys: pytest.CaptureFixture[str], *extra: str, flow: str = "tdd") -> tuple[int, list[str], str]:
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", *extra], github=gate_github(records=_running(flow)))
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def _exchange(call_id: str, tool: str, args: dict[str, Any], text: str) -> list[dict[str, Any]]:
    return [tool_call(tool, call_id, args), tool_result(call_id, text)]


ASK_RECORDED = 'call get_session {"session_id":"session_A"}'


def test_first_run_asks_for_the_recorded_session_and_names_the_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    rc, out, _ = _record_gate(capsys)
    assert (rc, out) == (2, [ASK_RECORDED, "rerun --cursor r-t0"])


def test_a_call_says_to_call_the_lines_and_rerun_with_the_rerun_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    rc, _, err = _record_gate(capsys)
    steps = next_steps(err)
    assert rc == 2 and len(steps) == 1 and "引数のまま" in steps[0] and "rerun 行" in steps[0]


def test_a_verdict_adds_no_next_step_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    assert next_steps(_gate(capsys, "tdd")[2]) == []
    rc, _, err = _gate(capsys, "tdd", _running("tdd"))
    assert rc == EXIT_STOP and next_steps(err) == []


@pytest.mark.parametrize(("flow", "revision", "verdict", "code"), [
    ("review-dialogue", "claude/issue-72", "pass", 0),
    ("tdd", None, "stop duplicate-session ", EXIT_STOP),
])
def test_judges_from_the_get_session_result_found_in_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    flow: str, revision: str | None, verdict: str, code: int,
) -> None:
    _repo_skill(tmp_path, "tdd")
    events = [START]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _record_gate(capsys, "--cursor", "start", flow=flow)
    assert (rc, out) == (2, [ASK_RECORDED, "rerun --cursor start"])

    detail = envelope(_detail("session_A", revision))
    write_transcript(tmp_path, monkeypatch, [*events, *_exchange("d", "get_session", {"session_id": "session_A"}, detail)])
    rc, out, _ = _record_gate(capsys, "--cursor", "start", flow=flow)
    assert rc == code and out[0].startswith(verdict)
