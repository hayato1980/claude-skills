"""`session_closeout gate`: dispatch する前の門。止まる条件と通る条件を、実行して出力・終了コードで固定する。

GitHub の取得だけ偽物を注入する。フロー語の SKILL.md はファイルシステム上に実物を置いて探させる。
"""

from __future__ import annotations

from transcript_fixture import envelope, tool_call, tool_result, write_transcript

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from session_closeout.__main__ import main
from session_closeout.bundles import LIST_SESSIONS_LIMIT
from session_closeout.judge import IssueState, PullRequest
from stub_github import gate_github

START = {"type": "user", "uuid": "start", "message": {"content": "begin"}}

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


def _page(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    p = tmp_path / "page.json"
    p.write_text(json.dumps({"ccr": {"data": rows, "has_more": False, "last_id": "x"}}), encoding="utf-8")
    return p


def _row(sid: str, tags: list[str], *, archived: bool = False) -> dict[str, Any]:
    return {"id": sid, "session_status": "SESSION_STATUS_ARCHIVED" if archived else "SESSION_STATUS_IDLE",
            "status_bucket": "SESSION_STATUS_BUCKET_WORKING", "tags": tags, "title": sid}


def _detail(sid: str, revision: str | None = None) -> dict[str, Any]:
    repo: dict[str, Any] = {"url": REPO_URL}
    if revision is not None:
        repo["revision"] = revision
    return {"id": sid, "session_context": {"sources": [{"git_repository": repo}]}}


def _detail_args(tmp_path: Path, rows: list[dict[str, Any]], revisions: dict[str, str]) -> list[str]:
    """行ごとの get_session の結果ファイルを作り、`--session` の引数にする。"""
    args: list[str] = []
    for row in rows:
        p = tmp_path / f"detail_{row['id']}.json"
        p.write_text(json.dumps({"ccr": _detail(row["id"], revisions.get(row["id"]))}), encoding="utf-8")
        args += ["--session", str(p)]
    return args


def _open_issue(issue: int) -> IssueState:
    return IssueState(state="open", prs=[])


def _gate(tmp_path: Path, capsys: pytest.CaptureFixture[str], flow: str, rows: list[dict[str, Any]] | None = None,
          *extra: str, issue: Callable[[int], IssueState] = _open_issue, revisions: dict[str, str] | None = None) -> tuple[int, str, str]:
    page = _page(tmp_path, rows or [])
    details = _detail_args(tmp_path, rows or [], revisions or {})
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", flow, *extra, str(page), *details], github=gate_github(issue))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_existing_flow_with_nothing_running_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    rc, out, _ = _gate(tmp_path, capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


def test_unknown_flow_stops_and_does_not_guess_a_near_word(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "review-dialogue")
    rc, out, _ = _gate(tmp_path, capsys, "review-dialoge")
    assert rc == EXIT_STOP
    assert out.strip().startswith("stop flow-not-found ")


def test_flow_installed_as_a_plugin_is_found_under_any_version_and_category(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _skill(tmp_path / "config", "plugins/cache/vendor/plug/1.2.3/skills/engineering/tdd")
    rc, out, _ = _gate(tmp_path, capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


def test_flow_that_cannot_be_called_from_the_skill_tool_stops(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "grill-with-docs", "name: g\ndescription: y\ndisable-model-invocation: true")
    rc, out, _ = _gate(tmp_path, capsys, "grill-with-docs")
    assert rc == EXIT_STOP
    assert out.strip().startswith("stop flow-not-invocable ")


def test_disable_model_invocation_false_still_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd", "name: t\ndisable-model-invocation: false")
    rc, out, _ = _gate(tmp_path, capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


def test_the_words_in_the_body_do_not_count_as_the_setting(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "repo" / ".claude" / "skills" / "tdd" / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: t\n---\n\ndisable-model-invocation: true の語は dispatch しない\n", encoding="utf-8")
    rc, out, _ = _gate(tmp_path, capsys, "tdd")
    assert (rc, out.strip()) == (0, "pass")


class TestDuplicateSession:
    @pytest.fixture(autouse=True)
    def _flow(self, tmp_path: Path) -> None:
        _repo_skill(tmp_path, "tdd")
        _repo_skill(tmp_path, "review-dialogue")

    def test_same_issue_and_same_flow_still_running_stops_and_names_it(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_A", ["tdd", "issue-72", "decisions"])])
        assert rc == EXIT_STOP
        assert out.strip().startswith("stop duplicate-session ")
        assert "session_A" in out

    def test_reviewer_on_the_same_issue_does_not_block_an_implementation_flow(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rows = [_row("session_R", ["review-dialogue", "issue-72"])]
        rc, out, _ = _gate(tmp_path, capsys, "tdd", rows, revisions={"session_R": "claude/issue-72"})
        assert (rc, out.strip()) == (0, "pass")

    def test_pushing_session_with_another_flow_on_the_same_issue_stops(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        _repo_skill(tmp_path, "writing-for-agents")
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_W", ["writing-for-agents", "issue-72"])])
        assert rc == EXIT_STOP
        assert out.strip().startswith("stop duplicate-session ")
        assert "session_W" in out

    def test_review_dialogue_is_not_stopped_by_an_implementation_session(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "review-dialogue", [_row("session_T", ["tdd", "issue-72"])])
        assert (rc, out.strip()) == (0, "pass")

    def test_review_dialogue_is_stopped_by_a_running_reviewer(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rows = [_row("session_R", ["review-dialogue", "issue-72"])]
        rc, out, _ = _gate(tmp_path, capsys, "review-dialogue", rows, revisions={"session_R": "claude/issue-72"})
        assert rc == EXIT_STOP
        assert out.strip().startswith("stop duplicate-session ")

    def test_same_flow_still_stops_even_when_its_revision_is_the_issue_branch(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rows = [_row("session_T", ["tdd", "issue-72"])]
        rc, out, _ = _gate(tmp_path, capsys, "tdd", rows, revisions={"session_T": "claude/issue-72"})
        assert rc == EXIT_STOP
        assert "session_T" in out

    def test_archived_pushing_session_with_another_flow_passes(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rows = [_row("session_W", ["writing-for-agents", "issue-72"], archived=True)]
        rc, out, _ = _gate(tmp_path, capsys, "tdd", rows)
        assert (rc, out.strip()) == (0, "pass")

    def test_archived_session_passes(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_A", ["tdd", "issue-72"], archived=True)])
        assert (rc, out.strip()) == (0, "pass")

    def test_same_flow_on_another_issue_passes(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_A", ["tdd", "issue-73"])])
        assert (rc, out.strip()) == (0, "pass")

    def test_unknown_status_bucket_is_an_input_failure_not_a_pass(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        row = {**_row("session_A", ["tdd", "issue-72"]), "status_bucket": "SESSION_STATUS_BUCKET_SOMETHING_NEW"}
        rc, out, err = _gate(tmp_path, capsys, "tdd", [row])
        assert (rc, out) == (1, "")
        assert "SOMETHING_NEW" in err

    def test_the_calling_session_itself_is_not_a_duplicate(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_me", ["tdd", "issue-72"])])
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
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", issue=self._merged_but_open)
        assert rc == EXIT_STOP
        assert out.strip().startswith("stop spec-issue ")
        assert "/to-tickets" in out

    def test_owner_saying_go_ahead_lets_it_through(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", None, "--allow-spec", issue=self._merged_but_open)
        assert (rc, out.strip()) == (0, "pass")

    def test_open_issue_whose_pr_is_not_merged_passes(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        def draft_only(issue: int) -> IssueState:
            return IssueState(state="open", prs=[PullRequest(number=90, state="open", merged=False, draft=True)])

        rc, out, _ = _gate(tmp_path, capsys, "tdd", issue=draft_only)
        assert (rc, out.strip()) == (0, "pass")

    def test_closed_issue_with_a_merged_pr_passes(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        def done(issue: int) -> IssueState:
            return IssueState(state="closed", prs=[PullRequest(number=90, state="closed", merged=True, draft=False)])

        rc, out, _ = _gate(tmp_path, capsys, "tdd", issue=done)
        assert (rc, out.strip()) == (0, "pass")

    def test_review_of_a_follow_up_pr_is_not_blocked_by_an_earlier_merged_pr(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "review-dialogue", issue=self._merged_but_open)
        assert (rc, out.strip()) == (0, "pass")

    def test_every_reason_is_reported_when_several_stop_it(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_A", ["tdd", "issue-72"])], issue=self._merged_but_open)
        assert rc == EXIT_STOP
        assert [line.split()[1] for line in out.strip().splitlines()] == ["duplicate-session", "spec-issue"]

    def test_github_failure_is_an_input_failure_not_a_pass(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        def broken(issue: int) -> IssueState:
            raise ValueError("boom")

        rc, out, err = _gate(tmp_path, capsys, "tdd", issue=broken)
        assert (rc, out) == (1, "")
        assert "boom" in err


# 結果ファイルを渡す予備の入口の確認（`append-file` で終わる）。記録 fixture の側は「記録モード」の節の
# test_record_mode_asks_for_get_session_of_a_candidate_row_and_then_passes が受け持つ。
def test_candidate_row_asks_for_get_session(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    page = _page(tmp_path, [_row("session_A", ["tdd", "issue-72"])])
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", str(page)], github=gate_github(_open_issue))
    assert rc == 2
    assert capsys.readouterr().out.splitlines() == ['call get_session {"session_id":"session_A"}', "append-file"]


class TestAllowDuplicate:
    @pytest.fixture(autouse=True)
    def _flow(self, tmp_path: Path) -> None:
        _repo_skill(tmp_path, "tdd")

    def test_owner_choosing_to_go_ahead_lets_a_duplicate_through(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "tdd", [_row("session_A", ["tdd", "issue-72"])], "--allow-duplicate")
        assert (rc, out.strip()) == (0, "pass")

    def test_it_does_not_lift_the_other_stops(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc, out, _ = _gate(tmp_path, capsys, "no-such-flow", [_row("session_A", ["no-such-flow", "issue-72"])], "--allow-duplicate")
        assert rc == EXIT_STOP
        assert [line.split()[1] for line in out.strip().splitlines()] == ["flow-not-found"]


def _page_more(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    p = tmp_path / "page_more.json"
    p.write_text(json.dumps({"ccr": {"data": rows, "has_more": True, "last_id": "s_last"}}), encoding="utf-8")
    return p


def test_pages_given_in_reverse_order_stop_instead_of_passing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """続きの無いページを先に読むと、残りの重複セッションを捨てて `pass` になる。"""
    _repo_skill(tmp_path, "tdd")
    first = _page_more(tmp_path, [_row("s_dup", ["tdd", "issue-72"])])
    last = _page(tmp_path, [])
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", str(last), str(first)], github=gate_github(_open_issue))
    cap = capsys.readouterr()
    assert (rc, cap.out) == (1, "")
    assert f"{last}: " in cap.err and "取得順に渡す" in cap.err


def _gate_since(tmp_path: Path, capsys: pytest.CaptureFixture[str], created_ats: list[str]) -> tuple[int, str, str]:
    rows = [{**_row(f"s{i}", ["issue-7"]), "created_at": at} for i, at in enumerate(created_ats)]
    page = _page_more(tmp_path, rows)
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", "--since", "2026-12-04T09:00:00Z", str(page)],
              github=gate_github(_open_issue))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_since_judges_without_more_pages_once_the_page_reaches_back_before_the_issue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    rc, out, _ = _gate_since(tmp_path, capsys, ["2026-12-04T10:00:00Z", "2026-12-03T10:00:00Z"])
    assert (rc, out.strip()) == (0, "pass")


def test_files_left_unread_after_since_cuts_off_the_listing_do_not_stop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    rows = [{**_row("s0", ["issue-7"]), "created_at": "2026-12-03T10:00:00Z"}]
    more, final = _page_more(tmp_path, rows), _page(tmp_path, [])
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", "--since", "2026-12-04T09:00:00Z", str(more), str(final)],
              github=gate_github(_open_issue))
    assert (rc, capsys.readouterr().out.strip()) == (0, "pass")


def test_since_still_asks_for_pages_while_every_row_is_newer_than_the_issue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    rc, out, _ = _gate_since(tmp_path, capsys, ["2026-12-04T10:00:00Z"])
    assert rc == 2
    assert out.splitlines() == ['call list_sessions {"mine":true,"limit":%d,"after_id":"s_last"}' % LIST_SESSIONS_LIMIT, "append-file"]


# --- 記録モード: 結果ファイルを渡さないと、記録から読み、足りなければ `call` 行で呼び足しを頼む ---


def _record_gate(capsys: pytest.CaptureFixture[str], *extra: str, issue: Callable[[int], IssueState] = _open_issue) -> tuple[int, list[str], str]:
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", *extra], github=gate_github(issue))
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def _listing(rows: list[dict[str, Any]], *, has_more: bool = False) -> str:
    return envelope({"data": rows, "has_more": has_more, "last_id": rows[-1]["id"] if rows else None})


def _exchange(call_id: str, tool: str, args: dict[str, Any], text: str) -> list[dict[str, Any]]:
    return [tool_call(tool, call_id, args), tool_result(call_id, text)]


FIRST_PAGE = {"mine": True, "limit": LIST_SESSIONS_LIMIT}


def test_record_mode_asks_for_the_first_page_and_names_the_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    rc, out, _ = _record_gate(capsys)
    assert rc == 2
    assert out == ['call list_sessions {"mine":true,"limit":%d}' % LIST_SESSIONS_LIMIT, "rerun --cursor r-t0"]


def _next_steps(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("次:")]


def test_a_call_asked_in_record_mode_says_to_call_the_lines_and_rerun_with_the_rerun_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    write_transcript(tmp_path, monkeypatch, [START, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    rc, _, err = _record_gate(capsys)
    steps = _next_steps(err)
    assert rc == 2 and len(steps) == 1 and "引数のまま" in steps[0] and "rerun 行" in steps[0]


def test_a_call_asked_from_files_says_to_add_the_saved_file_to_the_arguments(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    rc, out, err = _gate_since(tmp_path, capsys, ["2026-12-04T10:00:00Z"])
    steps = _next_steps(err)
    assert rc == 2 and out.splitlines()[-1] == "append-file"
    assert len(steps) == 1 and "引数のまま" in steps[0] and "ファイル" in steps[0] and "rerun" not in steps[0]


def test_a_verdict_adds_no_next_step_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    assert _next_steps(_gate(tmp_path, capsys, "tdd")[2]) == []
    rc, _, err = _gate(tmp_path, capsys, "tdd", [_row("session_A", ["tdd", "issue-72"])])
    assert rc == EXIT_STOP and _next_steps(err) == []


def test_record_mode_asks_for_get_session_of_a_candidate_row_and_then_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    row = _row("session_A", ["review-dialogue", "issue-72"])
    events = [START, *_exchange("p", "list_sessions", FIRST_PAGE, _listing([row]))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _record_gate(capsys, "--cursor", "start")
    assert (rc, out) == (2, ['call get_session {"session_id":"session_A"}', "rerun --cursor start"])

    detail = envelope(_detail("session_A", "claude/issue-72"))
    write_transcript(tmp_path, monkeypatch, [*events, *_exchange("d", "get_session", {"session_id": "session_A"}, detail)])
    rc, out, _ = _record_gate(capsys, "--cursor", "start")
    assert (rc, out) == (0, ["pass"])


def test_record_mode_stops_on_a_duplicate_found_in_the_recorded_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo_skill(tmp_path, "tdd")
    events = [START, *_exchange("p", "list_sessions", FIRST_PAGE, _listing([_row("session_A", ["tdd", "issue-72"])])),
              *_exchange("d", "get_session", {"session_id": "session_A"}, envelope(_detail("session_A")))]
    write_transcript(tmp_path, monkeypatch, events)
    rc, out, _ = _record_gate(capsys, "--cursor", "start")
    assert rc == EXIT_STOP
    assert out[0].startswith("stop duplicate-session ") and "session_A" in out[0]


# --- --since: 無ければ issue（PR なら PR）の created_at を GitHub から取る ---


def _issue_created_at(created_at: str) -> Any:
    def issue_state(issue: int) -> IssueState:
        return IssueState(state="open", prs=[], created_at=created_at)

    return issue_state


def _gate_since_auto(tmp_path: Path, capsys: pytest.CaptureFixture[str], created_ats: list[str], *extra: str,
                     issue_created_at: str = "2026-12-04T09:00:00Z") -> tuple[int, str, str]:
    rows = [{**_row(f"s{i}", ["issue-7"]), "created_at": at} for i, at in enumerate(created_ats)]
    page = _page_more(tmp_path, rows)
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", *extra, str(page)], github=gate_github(_issue_created_at(issue_created_at)))
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_without_since_the_issue_created_at_from_github_ends_the_reading(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    rc, out, _ = _gate_since_auto(tmp_path, capsys, ["2026-12-04T10:00:00Z", "2026-12-03T10:00:00Z"])
    assert (rc, out.strip()) == (0, "pass")


def test_an_explicit_since_overrides_the_one_fromgate_github(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    # GitHub の created_at ならここで読み終わるが、--since がもっと古いので、続きのページを頼む。
    rc, out, _ = _gate_since_auto(tmp_path, capsys, ["2026-12-04T10:00:00Z", "2026-12-03T10:00:00Z"],
                                  "--since", "2026-12-01T00:00:00Z")
    assert rc == 2
    assert out.splitlines()[0].startswith("call list_sessions ")


def test_without_since_and_without_a_created_at_every_page_is_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_skill(tmp_path, "tdd")
    rows = [{**_row("s0", ["issue-7"]), "created_at": "2026-12-03T10:00:00Z"}]
    rc = main(["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd", str(_page_more(tmp_path, rows))], github=gate_github(_open_issue))
    assert rc == 2 and "after_id" in capsys.readouterr().out
