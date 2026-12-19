"""`session_closeout.github`: GitHub REST の adapter。差し替えの口は向き先 `api` だけで、loopback の偽サーバに差して、実際に送るものと変換の結果を見る。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import json

import pytest
from fake_github import Request, serve_routes

from session_closeout import github
from session_closeout.judge import DispatchRecord

REPO = "acme/widgets"
RECORD = "<!-- dispatch-record " + json.dumps({"session": "session_A", "flow": "tdd", "at": "2026-12-18T03:00:00Z"}) + " -->"
PR_ROW = {"number": 3, "state": "closed", "merged_at": "2026-12-05T00:00:00Z", "draft": False, "head": {"ref": "claude/issue-72"}}
ISSUE = ("GET", f"/repos/{REPO}/issues/72")
PULLS = ("GET", f"/repos/{REPO}/pulls")
COMMENTS = ("GET", f"/repos/{REPO}/issues/72/comments")


def test_issue_state_is_assembled_from_the_issue_its_prs_and_its_dispatch_records() -> None:
    routes = {
        ISSUE: (200, {"state": "open", "created_at": "2026-12-04T09:00:00Z"}),
        PULLS: (200, [PR_ROW, {**PR_ROW, "number": 4, "state": "open", "merged_at": None, "draft": True}]),
        COMMENTS: (200, [{"body": "ふつう"}, {"body": None}, {"body": RECORD}]),
    }
    with serve_routes(routes) as (api, seen):
        state = github.issue_fetcher(REPO, "tok", api=api)(72)

    assert (state.state, state.created_at) == ("open", "2026-12-04T09:00:00Z")
    assert [(p.number, p.state, p.merged, p.draft) for p in state.prs] == [(3, "closed", True, False), (4, "open", False, True)]
    assert state.records == (DispatchRecord("session_A", "tdd", "2026-12-18T03:00:00Z"),)
    assert {r.authorization for r in seen} == {"Bearer tok"}
    assert any(r.path.startswith(f"/repos/{REPO}/pulls?") and "head=acme%3Aclaude%2Fissue-72" in r.path for r in seen)


def test_dispatch_records_are_read_across_comment_pages() -> None:
    def comments(path: str) -> tuple[int, object]:
        if path.endswith("&page=1"):  # 満杯のページ → 続きを読む
            return 200, [{"body": "x"}] * (github.COMMENTS_PER_PAGE - 1) + [{"body": RECORD}]
        return 200, [{"body": RECORD.replace("session_A", "session_B")}]

    with serve_routes({ISSUE: (200, {"state": "open"}), PULLS: (200, []), COMMENTS: comments}) as (api, _):
        state = github.issue_fetcher(REPO, "tok", api=api)(72)

    assert [r.session_id for r in state.records] == ["session_A", "session_B"]


def test_pull_request_state_is_read_with_its_head_branch() -> None:
    with serve_routes({("GET", f"/repos/{REPO}/pulls/3"): (200, PR_ROW)}) as (api, _):
        pr = github.pr_fetcher(REPO, "tok", api=api)(3)

    assert (pr.number, pr.state, pr.merged, pr.draft, pr.head) == (3, "closed", True, False, "claude/issue-72")


def test_issue_comment_post_is_sent_as_json() -> None:
    with serve_routes({("POST", f"/repos/{REPO}/issues/241/comments"): (201, {"id": 1})}) as (api, seen):
        github.poster(REPO, "tok", api=api)(241, "dispatch の記録")

    assert [(r.method, r.path, r.content_type, r.authorization) for r in seen] == [
        ("POST", f"/repos/{REPO}/issues/241/comments", "application/json", "Bearer tok")]
    assert json.loads(seen[0].body) == {"body": "dispatch の記録"}


def test_a_response_of_an_unexpected_shape_names_the_issue() -> None:
    with serve_routes({ISSUE: (200, {"message": "no state"}), PULLS: (200, []), COMMENTS: (200, [])}) as (api, _):
        with pytest.raises(ValueError, match="#72 の issue / PR を取れない: KeyError"):
            github.issue_fetcher(REPO, "tok", api=api)(72)


def test_an_http_error_names_the_pull_request() -> None:
    with serve_routes({}) as (api, _):
        with pytest.raises(ValueError, match="PR #3 を取れない: HTTPError"):
            github.pr_fetcher(REPO, "tok", api=api)(3)


def test_a_failed_post_is_a_value_error() -> None:
    with serve_routes({}) as (api, seen):
        with pytest.raises(ValueError, match="#241 にコメントを書けない: HTTPError"):
            github.poster(REPO, "tok", api=api)(241, "x")
    assert isinstance(seen[0], Request)
