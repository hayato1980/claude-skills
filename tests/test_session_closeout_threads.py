"""`session_closeout threads`: PR の未対応スレッドを役割別に出す。偽の GitHub REST（`ccr/review_threads` と `pulls/comments/<id>`）に向けて CLI を呼ぶ。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import json
from typing import Any

import pytest
from fake_github import serve_routes

from session_closeout.__main__ import main

REPO = "acme/widgets"
PR = 7
APPROVAL = "[レビュー] 判断の変更の承認依頼（オーナー宛て。修正側は返信しない）"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "tok")
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")


def _thread(ids: list[int], *, resolved: bool = False, path: str = "a.py", line: int | None = 3) -> dict[str, Any]:
    return {"resolved": resolved, "outdated": False, "path": path, "line": line, "comment_ids": ids}


def _routes(threads: list[dict[str, Any]], bodies: dict[int, str]) -> dict[tuple[str, str], Any]:
    routes: dict[tuple[str, str], Any] = {("GET", f"/repos/{REPO}/pulls/{PR}/ccr/review_threads"): (200, threads)}
    for cid, body in bodies.items():
        routes[("GET", f"/repos/{REPO}/pulls/comments/{cid}")] = (200, {"id": cid, "body": body})
    return routes


def _run(routes: dict[tuple[str, str], Any], role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, Any]:
    with serve_routes(routes) as (api, _):
        monkeypatch.setenv("GITHUB_API_URL", api)
        code = main(["threads", "--pr", str(PR), "--role", role, "--repo", REPO])
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def test_fixer_gets_threads_whose_last_word_is_not_their_own(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    routes = _routes(
        [_thread([11]), _thread([21, 22]), _thread([31, 32, 33], path="b.py", line=None)],
        {11: "[レビュー] 直して", 21: "[レビュー] ここ", 22: "[修正] 直した", 31: "[レビュー] 一", 32: "[修正] 二", 33: "[レビュー] 三やはり違う"},
    )

    code, out = _run(routes, "fixer", monkeypatch, capsys)

    assert code == 0
    assert out == [
        {"thread_id": 11, "path": "a.py", "line": 3, "comments": [{"id": 11, "body": "[レビュー] 直して"}]},
        {"thread_id": 31, "path": "b.py", "line": None, "comments": [
            {"id": 31, "body": "[レビュー] 一"}, {"id": 32, "body": "[修正] 二"}, {"id": 33, "body": "[レビュー] 三やはり違う"}]},
    ]


def test_fixer_skips_resolved_threads_and_the_owner_approval_request(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    routes = _routes(
        [_thread([11], resolved=True), _thread([21]), _thread([31, 32])],
        {11: "[レビュー] 済み", 21: APPROVAL + "\n中身", 31: APPROVAL, 32: "オーナー: 承認します", },
    )

    code, out = _run(routes, "fixer", monkeypatch, capsys)

    assert (code, out) == (0, [])


def test_reviewer_gets_unresolved_threads_the_fixer_replied_to(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    routes = _routes(
        [_thread([11]), _thread([21, 22]), _thread([31, 32], resolved=True), _thread([41, 42, 43]), _thread([51, 52])],
        {11: "[レビュー] 未返信", 21: "[レビュー] ここ", 22: "[修正] 直した", 31: "[レビュー] 済", 32: "[修正] 直した",
         41: "[レビュー] 一", 42: "[修正] 二", 43: "[レビュー] やはり違う", 51: APPROVAL, 52: "[修正] 返信してしまった"},
    )

    code, out = _run(routes, "reviewer", monkeypatch, capsys)

    assert code == 0
    assert [t["thread_id"] for t in out] == [21, 51]


def test_a_failed_read_is_reported_and_exits_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    with serve_routes({}) as (api, _):  # 何も無い → 404
        monkeypatch.setenv("GITHUB_API_URL", api)
        code = main(["threads", "--pr", str(PR), "--role", "fixer", "--repo", REPO])

    captured = capsys.readouterr()
    assert (code, captured.out) == (1, "")
    assert f"PR #{PR} のレビュースレッドを取れない" in captured.err
