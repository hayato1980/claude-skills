"""CLI: ページの扱い・失敗時メッセージ・出力（取得関数は偽物を注入し、ネットワークには触らない）。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from call_answerer import Answer, Detail, Page, answer_calls
from conftest import SCRIPTS, unmarked
from stub_github import StubGitHub, pull_of

from session_closeout.__main__ import main
from session_closeout.bundles import CLOSEOUT_LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS
from session_closeout.judge import IssueState, PullSummary


pytestmark = pytest.mark.usefixtures("record")

REPO = "acme/widgets"


def _row(sid: str, tags: list[str]) -> dict[str, Any]:
    return {"id": sid, "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED",
            "tags": tags, "title": sid}


def _detail(sid: str, revision: str | None) -> Detail:
    """get_session の結果。"""
    repo: dict[str, Any] = {"url": "https://github.com/acme/widgets"}
    if revision:
        repo["revision"] = revision
    return Detail({"id": sid, "session_context": {"sources": [{"git_repository": repo}]}})


def _details(revisions: dict[str, str | None]) -> list[Detail]:
    """id ごとの get_session の結果。"""
    return [_detail(sid, revision) for sid, revision in revisions.items()]


def _page(rows: list[dict[str, Any]], *, has_more: bool, last_id: str) -> Page:
    """list_sessions の 1 ページ。"""
    return Page({"data": rows, "has_more": has_more, "last_id": last_id})


def _merged(issue: int) -> IssueState:
    return IssueState(state="closed", prs=[PullSummary(number=issue + 100, state="closed", merged=True, draft=False)])


def test_missing_pages_returns_incomplete_with_after_id(capsys: pytest.CaptureFixture[str]) -> None:
    rc = answer_calls(capsys, ["--repo", REPO], [_page([], has_more=True, last_id="session_X")], github=StubGitHub(issue=_merged))
    assert rc == 2
    assert unmarked(capsys.readouterr().out.splitlines()) == [f'call list_sessions {{"mine":true,"limit":{CLOSEOUT_LIST_SESSIONS_LIMIT},"after_id":"session_X"}}', "rerun --cursor start"]


def test_after_id_follows_the_last_page_given(capsys: pytest.CaptureFixture[str]) -> None:
    p1 = _page([], has_more=True, last_id="a")
    p2 = _page([], has_more=True, last_id="b")
    assert answer_calls(capsys, ["--repo", REPO], [p1, p2], github=StubGitHub(issue=_merged)) == 2
    assert 'after_id":"b"' in capsys.readouterr().out


def test_an_unreadable_session_list_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    assert answer_calls(capsys, ["--repo", REPO], [Page("garbage")], github=StubGitHub(issue=_merged)) == 1
    assert "list_sessions の結果として読めない" in capsys.readouterr().err


def test_an_unreadable_session_detail_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    page = _page([_row("s1", ["issue-5"])], has_more=False, last_id="s1")
    detail = Detail("garbage", session_id="s1")
    assert answer_calls(capsys, ["--repo", REPO], [page, detail], github=StubGitHub(issue=_merged)) == 1
    assert "get_session の結果として読めない" in capsys.readouterr().err


def test_a_row_without_id_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    first = _page([], has_more=True, last_id="a")
    bare = {k: v for k, v in _row("s1", ["issue-5"]).items() if k != "id"}
    second = _page([bare], has_more=False, last_id="b")
    assert answer_calls(capsys, ["--repo", REPO], [first, second], github=StubGitHub(issue=_merged)) == 1
    assert "list_sessions の行に id が無い" in capsys.readouterr().err


def test_a_github_read_that_raises_value_error_is_an_input_failure_with_its_message_on_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    def broken(issue: int) -> IssueState:
        raise ValueError("boom")

    page = _page([_row("s1", ["issue-5"])], has_more=False, last_id="s1")
    assert answer_calls(capsys, ["--repo", REPO], [page, *_details({"s1": None})], github=StubGitHub(issue=broken)) == 1
    assert "boom" in capsys.readouterr().err


class TestOutput:
    def _args(self) -> list[Answer]:
        rows = [_row("impl", ["tdd", "issue-7"]), _row("rev", ["review-dialogue", "issue-7"]), _row("me", ["issue-7"]), _row("hand", [])]
        page = _page(rows, has_more=False, last_id="hand")
        return [page, *_details({"impl": None, "rev": "claude/issue-7"})]

    def test_table(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert answer_calls(capsys, ["--repo", REPO, "--self-id", "me"], self._args(), github=StubGitHub(issue=_merged)) == 0
        lines = capsys.readouterr().out.splitlines()
        assert lines[2] == ("| #7 | 終了 | PR #107 merged | closed | #107(merged) | "
                            "impl（修正側 / completed）<br>rev（レビュー側 / completed） |")
        assert "対象外: me — 自分自身" in lines
        assert "対象外: hand — issue-<番号> / pr-<番号> タグが無い（手で開いたセッション）" in lines

    def test_json(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert answer_calls(capsys, ["--repo", REPO, "--self-id", "me", "--format", "json"], self._args(), github=StubGitHub(issue=_merged)) == 0
        out = json.loads(capsys.readouterr().out)
        bundle = out["bundles"][0]
        assert (bundle["issue"], bundle["verdict"]["kind"]) == (7, "終了")
        assert [(s["id"], s["role"]) for s in bundle["sessions"]] == [("impl", "修正側"), ("rev", "レビュー側")]
        assert out["excluded"][0] == {"id": "me", "reason": "自分自身"}


def test_unknown_status_bucket_is_an_input_failure(capsys: pytest.CaptureFixture[str]) -> None:
    row = {**_row("s1", ["issue-5"]), "status_bucket": "SESSION_STATUS_BUCKET_SOMETHING_NEW"}
    page = _page([row], has_more=False, last_id="s1")
    assert answer_calls(capsys, ["--repo", REPO], [page, *_details({"s1": None})], github=StubGitHub(issue=_merged)) == 1
    assert "SOMETHING_NEW" in capsys.readouterr().err


def test_repo_defaults_to_git_remote_origin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    subprocess.run(["git", "-C", str(tmp_path / "r"), "remote", "add", "origin", "git@github.com:acme/widgets.git"], check=True)
    monkeypatch.chdir(tmp_path / "r")
    page = _page([_row("impl", ["issue-7"])], has_more=False, last_id="impl")
    assert answer_calls(capsys, [], [page, *_details({"impl": None})], github=StubGitHub(issue=_merged)) == 0
    assert "| #7 |" in capsys.readouterr().out


def test_repo_unreadable_without_remote_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    monkeypatch.chdir(tmp_path / "r")
    page = _page([_row("impl", ["issue-7"])], has_more=False, last_id="impl")
    assert answer_calls(capsys, [], [page], github=StubGitHub(issue=_merged)) == 1
    assert "--repo owner/repo" in capsys.readouterr().err


def test_repo_root_env_selects_the_repo_regardless_of_cwd(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    subprocess.run(["git", "-C", str(tmp_path / "r"), "remote", "add", "origin", "git@github.com:acme/widgets.git"], check=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(tmp_path / "r"))
    page = _page([_row("impl", ["issue-7"])], has_more=False, last_id="impl")
    assert answer_calls(capsys, [], [page, *_details({"impl": None})], github=StubGitHub(issue=_merged)) == 0
    assert "| #7 |" in capsys.readouterr().out


class TestCompletionFromGetSession:
    """list_sessions の行は session_context を持たないので、get_session の結果で補う（#31）。"""

    def _rows(self) -> list[dict[str, Any]]:
        # issue #31 に書かれた、list_sessions の行の実測のキー集合（session_context 無し）。
        return [
            {"created_at": "2026-11-20T00:00:00Z", "environment_kind": "anthropic_cloud", "id": sid,
             "origin": "claude_code_mcp_seed", "parent_session_id": "session_parent",
             "post_turn_summary": {"recent_action": "x", "needs_action": False},
             "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED",
             "tags": tags, "task_summary": "x", "title": sid, "unread": False, "updated_at": "2026-11-21T00:00:00Z"}
            for sid, tags in (("impl", ["tdd", "issue-7"]), ("rev", ["review-dialogue", "issue-7"]))
        ]

    def test_asks_for_get_session_on_the_ids_that_need_it(self, capsys: pytest.CaptureFixture[str]) -> None:
        page = _page(self._rows(), has_more=False, last_id="rev")
        assert answer_calls(capsys, ["--repo", REPO], [page], github=StubGitHub(issue=_merged)) == 2
        assert unmarked(capsys.readouterr().out.splitlines()) == [
            'call get_session {"session_id":"impl"}', 'call get_session {"session_id":"rev"}', "rerun --cursor start"]

    def test_bundles_with_role_from_the_completed_revision(self, capsys: pytest.CaptureFixture[str]) -> None:
        page = _page(self._rows(), has_more=False, last_id="rev")
        d1, d2 = _detail("impl", None), _detail("rev", "claude/issue-7")
        assert answer_calls(capsys, ["--repo", REPO], [d1, d2, page], github=StubGitHub(issue=_merged)) == 0
        out = capsys.readouterr().out
        assert "impl（修正側" in out and "rev（レビュー側" in out
        assert "対象外" not in out

    def test_partial_completion_still_asks_for_the_rest(self, capsys: pytest.CaptureFixture[str]) -> None:
        page = _page(self._rows(), has_more=False, last_id="rev")
        d1 = _detail("impl", None)
        assert answer_calls(capsys, ["--repo", REPO], [d1, page], github=StubGitHub(issue=_merged)) == 2
        assert unmarked(capsys.readouterr().out.splitlines()) == ['call get_session {"session_id":"rev"}', "rerun --cursor start"]


class TestTruncation:
    def _archived_page(self, name: str, rows: int = 1) -> Page:
        data = [{**_row(f"{name}-{i}", ["issue-1"]), "session_status": "SESSION_STATUS_ARCHIVED"} for i in range(rows)]
        return _page(data, has_more=True, last_id=name)

    def test_truncates_explicitly_instead_of_asking_for_more(self, capsys: pytest.CaptureFixture[str]) -> None:
        page = self._archived_page("p1", STOP_AFTER_ARCHIVED_SESSIONS)
        assert answer_calls(capsys, ["--repo", REPO], [page], github=StubGitHub(issue=_merged)) == 0
        out = capsys.readouterr().out
        assert "打ち切り" in out and f"{STOP_AFTER_ARCHIVED_SESSIONS} 件" in out

    def test_the_run_may_span_several_small_pages(self, capsys: pytest.CaptureFixture[str]) -> None:
        per_page = STOP_AFTER_ARCHIVED_SESSIONS // 10
        pages = [self._archived_page(f"p{i}", per_page) for i in range(10)]
        assert answer_calls(capsys, ["--repo", REPO], pages, github=StubGitHub(issue=_merged)) == 0
        assert "打ち切り" in capsys.readouterr().out

    def test_two_small_pages_are_not_enough_even_though_two_big_pages_were(self, capsys: pytest.CaptureFixture[str]) -> None:
        per_page = STOP_AFTER_ARCHIVED_SESSIONS // 10
        pages = [self._archived_page(f"p{i}", per_page) for i in range(2)]
        assert answer_calls(capsys, ["--repo", REPO], pages, github=StubGitHub(issue=_merged)) == 2

    def test_without_enough_archived_sessions_still_incomplete(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert answer_calls(capsys, ["--repo", REPO], [self._archived_page("p1")], github=StubGitHub(issue=_merged)) == 2


class TestPrBundle:
    """issue を持たない PR（`pr-<番号>` タグ）の束。判定は PR の state、役割は PR の head ブランチ名＝revision（#25）。"""

    HEAD = "claude/sweet-hopper-xfhls6"

    def _args(self) -> list[Answer]:
        rows = [_row("impl", ["pr-36"]), _row("rev", ["review-dialogue", "pr-36"])]
        page = _page(rows, has_more=False, last_id="rev")
        return [page, *_details({"impl": "main", "rev": self.HEAD})]

    def _pr(self, *, merged: bool, state: str = "closed", draft: bool = False) -> Any:
        return lambda n: pull_of(n, state=state, merged=merged, draft=draft, head=self.HEAD)

    def test_merged_pr_bundle_is_done_with_roles_from_head_branch(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc = answer_calls(capsys, ["--repo", REPO, "--format", "json"], self._args(),
                  github=StubGitHub(issue=_merged, pull=self._pr(merged=True)))
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["bundles"] == []
        bundle = out["pr_bundles"][0]
        assert (bundle["pr"], bundle["verdict"]["kind"]) == (36, "終了")
        assert [(s["id"], s["role"]) for s in bundle["sessions"]] == [("impl", "修正側"), ("rev", "レビュー側")]

    def test_open_pr_bundle_is_unfinished_in_table(self, capsys: pytest.CaptureFixture[str]) -> None:
        rc = answer_calls(capsys, ["--repo", REPO], self._args(), github=StubGitHub(issue=_merged, pull=self._pr(merged=False, state="open", draft=True)))
        assert rc == 0
        assert "| PR #36 | 未了 | PR #36 が draft |" in capsys.readouterr().out

    def test_pr_filter_narrows_to_that_pr(self, capsys: pytest.CaptureFixture[str]) -> None:
        rows = [_row("a", ["pr-36"]), _row("b", ["pr-37"]), _row("c", ["issue-7"])]
        page = _page(rows, has_more=False, last_id="c")
        assert answer_calls(capsys, ["--repo", REPO, "--pr", "37", "--format", "json"], [page, *_details({"b": None})],
                    github=StubGitHub(issue=_merged, pull=self._pr(merged=True))) == 0
        out = json.loads(capsys.readouterr().out)
        assert [b["pr"] for b in out["pr_bundles"]] == [37]
        assert out["bundles"] == []

    def test_reviewer_only_pr_bundle_is_judged_and_shown(self, capsys: pytest.CaptureFixture[str]) -> None:
        # 修正側が pr タグを持たない（付け忘れ）形でも、レビュー側だけで束になり判定・表示できる。
        page = _page([_row("rev", ["review-dialogue", "pr-36"])], has_more=False, last_id="rev")
        assert answer_calls(capsys, ["--repo", REPO], [page, *_details({"rev": self.HEAD})], github=StubGitHub(issue=_merged, pull=self._pr(merged=True))) == 0
        assert "| PR #36 | 終了 | PR #36 merged | 無し | #36(merged) | rev（レビュー側 / completed） |" in capsys.readouterr().out

    def test_session_outside_pr_filter_says_issue_or_pr(self, capsys: pytest.CaptureFixture[str]) -> None:
        page = _page([_row("a", ["pr-36"]), _row("b", ["pr-37"])], has_more=False, last_id="b")
        assert answer_calls(capsys, ["--repo", REPO, "--pr", "37"], [page, *_details({"b": None})], github=StubGitHub(issue=_merged, pull=self._pr(merged=True))) == 0
        assert "対象外: a — 引数で指定した issue / PR ではない" in capsys.readouterr().out


def test_closeout_json_lists_the_same_pr_items_for_both_kinds_of_bundles(capsys: pytest.CaptureFixture[str]) -> None:
    # 締めの JSON は PR の値をそのまま書き出す。PR の値に項目が増えても、出力の項目は増えない。
    page = _page([_row("a", ["issue-7"]), _row("b", ["pr-36"])], has_more=False, last_id="b")
    pull = lambda n: pull_of(n, state="closed", merged=True, draft=False, head="claude/x", title="題", body="本文", labels=frozenset({"l"}))
    assert answer_calls(capsys, ["--repo", REPO, "--format", "json"], [page, *_details({"a": None, "b": None})],
                        github=StubGitHub(issue=_merged, pull=pull)) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["bundles"][0]["prs"] == [{"number": 107, "state": "closed", "merged": True, "draft": False, "head": "", "title": ""}]
    assert out["pr_bundles"][0]["pr_state"] == {"number": 36, "state": "closed", "merged": True, "draft": False, "head": "claude/x", "title": "題"}


def test_closeout_follow_up_call_uses_the_closeout_limit(capsys: pytest.CaptureFixture[str]) -> None:
    # #123: 件数は `call` 行にスクリプトが書く（最初の 1 回も呼び足しも `CLOSEOUT_LIST_SESSIONS_LIMIT`）。
    rc = answer_calls(capsys, ["--repo", REPO], [_page([], has_more=True, last_id="session_X")], github=StubGitHub(issue=_merged))
    assert rc == 2
    assert f'"limit":{CLOSEOUT_LIST_SESSIONS_LIMIT},' in capsys.readouterr().out


def test_closeout_reads_the_issue_without_reading_its_dispatch_records(capsys: pytest.CaptureFixture[str]) -> None:
    # 記録を読むのは `gate` だけ。偽の port は、`dispatch_records` を渡さなければ、呼ばれた時点で失敗する。
    page = _page([_row("a", ["issue-7"])], has_more=False, last_id="a")
    assert answer_calls(capsys, ["--repo", REPO], [page, *_details({"a": None})], github=StubGitHub(issue=_merged)) == 0
    assert "| #7 |" in capsys.readouterr().out


def test_without_an_injected_github_the_real_one_needs_a_token(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    page = _page([_row("a", ["issue-7"])], has_more=False, last_id="a")
    assert answer_calls(capsys, ["--repo", REPO], [page, *_details({"a": None})]) == 1
    assert "GH_TOKEN" in capsys.readouterr().err


# 既知のサブコマンドの列挙（独立した値）。session_closeout/__main__.py に足したら、ここも足す。
SUBCOMMANDS = (
    "counterpart", "body-check", "threads", "trim-hook", "record-hook", "self-archive",
    "roundtrip", "events", "dispatch-record", "gate",
)


def test_help_lists_every_subcommand() -> None:
    proc = subprocess.run([str(SCRIPTS / "session_closeout.sh"), "--help"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    listed = {line.strip() for line in proc.stdout.splitlines()}
    assert [name for name in SUBCOMMANDS if name not in listed] == []


@pytest.mark.parametrize("argv", [
    [],
    ["counterpart", "--want", "reviewer", "--issue", "49"],
    ["gate", "--issue", "72", "--flow", "tdd"],
    ["self-archive", "--pr", "95"],
], ids=["closeout", "counterpart", "gate", "self-archive"])
def test_a_result_file_is_not_an_argument(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    # MCP の結果は記録からだけ読む。
    with pytest.raises(SystemExit):
        main([*argv, "page.json"], github=StubGitHub(issue=_merged))
    cap = capsys.readouterr()
    assert cap.out == "" and "page.json" in cap.err
