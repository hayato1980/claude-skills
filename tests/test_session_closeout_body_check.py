"""`session_closeout body-check`: PR 本文の識別子・数値が差分と合っているか。偽の GitHub REST（PR 本文）と一時 git リポ（差分）に向けて CLI を呼び、終了コードと警告行だけを見る。"""

from __future__ import annotations

import sys
from pathlib import Path

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import pytest
from fake_github import git, serve_routes

from session_closeout.__main__ import main

REPO = "acme/widgets"
PR = 7


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "tok")


def _commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """main に 1 コミットあり、`feature` ブランチを checkout した一時リポ。差分は各テストが足す。"""
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "README.md").write_text("# base\n", encoding="utf-8")
    _commit(repo, "base")
    git(repo, "switch", "-q", "-c", "feature")
    return repo


def _change(repo: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _commit(repo, "change")


def _check(repo: Path, body: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """(終了コード, 標準出力)。差分の基準は `main`。"""
    routes = {("GET", f"/repos/{REPO}/pulls/{PR}"): (200, {"number": PR, "body": body})}
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(repo))
    with serve_routes(routes) as (api, _):
        monkeypatch.setenv("GITHUB_API_URL", api)
        code = main(["body-check", "--pr", str(PR), "--repo", REPO, "--base", "main"])
    return code, capsys.readouterr().out


def test_warns_about_an_identifier_in_the_body_that_the_diff_does_not_contain(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n"})

    code, out = _check(work, "`count_open_threads` を足した。`Record.__init__` で 1 回だけ読む。", monkeypatch, capsys)

    assert code == 1
    assert "Record.__init__" in out
    assert "count_open_threads" not in out


def test_passes_when_every_identifier_and_number_matches_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n", "tests/test_app.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"})
    body = "`count_open_threads` を `app.py` に足した。2 ファイル。テストを 2 件追加。`app.py` は 39 文字。\n\n```\n`ghost_name` はコードブロックの中\n```\n"

    code, out = _check(work, body, monkeypatch, capsys)

    assert (code, out) == (0, "")


def test_warns_when_the_file_count_in_the_body_differs_from_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n", "b.py": "y = 2\n"})

    code, out = _check(work, "54 ファイルを変えた。", monkeypatch, capsys)

    assert code == 1
    assert "54 ファイル" in out and "2" in out


def test_warns_when_the_character_count_of_a_file_in_the_body_is_stale(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"doc.md": "あいうえお\n"})  # 6 文字（改行を含む）

    code, out = _check(work, "`doc.md` は 120 文字。", monkeypatch, capsys)

    assert code == 1
    assert "120 文字" in out and "6" in out


def test_warns_when_the_added_test_count_in_the_body_differs(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_a.py": "def test_a():\n    pass\n"})

    code, out = _check(work, "テストを 5 件追加した。", monkeypatch, capsys)

    assert code == 1
    assert "5 件" in out and "1" in out
