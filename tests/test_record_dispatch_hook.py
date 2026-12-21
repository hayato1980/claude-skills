"""hook `record-dispatch`（PostToolUse、matcher `mcp__claude-code-remote__create_session`）: dispatch した子を issue の記録に残す（#457）。

hook 本体を stdin の PostToolUse 入力で起動し、偽の GitHub（loopback）が受けた書き込み・終了コード・stderr で固定する。
起動の環境は実際の hook が受け取るものだけにする（`SESSION_CLOSEOUT_REPO_ROOT` は渡さない。cwd は git のリポではない）。
記録の形は `dispatch_record.render` の 1 か所（判断 0019）。書いた本文を `github.issue_fetcher` で読み戻して、`gate` が読める記録であることも確かめる。
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from conftest import HOOKS

from fake_github import Request, serve_routes
from gitrepo import git

from session_closeout import github
from session_closeout.judge import DispatchRecord

HOOK = HOOKS / "impl" / "record-dispatch.sh"
REPO = "acme/widgets"
COMMENTS = ("POST", f"/repos/{REPO}/issues/72/comments")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """利用側のプロジェクト（git のリポで、origin は `REPO`）。"""
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "remote", "add", "origin", f"https://github.com/{REPO}")
    return root


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    """hook が起動される cwd。git のリポではない。"""
    path = tmp_path / "elsewhere"
    path.mkdir()
    return path


def payload(tags: list[str] | None, response: Any, source_url: str | None = f"https://github.com/{REPO}") -> dict[str, Any]:
    tool_input: dict[str, Any] = {"title": "#72 [tdd] 題", "prompt": "p"}
    if source_url is not None:
        tool_input["source_url"] = source_url
    if tags is not None:
        tool_input["tags"] = tags
    return {"hook_event_name": "PostToolUse", "tool_name": "mcp__claude-code-remote__create_session",
            "tool_input": tool_input, "tool_response": response}


@contextmanager
def dispatched(cwd: Path, stdin: dict[str, Any] | str, *, comment_status: int = 201, token: str | None = "tok",
               project: Path | None = None) -> Iterator[tuple[subprocess.CompletedProcess[str], list[Request]]]:
    """偽の GitHub を立て、hook を 1 回起動する。受けたリクエストの列は、hook が終わった後に読む。

    環境は実際の hook が受け取るものだけ（`CLAUDE_PROJECT_DIR` は `project` があれば渡す）。
    """
    with serve_routes({COMMENTS: (comment_status, {"id": 1} if comment_status < 300 else {"message": "denied"})}) as (api, seen):
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN", "SESSION_CLOSEOUT_REPO_ROOT", "CLAUDE_PROJECT_DIR")}
        env["GITHUB_API_URL"] = api
        if token is not None:
            env["GH_TOKEN"] = token
        if project is not None:
            env["CLAUDE_PROJECT_DIR"] = str(project)
        proc = subprocess.run(["bash", str(HOOK)], input=stdin if isinstance(stdin, str) else json.dumps(stdin), capture_output=True,
                              text=True, check=False, env=env, cwd=cwd, timeout=60)
        yield proc, seen


def test_a_successful_dispatch_leaves_a_record_on_the_issue_that_gate_reads(elsewhere: Path) -> None:
    response = [{"type": "text", "text": json.dumps({"id": "session_A", "session_status": "SESSION_STATUS_IDLE"})}]
    with dispatched(elsewhere, payload(["tdd", "issue-72", "dev-workflow"], response)) as (proc, seen):
        assert proc.returncode == 0, proc.stderr
        assert [(r.method, r.path) for r in seen] == [("POST", COMMENTS[1])]
        body = json.loads(seen[0].body)["body"]

    routes = {
        ("GET", f"/repos/{REPO}/issues/72/comments"): (200, [{"body": body}]),
        ("GET", f"/repos/{REPO}/issues/72"): (200, {"state": "open", "created_at": "2026-12-04T09:00:00Z"}),
        ("GET", f"/repos/{REPO}/pulls"): (200, []),
    }
    with serve_routes(routes) as (api, _):
        state = github.issue_fetcher(REPO, "tok", api=api)(72)
    read_back = [(r.session_id, r.flow) for r in state.records]
    assert read_back == [("session_A", "tdd")]
    assert isinstance(state.records[0], DispatchRecord)


def test_a_pending_dispatch_is_recorded_like_a_started_one(elsewhere: Path) -> None:
    # 上限で未起動（SESSION_STATUS_PENDING）でも session id は返る。後で動き出すので、記録に残す。
    response = json.dumps({"ccr": {"id": "session_P", "session_status": "SESSION_STATUS_PENDING"}})
    with dispatched(elsewhere, payload(["review-dialogue", "issue-72"], response)) as (proc, seen):
        assert proc.returncode == 0, proc.stderr
        recorded = json.loads(seen[0].body)["body"]
    assert "`session_P`" in recorded and "`review-dialogue`" in recorded


@pytest.mark.parametrize("tags", [
    ["tdd", "dev-workflow"],  # issue-<番号> が無い
    ["review-dialogue", "pr-91"],  # issue を持たない PR の dispatch は記録しない
    ["tdd", "issue-"],  # 番号が読めない
    ["tdd", "issue-72x"],
    ["issue-72"],  # フロー語が無い（先頭が issue タグ）
    [],
    None,
])
def test_a_dispatch_without_an_issue_tag_writes_nothing(elsewhere: Path, tags: list[str] | None) -> None:
    with dispatched(elsewhere, payload(tags, json.dumps({"id": "session_A"}))) as (proc, seen):
        assert (proc.returncode, proc.stderr, seen) == (0, "", [])


@pytest.mark.parametrize("response", [
    [{"type": "text", "text": "create_session failed: invalid model"}],
    [{"type": "text", "text": json.dumps({"error": "rejected"})}],
    json.dumps({"note": "no id"}),
    "",
    None,
])
def test_a_failed_dispatch_writes_nothing(elsewhere: Path, response: Any) -> None:
    # 結果に session id が無ければ子は作られていない。失敗は呼び手が見る（hook が騒ぐ話ではない）。
    with dispatched(elsewhere, payload(["tdd", "issue-72"], response)) as (proc, seen):
        assert (proc.returncode, proc.stderr, seen) == (0, "", [])


@pytest.mark.parametrize("stdin", ["", "{not json", "[]", "null"])
def test_unreadable_input_is_ignored(elsewhere: Path, stdin: str) -> None:
    with dispatched(elsewhere, stdin) as (proc, seen):
        assert (proc.returncode, proc.stderr, seen) == (0, "", [])


def test_when_github_refuses_the_comment_the_hook_says_so_on_stderr(elsewhere: Path) -> None:
    with dispatched(elsewhere, payload(["tdd", "issue-72"], json.dumps({"id": "session_A"})), comment_status=403) as (proc, seen):
        assert proc.returncode == 1
        assert "dispatch の記録を残せない" in proc.stderr and "#72" in proc.stderr
        assert len(seen) == 1


def test_without_a_github_token_the_hook_says_so_on_stderr(elsewhere: Path) -> None:
    with dispatched(elsewhere, payload(["tdd", "issue-72"], json.dumps({"id": "session_A"})), token=None) as (proc, seen):
        assert proc.returncode == 1 and seen == []
        assert "dispatch の記録を残せない" in proc.stderr and "GH_TOKEN" in proc.stderr


def test_the_record_goes_to_the_repo_of_source_url_not_to_the_one_the_hook_runs_in(elsewhere: Path, project: Path) -> None:
    git(project, "remote", "set-url", "origin", "https://github.com/other/plugin-source")
    with dispatched(elsewhere, payload(["tdd", "issue-72"], json.dumps({"id": "session_A"})), project=project) as (proc, seen):
        assert proc.returncode == 0, proc.stderr
        assert [(r.method, r.path) for r in seen] == [("POST", COMMENTS[1])]


@pytest.mark.parametrize("source_url", [None, "not a url", ""])
def test_without_a_readable_source_url_the_record_goes_to_the_project_the_hook_serves(elsewhere: Path, project: Path, source_url: str | None) -> None:
    stdin = payload(["tdd", "issue-72"], json.dumps({"id": "session_A"}), source_url=source_url)
    with dispatched(elsewhere, stdin, project=project) as (proc, seen):
        assert proc.returncode == 0, proc.stderr
        assert [(r.method, r.path) for r in seen] == [("POST", COMMENTS[1])]


def test_a_flow_word_that_looks_like_an_option_is_recorded_as_is(elsewhere: Path) -> None:
    with dispatched(elsewhere, payload(["-tdd", "issue-72"], json.dumps({"id": "session_A"}))) as (proc, seen):
        assert proc.returncode == 0, proc.stderr
        assert "`-tdd`" in json.loads(seen[0].body)["body"]
