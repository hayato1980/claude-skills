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
from session_closeout.threads import ReviewThread, ThreadComment

REPO = "acme/widgets"
PR = 7
APPROVAL = "[レビュー] 判断の変更の承認依頼（オーナー宛て。修正側は返信しない）"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "tok")


def _thread(ids: list[int], *, resolved: bool = False, path: str = "a.py", line: int | None = 3) -> dict[str, Any]:
    return {"resolved": resolved, "outdated": False, "path": path, "line": line, "comment_ids": ids}


def _routes(threads: list[dict[str, Any]], bodies: dict[int, str]) -> dict[tuple[str, str], Any]:
    routes: dict[tuple[str, str], Any] = {("GET", f"/repos/{REPO}/pulls/{PR}/ccr/review_threads"): (200, threads)}
    for cid, body in bodies.items():
        routes[("GET", f"/repos/{REPO}/pulls/comments/{cid}")] = (200, {"id": cid, "body": body})
    return routes


def _run(routes: dict[tuple[str, str], Any], role: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, Any, str]:
    """(終了コード, 標準出力の JSON（出力が無ければ None）, 標準エラー)。"""
    with serve_routes(routes) as (api, _):
        monkeypatch.setenv("GITHUB_API_URL", api)
        code = main(["threads", "--pr", str(PR), "--role", role, "--repo", REPO])
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if captured.out.strip() else None, captured.err


def test_fixer_gets_threads_whose_last_word_is_not_their_own(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    routes = _routes(
        [_thread([11]), _thread([21, 22]), _thread([31, 32, 33], path="b.py", line=None)],
        {11: "[レビュー] 直して", 21: "[レビュー] ここ", 22: "[修正] 直した", 31: "[レビュー] 一", 32: "[修正] 二", 33: "[レビュー] 三やはり違う"},
    )

    code, out, _ = _run(routes, "fixer", monkeypatch, capsys)

    assert code == 0
    assert out == [
        {"thread_id": 11, "path": "a.py", "line": 3, "comments": [{"id": 11, "body": "[レビュー] 直して"}]},
        {"thread_id": 31, "path": "b.py", "line": None, "comments": [
            {"id": 31, "body": "[レビュー] 一"}, {"id": 32, "body": "[修正] 二"}, {"id": 33, "body": "[レビュー] 三やはり違う"}]},
    ]


def test_fixer_skips_resolved_threads_and_the_owner_approval_request(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    routes = _routes(
        [_thread([11], resolved=True), _thread([21]), _thread([31, 32])],
        {11: "[レビュー] 済み", 21: APPROVAL + "\n中身", 31: APPROVAL, 32: "オーナー: 承認します"},
    )

    code, out, _ = _run(routes, "fixer", monkeypatch, capsys)

    assert (code, out) == (0, [])


def test_reviewer_gets_open_threads_whose_last_word_is_not_their_own_but_not_the_owner_approval_request(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # 承認依頼スレッドはオーナー宛てで、レビュー側は resolve せず合意の判定からも外す（runbook 7-1a）。差し戻しは人の返信なので、スレッドを直接読む。
    routes = _routes(
        [_thread([11]), _thread([21, 22]), _thread([31, 32], resolved=True), _thread([41, 42, 43]), _thread([51, 52]), _thread([61, 62])],
        {11: "[レビュー] 未返信", 21: "[レビュー] ここ", 22: "[修正] 直した", 31: "[レビュー] 済", 32: "[修正] 直した",
         41: "[レビュー] 一", 42: "[修正] 二", 43: "[レビュー] やはり違う", 51: APPROVAL, 52: "[修正] 返信してしまった",
         61: "[レビュー] ここ", 62: "オーナー: 人が書いたコメント"},
    )

    code, out, _ = _run(routes, "reviewer", monkeypatch, capsys)

    assert code == 0
    assert [t["thread_id"] for t in out] == [21, 61]


def test_a_failed_read_is_reported_and_exits_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run({}, "fixer", monkeypatch, capsys)  # 何も無い → 404

    assert (code, out) == (1, None)
    assert f"PR #{PR} のレビュースレッドを取れない" in err


def test_an_injected_fetch_replaces_github(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # 他のサブコマンド（gate / dispatch-record）と同じく、取得関数を差し込める。差し込んだときは GitHub に触れない。
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setenv("GITHUB_API_URL", "http://127.0.0.1:9")  # 触れたら接続できずに失敗する
    asked: list[int] = []

    def fetch(pr: int) -> list[ReviewThread]:
        asked.append(pr)
        return [ReviewThread("a.py", 3, False, (ThreadComment(11, "[レビュー] 直して"),))]

    code = main(["threads", "--pr", str(PR), "--role", "fixer", "--repo", REPO], fetch_threads=fetch)

    assert code == 0
    assert asked == [PR]
    assert [t["thread_id"] for t in json.loads(capsys.readouterr().out)] == [11]
