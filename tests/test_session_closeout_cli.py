"""CLI: ページの扱い・失敗時メッセージ・出力（取得関数は偽物を注入し、ネットワークには触らない）。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conftest import SCRIPTS
from stub_github import StubGitHub

from session_closeout.__main__ import main
from session_closeout.bundles import CLOSEOUT_LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS
from session_closeout.judge import IssueState, PullRequest


REPO = "acme/widgets"


def _row(sid: str, tags: list[str]) -> dict[str, Any]:
    return {"id": sid, "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED",
            "tags": tags, "title": sid}


def _detail(tmp_path: Path, sid: str, revision: str | None) -> Path:
    """get_session の結果ファイル。"""
    repo: dict[str, Any] = {"url": "https://github.com/acme/widgets"}
    if revision:
        repo["revision"] = revision
    p = tmp_path / f"detail_{sid}.json"
    p.write_text(json.dumps({"ccr": {"id": sid, "session_context": {"sources": [{"git_repository": repo}]}}}), encoding="utf-8")
    return p


def _detail_args(tmp_path: Path, revisions: dict[str, str | None]) -> list[str]:
    """id ごとの get_session の結果ファイルを作り、`--session` の引数にする。"""
    return [arg for sid, revision in revisions.items() for arg in ("--session", str(_detail(tmp_path, sid, revision)))]


def _write(tmp_path: Path, name: str, rows: list[dict[str, Any]], *, has_more: bool, last_id: str) -> Path:
    p = tmp_path / name
    p.write_text(json.dumps({"ccr": {"data": rows, "has_more": has_more, "last_id": last_id}}), encoding="utf-8")
    return p


def _merged(issue: int) -> IssueState:
    return IssueState(state="closed", prs=[PullRequest(number=issue + 100, state="closed", merged=True, draft=False)])


def test_missing_pages_returns_incomplete_with_after_id(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["--repo", REPO, str(_write(tmp_path, "p1", [], has_more=True, last_id="session_X"))], github=StubGitHub(issue=_merged))
    assert rc == 2
    assert capsys.readouterr().out.splitlines() == [f'call list_sessions {{"mine":true,"limit":{CLOSEOUT_LIST_SESSIONS_LIMIT},"after_id":"session_X"}}', "append-file"]


def test_after_id_follows_the_last_page_given(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p1 = _write(tmp_path, "p1", [], has_more=True, last_id="a")
    p2 = _write(tmp_path, "p2", [], has_more=True, last_id="b")
    assert main(["--repo", REPO, str(p1), str(p2)], github=StubGitHub(issue=_merged)) == 2
    assert 'after_id":"b"' in capsys.readouterr().out


def test_pages_out_of_order_are_rejected(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    last = _write(tmp_path, "p2", [], has_more=False, last_id="b")
    first = _write(tmp_path, "p1", [], has_more=True, last_id="a")
    assert main(["--repo", REPO, str(last), str(first)], github=StubGitHub(issue=_merged)) == 1
    assert "取得順に渡す" in capsys.readouterr().err


def test_unreadable_file_names_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    p = tmp_path / "bad.txt"
    p.write_text("garbage", encoding="utf-8")
    assert main(["--repo", REPO, str(p)], github=StubGitHub(issue=_merged)) == 1
    assert f"{p}: list_sessions の結果として読めない" in capsys.readouterr().err


def test_unreadable_session_detail_file_names_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = _write(tmp_path, "p", [_row("s1", ["issue-5"])], has_more=False, last_id="s1")
    detail = tmp_path / "bad_detail.txt"
    detail.write_text("garbage", encoding="utf-8")
    assert main(["--repo", REPO, str(page), "--session", str(detail)], github=StubGitHub(issue=_merged)) == 1
    assert f"{detail}: get_session の結果として読めない" in capsys.readouterr().err


def test_a_row_without_id_names_the_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    first = _write(tmp_path, "p1", [], has_more=True, last_id="a")
    bare = {k: v for k, v in _row("s1", ["issue-5"]).items() if k != "id"}
    second = _write(tmp_path, "p2", [bare], has_more=False, last_id="b")
    assert main(["--repo", REPO, str(first), str(second)], github=StubGitHub(issue=_merged)) == 1
    assert f"{second}: list_sessions の行に id が無い" in capsys.readouterr().err


def test_a_github_read_that_raises_value_error_is_an_input_failure_with_its_message_on_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def broken(issue: int) -> IssueState:
        raise ValueError("boom")

    page = _write(tmp_path, "p", [_row("s1", ["issue-5"])], has_more=False, last_id="s1")
    assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"s1": None})], github=StubGitHub(issue=broken)) == 1
    assert "boom" in capsys.readouterr().err


class TestOutput:
    def _args(self, tmp_path: Path) -> list[str]:
        rows = [_row("impl", ["tdd", "issue-7"]), _row("rev", ["review-dialogue", "issue-7"]), _row("me", ["issue-7"]), _row("hand", [])]
        page = _write(tmp_path, "p", rows, has_more=False, last_id="hand")
        return [str(page), *_detail_args(tmp_path, {"impl": None, "rev": "claude/issue-7"})]

    def test_table(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--repo", REPO, *self._args(tmp_path), "--self-id", "me"], github=StubGitHub(issue=_merged)) == 0
        lines = capsys.readouterr().out.splitlines()
        assert lines[2] == ("| #7 | 終了 | PR #107 merged | closed | #107(merged) | "
                            "impl（修正側 / completed）<br>rev（レビュー側 / completed） |")
        assert "対象外: me — 自分自身" in lines
        assert "対象外: hand — issue-<番号> / pr-<番号> タグが無い（手で開いたセッション）" in lines

    def test_json(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--repo", REPO, *self._args(tmp_path), "--self-id", "me", "--format", "json"], github=StubGitHub(issue=_merged)) == 0
        out = json.loads(capsys.readouterr().out)
        bundle = out["bundles"][0]
        assert (bundle["issue"], bundle["verdict"]["kind"]) == (7, "終了")
        assert [(s["id"], s["role"]) for s in bundle["sessions"]] == [("impl", "修正側"), ("rev", "レビュー側")]
        assert out["excluded"][0] == {"id": "me", "reason": "自分自身"}


def test_unknown_status_bucket_is_an_input_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    row = {**_row("s1", ["issue-5"]), "status_bucket": "SESSION_STATUS_BUCKET_SOMETHING_NEW"}
    page = _write(tmp_path, "p", [row], has_more=False, last_id="s1")
    assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"s1": None})], github=StubGitHub(issue=_merged)) == 1
    assert "SOMETHING_NEW" in capsys.readouterr().err


def test_repo_defaults_to_git_remote_origin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    subprocess.run(["git", "-C", str(tmp_path / "r"), "remote", "add", "origin", "git@github.com:acme/widgets.git"], check=True)
    monkeypatch.chdir(tmp_path / "r")
    page = _write(tmp_path, "p", [_row("impl", ["issue-7"])], has_more=False, last_id="impl")
    assert main([str(page), *_detail_args(tmp_path, {"impl": None})], github=StubGitHub(issue=_merged)) == 0
    assert "| #7 |" in capsys.readouterr().out


def test_repo_unreadable_without_remote_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    monkeypatch.chdir(tmp_path / "r")
    page = _write(tmp_path, "p", [_row("impl", ["issue-7"])], has_more=False, last_id="impl")
    assert main([str(page)], github=StubGitHub(issue=_merged)) == 1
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
    page = _write(tmp_path, "p", [_row("impl", ["issue-7"])], has_more=False, last_id="impl")
    assert main([str(page), *_detail_args(tmp_path, {"impl": None})], github=StubGitHub(issue=_merged)) == 0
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

    def test_asks_for_get_session_on_the_ids_that_need_it(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        page = _write(tmp_path, "p", self._rows(), has_more=False, last_id="rev")
        assert main(["--repo", REPO, str(page)], github=StubGitHub(issue=_merged)) == 2
        assert capsys.readouterr().out.splitlines() == [
            'call get_session {"session_id":"impl"}', 'call get_session {"session_id":"rev"}', "append-file"]

    def test_bundles_with_role_from_the_completed_revision(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        page = _write(tmp_path, "p", self._rows(), has_more=False, last_id="rev")
        d1, d2 = _detail(tmp_path, "impl", None), _detail(tmp_path, "rev", "claude/issue-7")
        assert main(["--repo", REPO, "--session", str(d1), "--session", str(d2), str(page)], github=StubGitHub(issue=_merged)) == 0
        out = capsys.readouterr().out
        assert "impl（修正側" in out and "rev（レビュー側" in out
        assert "対象外" not in out

    def test_partial_completion_still_asks_for_the_rest(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        page = _write(tmp_path, "p", self._rows(), has_more=False, last_id="rev")
        d1 = _detail(tmp_path, "impl", None)
        assert main(["--repo", REPO, "--session", str(d1), str(page)], github=StubGitHub(issue=_merged)) == 2
        assert capsys.readouterr().out.splitlines() == ['call get_session {"session_id":"rev"}', "append-file"]


class TestTruncation:
    def _archived_page(self, tmp_path: Path, name: str, rows: int = 1) -> Path:
        data = [{**_row(f"{name}-{i}", ["issue-1"]), "session_status": "SESSION_STATUS_ARCHIVED"} for i in range(rows)]
        return _write(tmp_path, name, data, has_more=True, last_id=name)

    def test_truncates_explicitly_instead_of_asking_for_more(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        page = str(self._archived_page(tmp_path, "p1", STOP_AFTER_ARCHIVED_SESSIONS))
        assert main(["--repo", REPO, page], github=StubGitHub(issue=_merged)) == 0
        out = capsys.readouterr().out
        assert "打ち切り" in out and f"{STOP_AFTER_ARCHIVED_SESSIONS} 件" in out

    def test_the_run_may_span_several_small_pages(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        per_page = STOP_AFTER_ARCHIVED_SESSIONS // 10
        pages = [str(self._archived_page(tmp_path, f"p{i}", per_page)) for i in range(10)]
        assert main(["--repo", REPO, *pages], github=StubGitHub(issue=_merged)) == 0
        assert "打ち切り" in capsys.readouterr().out

    def test_two_small_pages_are_not_enough_even_though_two_big_pages_were(self, tmp_path: Path) -> None:
        per_page = STOP_AFTER_ARCHIVED_SESSIONS // 10
        pages = [str(self._archived_page(tmp_path, f"p{i}", per_page)) for i in range(2)]
        assert main(["--repo", REPO, *pages], github=StubGitHub(issue=_merged)) == 2

    def test_without_enough_archived_sessions_still_incomplete(self, tmp_path: Path) -> None:
        assert main(["--repo", REPO, str(self._archived_page(tmp_path, "p1"))], github=StubGitHub(issue=_merged)) == 2


class TestPrBundle:
    """issue を持たない PR（`pr-<番号>` タグ）の束。判定は PR の state、役割は PR の head ブランチ名＝revision（#25）。"""

    HEAD = "claude/sweet-hopper-xfhls6"

    def _args(self, tmp_path: Path) -> list[str]:
        rows = [_row("impl", ["pr-36"]), _row("rev", ["review-dialogue", "pr-36"])]
        page = _write(tmp_path, "p", rows, has_more=False, last_id="rev")
        return [str(page), *_detail_args(tmp_path, {"impl": "main", "rev": self.HEAD})]

    def _pr(self, *, merged: bool, state: str = "closed", draft: bool = False) -> Any:
        return lambda n: PullRequest(number=n, state=state, merged=merged, draft=draft, head=self.HEAD)

    def test_merged_pr_bundle_is_done_with_roles_from_head_branch(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        rc = main(["--repo", REPO, *self._args(tmp_path), "--format", "json"],
                  github=StubGitHub(issue=_merged, pull=self._pr(merged=True)))
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["bundles"] == []
        bundle = out["pr_bundles"][0]
        assert (bundle["pr"], bundle["verdict"]["kind"]) == (36, "終了")
        assert [(s["id"], s["role"]) for s in bundle["sessions"]] == [("impl", "修正側"), ("rev", "レビュー側")]

    def test_open_pr_bundle_is_unfinished_in_table(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rc = main(["--repo", REPO, *self._args(tmp_path)], github=StubGitHub(issue=_merged, pull=self._pr(merged=False, state="open", draft=True)))
        assert rc == 0
        assert "| PR #36 | 未了 | PR #36 が draft |" in capsys.readouterr().out

    def test_pr_filter_narrows_to_that_pr(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        rows = [_row("a", ["pr-36"]), _row("b", ["pr-37"]), _row("c", ["issue-7"])]
        page = _write(tmp_path, "p", rows, has_more=False, last_id="c")
        assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"b": None}), "--pr", "37", "--format", "json"],
                    github=StubGitHub(issue=_merged, pull=self._pr(merged=True))) == 0
        out = json.loads(capsys.readouterr().out)
        assert [b["pr"] for b in out["pr_bundles"]] == [37]
        assert out["bundles"] == []

    def test_reviewer_only_pr_bundle_is_judged_and_shown(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        # 修正側が pr タグを持たない（付け忘れ）形でも、レビュー側だけで束になり判定・表示できる。
        page = _write(tmp_path, "p", [_row("rev", ["review-dialogue", "pr-36"])], has_more=False, last_id="rev")
        assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"rev": self.HEAD})], github=StubGitHub(issue=_merged, pull=self._pr(merged=True))) == 0
        assert "| PR #36 | 終了 | PR #36 merged | 無し | #36(merged) | rev（レビュー側 / completed） |" in capsys.readouterr().out

    def test_session_outside_pr_filter_says_issue_or_pr(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        page = _write(tmp_path, "p", [_row("a", ["pr-36"]), _row("b", ["pr-37"])], has_more=False, last_id="b")
        assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"b": None}), "--pr", "37"], github=StubGitHub(issue=_merged, pull=self._pr(merged=True))) == 0
        assert "対象外: a — 引数で指定した issue / PR ではない" in capsys.readouterr().out


def test_closeout_follow_up_call_uses_the_closeout_limit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # #123: 件数は `call` 行にスクリプトが書く（最初の 1 回も呼び足しも、ファイル渡しの予備でも `CLOSEOUT_LIST_SESSIONS_LIMIT`）。
    rc = main(["--repo", REPO, str(_write(tmp_path, "p1", [], has_more=True, last_id="session_X"))], github=StubGitHub(issue=_merged))
    assert rc == 2
    assert f'"limit":{CLOSEOUT_LIST_SESSIONS_LIMIT},' in capsys.readouterr().out


def test_closeout_reads_the_issue_without_reading_its_dispatch_records(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 記録を読むのは `gate` だけ。偽の port は、`dispatch_records` を渡さなければ、呼ばれた時点で失敗する。
    page = _write(tmp_path, "p", [_row("a", ["issue-7"])], has_more=False, last_id="a")
    assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"a": None})], github=StubGitHub(issue=_merged)) == 0
    assert "| #7 |" in capsys.readouterr().out


def test_without_an_injected_github_the_real_one_needs_a_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    page = _write(tmp_path, "p", [_row("a", ["issue-7"])], has_more=False, last_id="a")
    assert main(["--repo", REPO, str(page), *_detail_args(tmp_path, {"a": None})]) == 1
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
