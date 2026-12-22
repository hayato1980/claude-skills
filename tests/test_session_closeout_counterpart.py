"""`session_closeout counterpart`: issue / PR について、自分の役割から見た相手を保存ファイルだけで判定する。

list_sessions の実測の行には session_context が無い（#31）ので、行は context 無しで作り、get_session の結果は別ファイルで渡す。
"""

from __future__ import annotations

from transcript_fixture import write_transcript

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from session_closeout.__main__ import main
from session_closeout.counterpart import Target
from session_closeout.loop import EXIT_CALL
from session_closeout.bundles import LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS

REPO = "acme/widgets"
REPO_URL = "https://github.com/acme/widgets"
ISSUE_BRANCH = "claude/issue-49"


@pytest.fixture(autouse=True)
def _own_session(monkeypatch: pytest.MonkeyPatch) -> None:
    # 自分の session id は呼び出し環境から読む。テストごとに環境へ依存させない。
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_unrelated")


def _row(sid: str, tags: list[str], *, archived: bool = False, created_at: str | None = None) -> dict[str, Any]:
    # 実測の list_sessions の行: session_context を持たない。
    row: dict[str, Any] = {"id": sid, "session_status": "SESSION_STATUS_ARCHIVED" if archived else "SESSION_STATUS_IDLE",
                           "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED", "tags": tags, "title": sid}
    if created_at:
        row["created_at"] = created_at
    return row


def _page(tmp_path: Path, name: str, rows: list[dict[str, Any]], *, has_more: bool = False, last_id: str = "x") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps({"ccr": {"data": rows, "has_more": has_more, "last_id": last_id}}), encoding="utf-8")
    return p


def _detail(tmp_path: Path, sid: str, revision: str | None, url: str = REPO_URL) -> Path:
    repo: dict[str, Any] = {"url": url}
    if revision:
        repo["revision"] = revision
    p = tmp_path / f"detail-{sid}.json"
    p.write_text(json.dumps({"ccr": {"id": sid, "session_context": {"sources": [{"git_repository": repo}]}}}), encoding="utf-8")
    return p


def _ask(tmp_path: Path, capsys: pytest.CaptureFixture[str], rows: list[dict[str, Any]], revisions: dict[str, str | None],
         *argv: str, self_id: str | None = None) -> tuple[int, str, str]:
    page = _page(tmp_path, "p1", rows)
    details = [f"--session={_detail(tmp_path, sid, rev)}" for sid, rev in revisions.items()]
    extra = ["--self-id", self_id] if self_id else []
    return _run([*argv, *extra, str(page), *details], capsys)


def _run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    rc = main(["counterpart", "--repo", REPO, *argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_no_session_tagged_for_the_issue_means_none(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = _page(tmp_path, "p1", [_row("session_other", ["issue-7"])])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert (rc, out.strip()) == (0, "none")


def test_candidate_without_session_context_asks_for_get_session_even_when_it_is_the_only_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 候補が 1 つでも revision を確かめる。違う相手を起こしても手順上は成功に見えるため（#30）。
    page = _page(tmp_path, "p1", [_row("session_a", ["issue-49"])])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert rc == EXIT_CALL
    assert out.splitlines() == ['call get_session {"session_id":"session_a"}', "append-file"]


def test_wants_reviewer_finds_the_session_on_the_issue_branch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = _page(tmp_path, "p1", [_row("session_fix", ["issue-49"]), _row("session_rev", ["issue-49"])])
    details = [_detail(tmp_path, "session_fix", None), _detail(tmp_path, "session_rev", ISSUE_BRANCH)]
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(page), *(f"--session={d}" for d in details)], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_wants_fixer_finds_the_session_not_on_the_issue_branch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [_row("session_fix", ["issue-49"]), _row("session_rev", ["issue-49"])]
    revisions = {"session_fix": "main", "session_rev": ISSUE_BRANCH}
    rc, out, _ = _ask(tmp_path, capsys, rows, revisions, "--want", "fixer", "--issue", "49")
    assert (rc, out.strip()) == (0, "found session_fix")


def test_session_without_revision_is_not_the_reviewer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [_row("session_a", ["issue-49"])]
    rc, out, _ = _ask(tmp_path, capsys, rows, {"session_a": None}, "--want", "reviewer", "--issue", "49")
    assert (rc, out.strip()) == (0, "none")


def test_two_candidates_are_ambiguous_not_a_pick(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [_row("session_r1", ["issue-49"]), _row("session_r2", ["issue-49"])]
    rc, out, _ = _ask(tmp_path, capsys, rows, {"session_r1": ISSUE_BRANCH, "session_r2": ISSUE_BRANCH},
                      "--want", "reviewer", "--issue", "49")
    assert (rc, out.strip()) == (0, "ambiguous session_r1,session_r2")


def test_own_session_is_not_its_own_counterpart(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [_row("session_me", ["issue-49"]), _row("session_rev", ["issue-49"])]
    revisions = {"session_rev": ISSUE_BRANCH}
    rc, out, _ = _ask(tmp_path, capsys, rows, revisions, "--want", "reviewer", "--issue", "49", self_id="session_me")
    assert (rc, out.strip()) == (0, "found session_rev")


def test_archived_and_other_issue_and_other_repo_rows_are_not_candidates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = _page(tmp_path, "p1", [_row("session_old", ["issue-49"], archived=True), _row("session_seven", ["issue-7"]),
                                  _row("session_elsewhere", ["issue-49"])])
    detail = _detail(tmp_path, "session_elsewhere", ISSUE_BRANCH, url="https://github.com/acme/other")
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", str(page), f"--session={detail}"], capsys)
    assert (rc, out.strip()) == (0, "none")
    assert "session_elsewhere" in err  # 除いた行と理由は stderr へ


def test_pr_without_issue_is_looked_up_by_pr_tag_and_head_branch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [_row("session_fix", ["pr-12"]), _row("session_rev", ["pr-12"]), _row("session_issue", ["issue-12"])]
    revisions = {"session_fix": "main", "session_rev": "feature/x"}
    rc, out, _ = _ask(tmp_path, capsys, rows, revisions, "--want", "reviewer", "--pr", "12", "--head", "feature/x")
    assert (rc, out.strip()) == (0, "found session_rev")


def test_pr_lookup_without_head_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, _, err = _ask(tmp_path, capsys, [], {}, "--want", "reviewer", "--pr", "12")
    assert rc == 1
    assert "--head" in err


def test_more_pages_are_required_before_deciding(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = _page(tmp_path, "p1", [_row("session_a", ["issue-7"])], has_more=True, last_id="session_a")
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_a"' in out


def _archived_rows(prefix: str, n: int) -> list[dict[str, Any]]:
    return [_row(f"{prefix}{i}", ["issue-49"], archived=True) for i in range(n)]


def test_enough_trailing_archived_sessions_end_the_search(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    live = _page(tmp_path, "p1", [_row("session_rev", ["issue-49"])], has_more=True, last_id="a")
    old = _page(tmp_path, "p2", _archived_rows("s_old", STOP_AFTER_ARCHIVED_SESSIONS), has_more=True, last_id="b")
    detail = _detail(tmp_path, "session_rev", ISSUE_BRANCH)
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(live), str(old), f"--session={detail}"], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_small_pages_of_archived_sessions_do_not_end_the_search_earlier(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # limit=20 で取っても、100 件ずつ 2 ページ分（打ち切りの根拠）に届くまでは続きを求める（#98）。
    live = _page(tmp_path, "p1", [_row("session_rev", ["issue-49"])], has_more=True, last_id="a")
    old1 = _page(tmp_path, "p2", _archived_rows("s_old1_", 20), has_more=True, last_id="b")
    old2 = _page(tmp_path, "p3", _archived_rows("s_old2_", 20), has_more=True, last_id="c")
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", str(live), str(old1), str(old2)], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"c"' in out


def test_too_few_trailing_archived_sessions_do_not_stop(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    live = _page(tmp_path, "p1", [_row("session_rev", ["issue-49"])], has_more=True, last_id="a")
    old1 = _page(tmp_path, "p2", _archived_rows("s_old1_", STOP_AFTER_ARCHIVED_SESSIONS - 1), has_more=True, last_id="b")
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(live), str(old1)], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"b"' in out


def test_the_instruction_to_fetch_more_asks_for_the_same_small_page_size(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # スクリプトの stderr が指示する limit と、runbook が指示する limit を食い違わせない（#98）。値の正本はスクリプト。
    page = _page(tmp_path, "p1", [_row("session_a", ["issue-7"])], has_more=True, last_id="session_a")
    _, out, _ = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert f'"limit":{LIST_SESSIONS_LIMIT}' in out
    detail = _parent_detail(tmp_path, "session_parent", tags=["issue-7"])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--parent", "session_parent", detail], capsys)
    assert rc == EXIT_CALL and f'"limit":{LIST_SESSIONS_LIMIT}' in out


def test_repo_defaults_to_git_remote_origin_like_the_closeout_call(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "work"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", f"{REPO_URL}.git"], check=True)
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(repo))
    page = _page(tmp_path, "p1", [_row("session_rev", ["issue-49"])])
    detail = _detail(tmp_path, "session_rev", ISSUE_BRANCH)
    assert main(["counterpart", "--want", "reviewer", "--issue", "49", str(page), f"--session={detail}"]) == 0
    assert capsys.readouterr().out.strip() == "found session_rev"


def test_self_id_defaults_to_the_environment_variable_with_its_prefix_swapped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")
    rows = [_row("session_me", ["issue-49"]), _row("session_rev", ["issue-49"])]
    rc, out, _ = _ask(tmp_path, capsys, rows, {"session_rev": ISSUE_BRANCH}, "--want", "reviewer", "--issue", "49")
    assert (rc, out.strip()) == (0, "found session_rev")


def test_without_a_known_own_session_id_it_stops_instead_of_silently_not_excluding_itself(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE_SESSION_ID")
    rc, out, err = _ask(tmp_path, capsys, [], {}, "--want", "reviewer", "--issue", "49")
    assert (rc, out) == (1, "")
    assert "--self-id" in err


def test_head_overrides_the_issue_branch_for_a_pr_whose_head_is_not_the_issue_branch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [_row("session_fix", ["issue-49"]), _row("session_rev", ["issue-49"])]
    revisions = {"session_fix": "main", "session_rev": "owner/direct-branch"}
    rc, out, _ = _ask(tmp_path, capsys, rows, revisions, "--want", "reviewer", "--issue", "49", "--head", "owner/direct-branch")
    assert (rc, out.strip()) == (0, "found session_rev")


def test_since_stops_reading_when_the_page_reaches_back_before_the_target_was_created(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 続きがあっても、読んだ最も古い行が対象の作成時刻より前なら、それ以降に対象のセッションは無い。
    page = _page(tmp_path, "p1", [_row("session_new", ["issue-7"], created_at="2026-11-27T14:00:00Z"),
                                  _row("session_old", ["issue-7"], created_at="2026-11-27T13:00:00Z")], has_more=True)
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--since", "2026-11-27T13:54:12Z", str(page)], capsys)
    assert (rc, out.strip()) == (0, "none")


def test_since_at_the_fixers_own_creation_settles_on_the_first_page_even_when_the_issue_is_days_old(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # #109: issue は 6 日前（2026-11-30）、修正側は 5 分前（2026-12-06T05:40）に作られた。レビュー側は修正側より後にしか作られない。
    # --since に修正側の作成時刻を渡せば、先頭ページの最も古い行（修正側より前）で打ち切れ、続きのページがあっても 1 ページで none になる。
    page = _page(tmp_path, "p1", [_row("session_other_new", ["issue-8"], created_at="2026-12-06T05:42:00Z"),
                                  _row("session_before_fixer", ["issue-8"], created_at="2026-12-05T10:00:00Z")], has_more=True)
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--since", "2026-12-06T05:40:36Z", str(page)], capsys)
    assert (rc, out.strip()) == (0, "none")
    # 同じ 1 ページに issue の作成時刻（6 日前）を渡すと、打ち切れず続きのページを求められる。これが #109 の症状。
    rc, _, _ = _run(["--want", "reviewer", "--issue", "49", "--since", "2026-11-30T09:00:00Z", str(page)], capsys)
    assert rc == EXIT_CALL


def test_since_keeps_asking_for_pages_while_every_row_is_newer_than_the_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = _page(tmp_path, "p1", [_row("session_new", ["issue-7"], created_at="2026-11-27T14:00:00Z")], has_more=True,
                 last_id="session_new")
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", "--since", "2026-11-27T13:54:12Z", str(page)], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_new"' in out


def test_without_since_the_old_rule_still_reads_to_the_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = _page(tmp_path, "p1", [_row("session_old", ["issue-7"], created_at="2020-01-01T00:00:00Z")], has_more=True)
    rc, _, _ = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert rc == EXIT_CALL


def test_since_cutoff_still_finds_the_counterpart_on_the_page_it_stopped_at(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 打ち切るページに相手がいるとき: session_context が無いので終了コード 3、get_session を足せば found。
    rows = [_row("session_rev", ["issue-49"], created_at="2026-11-27T14:00:00Z"),
            _row("session_old", ["issue-7"], created_at="2026-11-27T13:00:00Z")]
    page = _page(tmp_path, "p1", rows, has_more=True)
    argv = ["--want", "reviewer", "--issue", "49", "--since", "2026-11-27T13:54:12Z", str(page)]
    rc, out, _ = _run(argv, capsys)
    assert rc == EXIT_CALL and 'call get_session {"session_id":"session_rev"}' in out
    detail = _detail(tmp_path, "session_rev", ISSUE_BRANCH)
    rc, out, _ = _run([*argv, f"--session={detail}"], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_unreadable_created_at_does_not_break_a_listing_read_without_since(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = _page(tmp_path, "p1", [_row("session_other", ["issue-7"], created_at="not-a-time")])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert (rc, out.strip()) == (0, "none")


def _parent_detail(tmp_path: Path, sid: str, *, tags: list[str], revision: str | None = "main", archived: bool = False,
                   parent: str | None = None, url: str = REPO_URL) -> str:
    # get_session の実測の形: 行と違い session_context・tags・session_status・parent_session_id を持つ。
    repo: dict[str, Any] = {"url": url}
    if revision:
        repo["revision"] = revision
    body = {"id": sid, "tags": tags, "session_status": "SESSION_STATUS_ARCHIVED" if archived else "SESSION_STATUS_IDLE",
            "session_context": {"sources": [{"git_repository": repo}]}}
    if parent:
        body["parent_session_id"] = parent
    p = tmp_path / f"parent-{sid}.json"
    p.write_text(json.dumps({"ccr": body}), encoding="utf-8")
    return f"--session={p}"


def _first_page_without_the_parent(tmp_path: Path) -> Path:
    return _page(tmp_path, "p1", [_row("session_other", ["issue-7"])], has_more=True, last_id="session_other")


def test_fixer_is_found_from_the_parents_get_session_without_the_parent_row_on_the_pages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 修正側は対象より何日も前に作られうる。親の行がページに無くても、親の get_session で修正側と確かめられれば決まる（#83）。
    detail = _parent_detail(tmp_path, "session_fix", tags=["issue-49", "tdd"])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--parent", "session_fix", str(_first_page_without_the_parent(tmp_path)),
                       detail], capsys)
    assert (rc, out.strip()) == (0, "found session_fix")


def test_fixer_is_found_from_the_parent_alone_without_reading_any_page(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _parent_detail(tmp_path, "session_fix", tags=["issue-49"])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--parent", "session_fix", detail], capsys)
    assert (rc, out.strip()) == (0, "found session_fix")


@pytest.mark.parametrize("detail_kwargs", [
    {"tags": ["issue-49"], "revision": ISSUE_BRANCH},  # 親が修正側でない（レビュー側と同じブランチ）
    {"tags": ["issue-49"], "archived": True},          # 親がアーカイブ済み
    {"tags": ["issue-7"]},                             # 親が別の issue のセッション
    {"tags": [], "revision": ISSUE_BRANCH},            # タグの無い親が、別のレビュー側（対象ブランチ）
    {"tags": [], "archived": True},                    # タグの無い親がアーカイブ済み
    {"tags": [], "url": "https://github.com/acme/other"},  # タグの無い親が別リポ
], ids=["parent-is-not-the-fixer", "parent-is-archived", "parent-has-another-issue-tag",
        "untagged-parent-is-a-reviewer", "untagged-parent-is-archived", "untagged-parent-is-in-another-repo"])
def test_a_parent_that_does_not_qualify_falls_back_to_reading_the_pages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], detail_kwargs: dict[str, Any]
) -> None:
    detail = _parent_detail(tmp_path, "session_parent", **detail_kwargs)
    rc, out, err = _run(["--want", "fixer", "--issue", "49", "--parent", "session_parent",
                         str(_first_page_without_the_parent(tmp_path)), detail], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_other"' in out


def test_fixer_is_found_from_a_parent_without_any_tag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 手元で開いたセッションが claude/issue-<番号> の PR を作り、タグを持たないとき、レビュー側の親がそのまま修正側（#353）。
    detail = _parent_detail(tmp_path, "session_hand", tags=[])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--parent", "session_hand", str(_first_page_without_the_parent(tmp_path)),
                       detail], capsys)
    assert (rc, out.strip()) == (0, "found session_hand")


def test_fixer_is_found_from_a_parent_without_any_tag_for_a_pr_without_an_issue(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _parent_detail(tmp_path, "session_hand", tags=[])
    rc, out, _ = _run(["--want", "fixer", "--pr", "12", "--head", "feature/x", "--parent", "session_hand", detail], capsys)
    assert (rc, out.strip()) == (0, "found session_hand")


def test_a_parent_that_is_myself_is_not_the_fixer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _parent_detail(tmp_path, "session_hand", tags=[])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--parent", "session_hand", "--self-id", "session_hand",
                       str(_first_page_without_the_parent(tmp_path)), detail], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_other"' in out


def test_without_the_parents_get_session_the_pages_are_read_as_before(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _run(["--want", "fixer", "--issue", "49", "--parent", "session_fix",
                         str(_first_page_without_the_parent(tmp_path))], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_other"' in out


def test_parent_that_does_not_qualify_and_no_pages_asks_for_the_first_page(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _parent_detail(tmp_path, "session_parent", tags=["issue-7"])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--parent", "session_parent", detail], capsys)
    assert rc == EXIT_CALL
    assert out.startswith('call list_sessions {"mine":true')


def test_parent_is_ignored_when_looking_for_the_reviewer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _parent_detail(tmp_path, "session_fix", tags=["issue-49"])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--parent", "session_fix", str(_first_page_without_the_parent(tmp_path)),
                       detail], capsys)
    assert rc == EXIT_CALL


def test_hand_trimmed_rows_without_status_bucket_still_find_the_counterpart(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 画面に返った長い一覧を手で抜くとき、counterpart が要る項目だけ残せば通る（#88）。status_bucket は要らない。
    rows = [{"id": sid, "session_status": "SESSION_STATUS_IDLE", "tags": ["issue-49"], "created_at": "2026-01-01T00:00:00Z"}
            for sid in ("session_fix", "session_rev")]
    revisions = {"session_fix": "main", "session_rev": ISSUE_BRANCH}
    rc, out, _ = _ask(tmp_path, capsys, rows, revisions, "--want", "fixer", "--issue", "49")
    assert (rc, out.strip()) == (0, "found session_fix")


def _child_detail(tmp_path: Path, sid: str, *, tags: list[str], revision: str | None = ISSUE_BRANCH, archived: bool = False,
                  parent: str | None = "cse_unrelated") -> str:
    # 自分が dispatch したレビュー側: revision が対象ブランチで、parent_session_id が自分（既定）。
    return _parent_detail(tmp_path, sid, tags=tags, revision=revision, archived=archived, parent=parent)


def test_reviewer_is_found_from_the_child_without_reading_any_page(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # dispatch したレビュー側の id を渡せば、一覧を遡らずに決まる（#106）。
    detail = _child_detail(tmp_path, "session_rev", tags=["issue-49", "review"])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--child", "session_rev", detail], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


@pytest.mark.parametrize("detail_kwargs", [
    {"tags": ["issue-49"], "revision": "main"},          # 子がレビュー側でない（対象ブランチではない）
    {"tags": ["issue-49"], "archived": True},            # 子がアーカイブ済み
    {"tags": ["issue-7"]},                               # 子が別の issue のセッション
    {"tags": ["issue-49"], "parent": "cse_someone_else"},  # 自分が dispatch した子ではない
    {"tags": ["issue-49"], "parent": None},              # 親が無い
], ids=["child-is-not-the-reviewer", "child-is-archived", "child-has-another-issue-tag", "child-has-another-parent", "child-has-no-parent"])
def test_a_child_that_does_not_qualify_falls_back_to_reading_the_pages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], detail_kwargs: dict[str, Any]
) -> None:
    detail = _child_detail(tmp_path, "session_rev", **detail_kwargs)
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", "--child", "session_rev",
                         str(_first_page_without_the_parent(tmp_path)), detail], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_other"' in out


def test_child_with_a_differently_prefixed_parent_id_is_still_ours(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _child_detail(tmp_path, "session_rev", tags=["issue-49"], parent="session_unrelated")
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--child", "session_rev", detail], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_without_the_childs_get_session_the_pages_are_read_as_before(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", "--child", "session_rev",
                         str(_first_page_without_the_parent(tmp_path))], capsys)
    assert rc == EXIT_CALL
    assert '"after_id":"session_other"' in out


def test_child_is_ignored_when_looking_for_the_fixer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    detail = _child_detail(tmp_path, "session_rev", tags=["issue-49"])
    rc, out, _ = _run(["--want", "fixer", "--issue", "49", "--child", "session_rev", str(_first_page_without_the_parent(tmp_path)),
                       detail], capsys)
    assert rc == EXIT_CALL


def test_reviewer_is_found_from_the_children_listing_when_the_child_id_is_lost(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # --child の id を忘れても、children=true の結果の子 1 件を確かめて決まる（#128）。
    children = _page(tmp_path, "children", [_row("session_rev", ["issue-49", "review"])])
    detail = _child_detail(tmp_path, "session_rev", tags=["issue-49", "review"])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", str(children), detail], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_the_children_file_is_read_only_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # パイプ（シェルの `<(…)`）で渡した一覧は 1 度しか読めない。
    listing = _page(tmp_path, "children", [_row("session_rev", ["issue-49", "review"])]).read_bytes()
    read_end, write_end = os.pipe()
    os.write(write_end, listing)
    os.close(write_end)
    try:
        detail = _child_detail(tmp_path, "session_rev", tags=["issue-49", "review"])
        rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", f"/dev/fd/{read_end}", detail], capsys)
    finally:
        os.close(read_end)
    assert (rc, out.strip()) == (0, "found session_rev")


@pytest.mark.parametrize("children_body", [
    {"ccr": {"data": [], "has_more": False}},
    {"ccr": {"note": "no child sessions"}},
], ids=["empty", "no-data"])
def test_empty_children_listing_is_not_read_as_no_reviewer(tmp_path: Path, capsys: pytest.CaptureFixture[str], children_body: dict[str, Any]) -> None:
    # children=true は has_more を持たず上限も不明。空でも「子は無い」とせず、mine=true の一覧で判定する（#128）。
    children = tmp_path / "children"
    children.write_text(json.dumps(children_body), encoding="utf-8")
    page = _page(tmp_path, "p1", [_row("session_rev", ["issue-49", "review"])])
    detail = _child_detail(tmp_path, "session_rev", tags=["issue-49", "review"])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", str(children), str(page), detail], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_children_candidate_that_does_not_qualify_falls_back_to_the_pages(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    children = _page(tmp_path, "children", [_row("session_other", ["issue-7"])])
    other = _child_detail(tmp_path, "session_other", tags=["issue-7"])
    page = _page(tmp_path, "p1", [_row("session_rev", ["issue-49", "review"])])
    rev = _child_detail(tmp_path, "session_rev", tags=["issue-49", "review"])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", str(children), str(page), other, rev], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_two_qualifying_children_are_not_decided_from_the_children_listing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    children = _page(tmp_path, "children", [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])])
    a = _child_detail(tmp_path, "session_a", tags=["issue-49"])
    b = _child_detail(tmp_path, "session_b", tags=["issue-49"])
    page = _page(tmp_path, "p1", [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", str(children), str(page), a, b], capsys)
    assert (rc, out.strip()) == (0, "ambiguous session_a,session_b")


def test_a_pages_file_without_data_is_still_unreadable(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # mine=true のページに data が無い（取り違えたファイル）のを、空の最終ページと読んで none を返さない（#128）。
    wrong = tmp_path / "wrong"
    wrong.write_text(json.dumps({"ccr": {"id": "session_x", "session_context": {}}}), encoding="utf-8")
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", str(wrong)], capsys)
    assert (rc, out.strip()) == (1, "")


def test_a_children_candidate_without_its_detail_is_not_decided_from_the_children_listing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 2 本のうち 1 本しか詳細が無いと、確かめた 1 本だけで found にしてしまい、ambiguous を見逃す。
    children = _page(tmp_path, "children", [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])])
    a = _child_detail(tmp_path, "session_a", tags=["issue-49"])
    b = _child_detail(tmp_path, "session_b", tags=["issue-49"])
    page = _page(tmp_path, "p1", [_row("session_a", ["issue-49"]), _row("session_b", ["issue-49"])])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", str(children), str(page), a, b], capsys)
    assert (rc, out.strip()) == (0, "ambiguous session_a,session_b")
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--children", str(children), str(page), a], capsys)
    assert rc == EXIT_CALL  # 一覧に落ち、b の詳細を求められる（found session_a にならない）


def test_children_fall_back_to_the_pages_together_with_since(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 実際の呼び出し（child-review-dispatch・retro-closeout）は必ず --since 付き（#128）。
    children = tmp_path / "children"
    children.write_text(json.dumps({"ccr": {"note": "no child sessions"}}), encoding="utf-8")
    page = _page(tmp_path, "p1", [_row("session_rev", ["issue-49", "review"], created_at="2026-02-01T00:00:00Z")])
    rev = _child_detail(tmp_path, "session_rev", tags=["issue-49", "review"])
    rc, out, _ = _run(["--want", "reviewer", "--issue", "49", "--since", "2026-01-01T00:00:00Z", "--children", str(children), str(page), rev], capsys)
    assert (rc, out.strip()) == (0, "found session_rev")


def test_reviewer_lookup_asks_for_my_session_and_the_children_in_one_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                             capsys: pytest.CaptureFixture[str]) -> None:
    """記録から読む入口（`auto`）の 1 回目。自分の `get_session` と dispatch した子の一覧は独立なので、1 回の出力にまとめる（#204）。"""
    write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}])
    rc = main(["counterpart", "--want", "reviewer", "--issue", "49", "--repo", REPO, "--cursor", "start"])
    out = capsys.readouterr().out.splitlines()
    assert rc == EXIT_CALL
    assert out == ["call get_session {}", f'call list_sessions {{"children":true,"limit":{LIST_SESSIONS_LIMIT}}}', "rerun --cursor start"]


class TestTarget:
    """`counterpart` と `roundtrip close` が共有する、対象の組み立て（判断 0008）。"""

    def test_the_branch_defaults_to_the_issue_branch(self) -> None:
        assert Target.of(49, None, None) == Target(49, None, "claude/issue-49")

    def test_head_overrides_the_issue_branch_and_the_issue_tag_still_finds_the_partner(self) -> None:
        assert Target.of(49, 95, "feature/x") == Target(49, None, "feature/x")

    def test_a_pr_without_an_issue_is_found_by_its_pr_tag_and_head(self) -> None:
        assert Target.of(None, 95, "feature/x") == Target(None, 95, "feature/x")

    def test_a_pr_without_an_issue_needs_head(self) -> None:
        with pytest.raises(ValueError, match="--head"):
            Target.of(None, 95, None)


def _next_steps(err: str) -> list[str]:
    return [line for line in err.splitlines() if line.startswith("次:")]


def test_found_says_the_session_is_the_partner_without_assuming_the_caller(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _ask(tmp_path, capsys, [_row("session_rev", ["issue-49"])], {"session_rev": ISSUE_BRANCH}, "--want", "reviewer", "--issue", "49")
    assert (rc, out.strip()) == (0, "found session_rev")
    assert len(_next_steps(err)) == 1 and "相手" in _next_steps(err)[0] and "ポーク" not in _next_steps(err)[0]


def test_none_says_there_is_no_partner_without_assuming_the_caller(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = _page(tmp_path, "p1", [_row("session_other", ["issue-7"])])
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert (rc, out.strip()) == (0, "none")
    assert len(_next_steps(err)) == 1 and "正常" in _next_steps(err)[0] and "ポーク" not in _next_steps(err)[0]


def test_ambiguous_says_to_pick_none_and_hand_off(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rows = [_row("session_r1", ["issue-49"]), _row("session_r2", ["issue-49"])]
    rc, out, err = _ask(tmp_path, capsys, rows, {"session_r1": ISSUE_BRANCH, "session_r2": ISSUE_BRANCH}, "--want", "reviewer", "--issue", "49")
    assert (rc, out.strip()) == (0, "ambiguous session_r1,session_r2")
    assert len(_next_steps(err)) == 1 and "選ばず" in _next_steps(err)[0] and "人へ渡す" in _next_steps(err)[0]


def test_call_lines_from_files_say_to_save_the_results_and_add_them_to_the_arguments(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # ファイル渡しの出力に rerun 行は無い（最後の行は append-file）ので、rerun の引数を付けろとは言わない。
    page = _page(tmp_path, "p1", [_row("session_a", ["issue-49"])])
    rc, out, err = _run(["--want", "reviewer", "--issue", "49", str(page)], capsys)
    assert rc == EXIT_CALL and out.startswith("call get_session") and out.splitlines()[-1] == "append-file"
    assert len(_next_steps(err)) == 1 and "引数のまま" in _next_steps(err)[0] and "ファイル" in _next_steps(err)[0] and "rerun" not in _next_steps(err)[0]


def test_a_failure_says_to_hand_off_after_the_reason(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _ask(tmp_path, capsys, [], {}, "--want", "reviewer", "--pr", "12")
    assert (rc, out) == (1, "")
    lines = err.splitlines()
    assert "--head" in lines[0] and len(_next_steps(err)) == 1 and "人へ渡す" in lines[-1]
