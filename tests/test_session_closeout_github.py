"""`session_closeout.github`: GitHub REST の adapter（リポに束縛した port の本物）。差し替えの口は向き先 `api` だけで、loopback の偽サーバに差して、実際に送るものと変換の結果を見る。"""

from __future__ import annotations

import json

import pytest
from fake_github import serve_routes

from session_closeout import github
from session_closeout.dispatch_record import DispatchRecord

REPO = "acme/widgets"
RECORD = "<!-- dispatch-record " + json.dumps({"session": "session_A", "flow": "tdd", "at": "2026-12-18T03:00:00Z"}) + " -->"
PR_ROW = {"number": 3, "title": "PR の行", "state": "closed", "merged_at": "2026-12-05T00:00:00Z", "draft": False, "head": {"ref": "claude/issue-72"}}
ISSUE = ("GET", f"/repos/{REPO}/issues/72")
PULLS = ("GET", f"/repos/{REPO}/pulls")
COMMENTS = ("GET", f"/repos/{REPO}/issues/72/comments")


def test_issue_state_is_assembled_from_the_issue_and_its_prs_without_reading_comments() -> None:
    routes = {
        ISSUE: (200, {"state": "open"}),
        PULLS: (200, [PR_ROW, {**PR_ROW, "number": 4, "state": "open", "merged_at": None, "draft": True}]),
    }  # COMMENTS の route は無い: 読めば 404 で失敗する
    with serve_routes(routes) as (api, seen):
        state = github.RestGitHub(REPO, "tok", api=api).issue(72)

    assert state.state == "open"
    assert [(p.number, p.state, p.merged, p.draft) for p in state.prs] == [(3, "closed", True, False), (4, "open", False, True)]
    assert {r.authorization for r in seen} == {"Bearer tok"}
    assert any(r.path.startswith(f"/repos/{REPO}/pulls?") and "head=acme%3Aclaude%2Fissue-72" in r.path for r in seen)
    assert not any("/comments" in r.path for r in seen)


def test_dispatch_records_are_read_from_the_comments_in_order() -> None:
    comments = [{"body": "ふつう"}, {"body": None}, {"body": RECORD}]
    with serve_routes({COMMENTS: (200, comments)}) as (api, _):
        records = github.RestGitHub(REPO, "tok", api=api).dispatch_records(72)

    assert records == (DispatchRecord("session_A", "tdd", "2026-12-18T03:00:00Z"),)


def test_dispatch_records_are_read_across_comment_pages() -> None:
    def comments(path: str) -> tuple[int, object]:
        if path.endswith("&page=1"):  # 満杯のページ → 続きを読む
            return 200, [{"body": "x"}] * (github.PER_PAGE - 1) + [{"body": RECORD}]
        return 200, [{"body": RECORD.replace("session_A", "session_B")}]

    with serve_routes({COMMENTS: comments}) as (api, _):
        records = github.RestGitHub(REPO, "tok", api=api).dispatch_records(72)

    assert [r.session_id for r in records] == ["session_A", "session_B"]


def test_pull_request_state_is_read_with_its_head_branch() -> None:
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, PR_ROW)}) as (api, _):
        pr = github.RestGitHub(REPO, "tok", api=api).pull(3)

    assert (pr.number, pr.state, pr.merged, pr.draft, pr.head) == (3, "closed", True, False, "claude/issue-72")


def test_pull_request_labels_are_read_by_name() -> None:
    row = {**PR_ROW, "labels": [{"id": 1, "name": "needs-owner-merge"}, {"id": 2, "name": "bug"}]}
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, row)}) as (api, _):
        labels = github.RestGitHub(REPO, "tok", api=api).pull_labels(3)

    assert labels == {"needs-owner-merge", "bug"}


def test_pull_request_body_is_empty_when_the_pr_has_none() -> None:
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, {**PR_ROW, "body": None})}) as (api, _):
        assert github.RestGitHub(REPO, "tok", api=api).pull_body(3) == ""
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, {**PR_ROW, "body": "本文"})}) as (api, _):
        assert github.RestGitHub(REPO, "tok", api=api).pull_body(3) == "本文"


def test_review_threads_are_read_with_the_body_of_each_comment() -> None:
    routes = {
        ("GET", f"/repos/{REPO}/pulls/3/ccr/review_threads"): (200, [{"path": "a.py", "line": 7, "resolved": False, "comment_ids": [11, 12]}]),
        ("GET", f"/repos/{REPO}/pulls/comments/11"): (200, {"body": "[レビュー] 直して"}),
        ("GET", f"/repos/{REPO}/pulls/comments/12"): (200, {"body": "[修正] 直した"}),
    }
    with serve_routes(routes) as (api, _):
        threads = github.RestGitHub(REPO, "tok", api=api).review_threads(3)

    assert [(t.path, t.line, t.resolved, [(c.id, c.body) for c in t.comments]) for t in threads] == [
        ("a.py", 7, False, [(11, "[レビュー] 直して"), (12, "[修正] 直した")])]


def test_changed_files_of_a_pull_request_are_read_across_pages_as_they_are() -> None:
    row = {"status": "added", "filename": "a.py", "additions": 1}

    def files(path: str) -> tuple[int, object]:
        if path.endswith("&page=1"):
            return 200, [row] * github.PER_PAGE
        return 200, [{**row, "filename": "last.py"}]

    with serve_routes({("GET", f"/repos/{REPO}/pulls/3/files"): files}) as (api, _):
        found = github.RestGitHub(REPO, "tok", api=api).pull_files(3)

    assert len(found) == github.PER_PAGE + 1
    assert (found[0], found[-1]["filename"]) == (row, "last.py")


def test_issue_comment_post_is_sent_as_json() -> None:
    with serve_routes({("POST", f"/repos/{REPO}/issues/241/comments"): (201, {"id": 1})}) as (api, seen):
        github.RestGitHub(REPO, "tok", api=api).post_comment(241, "dispatch の記録")

    assert [(r.method, r.path, r.content_type, r.authorization) for r in seen] == [
        ("POST", f"/repos/{REPO}/issues/241/comments", "application/json", "Bearer tok")]
    assert json.loads(seen[0].body) == {"body": "dispatch の記録"}


def test_a_response_of_an_unexpected_shape_names_the_issue() -> None:
    with serve_routes({ISSUE: (200, {"message": "no state"}), PULLS: (200, [])}) as (api, _):
        with pytest.raises(ValueError, match="#72 の issue / PR を取れない: KeyError"):
            github.RestGitHub(REPO, "tok", api=api).issue(72)


def test_an_http_error_names_the_pull_request() -> None:
    with serve_routes({}) as (api, _):
        with pytest.raises(ValueError, match="PR #3 を取れない: HTTPError"):
            github.RestGitHub(REPO, "tok", api=api).pull(3)


def test_an_http_error_names_the_pull_request_whose_body_was_read() -> None:
    with serve_routes({}) as (api, _):
        with pytest.raises(ValueError, match="PR #3 の本文を取れない: HTTPError"):
            github.RestGitHub(REPO, "tok", api=api).pull_body(3)


def test_an_http_error_names_the_pull_request_whose_review_threads_were_read() -> None:
    with serve_routes({}) as (api, _):
        with pytest.raises(ValueError, match="PR #3 のレビュースレッドを取れない: HTTPError"):
            github.RestGitHub(REPO, "tok", api=api).review_threads(3)


def test_an_http_error_names_the_issue_whose_records_were_read() -> None:
    with serve_routes({}) as (api, _):
        with pytest.raises(ValueError, match="#72 の dispatch の記録を取れない: HTTPError"):
            github.RestGitHub(REPO, "tok", api=api).dispatch_records(72)


def test_a_failed_post_is_a_value_error() -> None:
    with serve_routes({}) as (api, seen):
        with pytest.raises(ValueError, match="#241 にコメントを書けない: HTTPError"):
            github.RestGitHub(REPO, "tok", api=api).post_comment(241, "x")
    assert [r.method for r in seen] == ["POST"]


def test_from_env_takes_the_token_and_the_endpoint_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, PR_ROW)}) as (api, seen):
        monkeypatch.setenv("GH_TOKEN", "tok")
        monkeypatch.setenv("GITHUB_API_URL", api)
        github.from_env(REPO).pull(3)

    assert {r.authorization for r in seen} == {"Bearer tok"}


def test_from_env_refuses_an_endpoint_outside_the_allowed_range(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_API_URL", "https://ghes.example.com")
    with pytest.raises(ValueError, match="GITHUB_API_URL"):
        github.from_env(REPO)


def test_from_env_without_a_token_is_a_value_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(ValueError, match="GH_TOKEN"):
        github.from_env(REPO)


def test_the_issue_title_is_read_verbatim() -> None:
    with serve_routes({ISSUE: (200, {"title": "feat: 題 `x`"})}) as (api, _):
        assert github.RestGitHub(REPO, "tok", api=api).issue_title(72) == "feat: 題 `x`"


def test_a_pull_request_number_is_not_an_issue() -> None:
    # GitHub の issues API は PR も返す（`pull_request` キーつき）。
    with serve_routes({ISSUE: (200, {"title": "t", "pull_request": {"url": "u"}})}) as (api, _):
        with pytest.raises(ValueError, match="#72.*--pr"):
            github.RestGitHub(REPO, "tok", api=api).issue_title(72)


def test_pull_request_is_read_with_its_title() -> None:
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, {**PR_ROW, "title": "PR の題"})}) as (api, _):
        assert github.RestGitHub(REPO, "tok", api=api).pull(3).title == "PR の題"


def test_a_pull_request_without_a_title_is_an_error() -> None:
    row = {k: v for k, v in PR_ROW.items() if k != "title"}
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, row)}) as (api, _):
        with pytest.raises(ValueError, match="#3"):
            github.RestGitHub(REPO, "tok", api=api).pull(3)


@pytest.mark.parametrize("state", ["dirty", "unknown", "clean"])
def test_pull_request_mergeable_state_is_read_as_is(state: str) -> None:
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, {**PR_ROW, "mergeable_state": state})}) as (api, _):
        assert github.RestGitHub(REPO, "tok", api=api).pull_mergeable_state(3) == state
