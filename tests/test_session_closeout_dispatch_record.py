"""dispatch の記録（#211）: `dispatch-record` が issue へ残し、`gate` が一覧の代わりに読む。

実行して出力・終了コードで固定する。GitHub の取得・投稿だけ偽物を注入する（往復の読み側は `github.issue_fetcher` を loopback の偽サーバに向けて通す）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from transcript_fixture import tool_call, tool_result, write_transcript

from fake_github import serve_routes

from session_closeout import github
from session_closeout.__main__ import main
from session_closeout.bundles import issue_branch
from session_closeout.judge import DispatchRecord, IssueState

REPO = "acme/widgets"
REPO_URL = "https://github.com/acme/widgets"
ISSUE = 72
ISSUE_BRANCH = issue_branch(ISSUE)
EXIT_STOP = 4


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(tmp_path / "repo"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    for flow in ("tdd", "review-dialogue", "writing-for-agents"):
        skill = tmp_path / "repo" / ".claude" / "skills" / flow / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text("---\nname: x\n---\n\n本文\n", encoding="utf-8")


def _detail(tmp_path: Path, sid: str, *, archived: bool = False, revision: str | None = None) -> Path:
    p = tmp_path / f"{sid}.json"
    repo: dict[str, Any] = {"url": REPO_URL}
    if revision is not None:
        repo["revision"] = revision
    p.write_text(json.dumps({"id": sid, "session_status": "SESSION_STATUS_ARCHIVED" if archived else "SESSION_STATUS_IDLE",
                             "session_context": {"sources": [{"git_repository": repo}]}}), encoding="utf-8")
    return p


def _recorded(*records: DispatchRecord) -> Any:
    return lambda issue: IssueState(state="open", prs=[], records=records)


def _gate(capsys: pytest.CaptureFixture[str], flow: str, fetch: Any, *details: Path) -> tuple[int, list[str]]:
    args = ["gate", "--repo", REPO, "--issue", str(ISSUE), "--flow", flow, "--since", "2026-12-01T00:00:00Z"]
    for d in details:
        args += ["--session", str(d)]
    rc = main(args, fetch=fetch)
    return rc, capsys.readouterr().out.splitlines()


def test_recorded_running_session_stops_without_asking_for_the_session_list(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fetch = _recorded(DispatchRecord("session_A", "tdd", "2026-12-14T00:00:00Z"))
    rc, out = _gate(capsys, "tdd", fetch, _detail(tmp_path, "session_A"))
    assert rc == EXIT_STOP
    assert out[0].startswith("stop duplicate-session ") and "session_A" in out[0]


def test_recorded_session_that_is_archived_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fetch = _recorded(DispatchRecord("session_A", "tdd", "2026-12-14T00:00:00Z"))
    assert _gate(capsys, "tdd", fetch, _detail(tmp_path, "session_A", archived=True)) == (0, ["pass"])


def test_only_the_recorded_ids_are_checked_with_get_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    fetch = _recorded(DispatchRecord("session_A", "tdd", "t"), DispatchRecord("session_B", "review-dialogue", "t"))
    rc, out = _gate(capsys, "tdd", fetch)
    assert rc == 2
    assert out[:2] == ['call get_session {"session_id":"session_A"}', 'call get_session {"session_id":"session_B"}']
    assert not any("list_sessions" in line for line in out)


def test_without_records_the_session_list_is_read_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}, tool_call("list_events", "t0"), tool_result("t0", "ok")])
    rc, out = _gate(capsys, "tdd", lambda issue: IssueState(state="open", prs=[]))
    assert rc == 2
    assert out[0].startswith("call list_sessions ")


def test_recorded_session_of_this_very_session_is_not_a_duplicate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fetch = _recorded(DispatchRecord("cse_me", "tdd", "t"))
    assert _gate(capsys, "tdd", fetch, _detail(tmp_path, "cse_me")) == (0, ["pass"])


@pytest.mark.parametrize(("recorded", "revision", "dispatching", "stops"), [
    ("tdd", None, "tdd", True),
    ("writing-for-agents", None, "tdd", True),  # 修正側は、フロー語が違っても同じブランチへ push する
    ("review-dialogue", ISSUE_BRANCH, "tdd", False),  # レビュー側は push しない
    ("tdd", ISSUE_BRANCH, "review-dialogue", False),
    ("review-dialogue", ISSUE_BRANCH, "review-dialogue", True),
    # 記録のフロー語と revision が食い違うとき、push する側かどうかは revision で決める（フロー語は同じフローかどうかにだけ使う）
    ("tdd", ISSUE_BRANCH, "writing-for-agents", False),  # 記録は修正側のフロー語だが、revision は対象ブランチ＝レビュー側
    ("review-dialogue", "main", "tdd", True),  # 記録はレビューのフロー語だが、revision は別＝push する側
    ("tdd", ISSUE_BRANCH, "tdd", True),  # 同じフロー語なら、revision がレビュー側でも重複
])
def test_which_recorded_session_blocks_which_dispatch(tmp_path: Path, capsys: pytest.CaptureFixture[str], recorded: str,
                                                      revision: str | None, dispatching: str, stops: bool) -> None:
    fetch = _recorded(DispatchRecord("session_A", recorded, "t"))
    rc, out = _gate(capsys, dispatching, fetch, _detail(tmp_path, "session_A", revision=revision))
    assert (rc == EXIT_STOP) is stops
    assert stops or out == ["pass"]


def test_allow_duplicate_still_lets_a_recorded_duplicate_through(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fetch = _recorded(DispatchRecord("session_A", "tdd", "t"))
    rc = main(["gate", "--repo", REPO, "--issue", str(ISSUE), "--flow", "tdd", "--since", "2026-12-01T00:00:00Z", "--allow-duplicate",
               "--session", str(_detail(tmp_path, "session_unrelated"))], fetch=fetch)  # 記録の id を確かめる呼び足しも頼まない
    assert (rc, capsys.readouterr().out.splitlines()) == (0, ["pass"])


# --- 書く側と読む側の往復 ---


def test_dispatch_record_posts_one_comment_that_the_github_fetcher_reads_back() -> None:
    posted: list[tuple[int, str]] = []
    rc = main(["dispatch-record", "--repo", REPO, "--issue", "72", "--session", "session_A", "--flow", "tdd",
               "--at", "2026-12-18T03:00:00Z"], post=lambda issue, body: posted.append((issue, body)))
    assert rc == 0 and len(posted) == 1 and posted[0][0] == 72
    assert "session_A" in posted[0][1] and "tdd" in posted[0][1]  # 人が読める行にも載る

    routes = {
        ("GET", f"/repos/{REPO}/issues/72/comments"): (200, [{"body": "ふつうのコメント"}, {"body": posted[0][1]}]),
        ("GET", f"/repos/{REPO}/issues/72"): (200, {"state": "open", "created_at": "2026-12-04T09:00:00Z"}),
        ("GET", f"/repos/{REPO}/pulls"): (200, []),
    }
    with serve_routes(routes) as (api, _):
        state = github.issue_fetcher(REPO, "token", api=api)(72)
    assert state.records == (DispatchRecord("session_A", "tdd", "2026-12-18T03:00:00Z"),)


def test_dispatch_record_without_a_session_id_is_an_input_failure(capsys: pytest.CaptureFixture[str]) -> None:
    posted: list[Any] = []
    rc = main(["dispatch-record", "--repo", REPO, "--issue", "72", "--session", "", "--flow", "tdd"],
              post=lambda issue, body: posted.append(body))
    assert (rc, posted) == (1, [])


def test_without_an_injected_post_the_real_poster_comments_on_the_issue_through_the_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with serve_routes({("POST", f"/repos/{REPO}/issues/72/comments"): (201, {"id": 1})}) as (api, seen):
        monkeypatch.setenv("GH_TOKEN", "tok")
        monkeypatch.setenv("GITHUB_API_URL", api)
        rc = main(["dispatch-record", "--repo", REPO, "--issue", "72", "--session", "session_A", "--flow", "tdd"])

    assert rc == 0
    assert [(r.method, r.content_type) for r in seen] == [("POST", "application/json")]
    assert "session_A" in json.loads(seen[0].body)["body"]
