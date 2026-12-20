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


def _check(repo: Path, body: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], base: str = "main") -> tuple[int, str]:
    """(終了コード, 標準出力)。差分の基準は既定で `main`。"""
    routes = {("GET", f"/repos/{REPO}/pulls/{PR}"): (200, {"number": PR, "body": body})}
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(repo))
    with serve_routes(routes) as (api, _):
        monkeypatch.setenv("GITHUB_API_URL", api)
        code = main(["body-check", "--pr", str(PR), "--repo", REPO, "--base", base])
    return code, capsys.readouterr().out


def _missing(name: str) -> str:
    return f"本文の `{name}` が差分に無い\n"


def test_warns_about_an_identifier_in_the_body_that_the_diff_does_not_contain(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n"})

    code, out = _check(work, "`count_open_threads` を足した。`other_module.py` も触った。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("other_module.py"))


def test_warns_about_a_bare_name_that_survives_only_inside_a_longer_name(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n"})

    code, out = _check(work, "`count_open_threads`（`count`）を足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("count"))


def test_qualified_name_is_found_when_the_diff_holds_its_parts_separately(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"env.py": "class Env:\n    def required_self_id(self):\n        return 1\n"})

    code, out = _check(work, "`Env.required_self_id()` を足した。`Env.gone_method` は消した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("Env.gone_method"))


def test_passes_when_every_identifier_and_number_matches_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n", "tests/test_app.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"})
    body = "`count_open_threads` を `app.py` に足した。2 ファイル。テストを 2 件追加。`app.py` は 39 文字。\n\n```\n`ghost_name` はコードブロックの中\n```\n"

    assert _check(work, body, monkeypatch, capsys) == (0, "")


def test_base_name_given_by_base_option_is_not_an_identifier_to_check(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git(work, "branch", "origin/develop", "main")
    _change(work, {"a.py": "x = 1\n"})

    assert _check(work, "`origin/develop` との差分を見た。", monkeypatch, capsys, base="origin/develop") == (0, "")


def test_warns_when_the_file_count_in_the_body_differs_from_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n", "b.py": "y = 2\n"})

    code, out = _check(work, "54 ファイルを変えた。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「54 ファイル」が実測（変更 2 ファイル）と違う\n")


def test_a_renamed_file_counts_as_one_file(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git(work, "switch", "-q", "main")
    (work / "old.txt").write_text("同じ中身の長めのテキスト\n" * 5, encoding="utf-8")
    _commit(work, "add old")
    git(work, "switch", "-q", "feature")
    git(work, "merge", "-q", "--ff-only", "main")
    git(work, "mv", "old.txt", "new.txt")
    _commit(work, "rename")

    assert _check(work, "1 ファイルを改名した。", monkeypatch, capsys) == (0, "")


def test_character_count_with_thousands_separator_is_read_as_one_number(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"docs/a.md": "あ" * 1233 + "\n"})

    assert _check(work, "`docs/a.md` は 1,234 文字。", monkeypatch, capsys) == (0, "")


def test_warns_when_the_character_count_of_a_file_in_the_body_is_stale(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"doc.md": "あいうえお\n"})  # 6 文字（改行を含む）

    code, out = _check(work, "`doc.md` は 120 文字。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「120 文字」が実測（doc.md は 6 文字）と違う\n")


def test_character_count_is_checked_for_a_file_named_by_its_base_name(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"docs/deep/doc.md": "あいうえお\n"})

    code, out = _check(work, "`doc.md` は 120 文字。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「120 文字」が実測（docs/deep/doc.md は 6 文字）と違う\n")


def test_character_count_before_kara_is_the_old_value_and_is_skipped(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"doc.md": "あいうえお\n"})

    assert _check(work, "`doc.md` を 1500 文字から 6 文字に減らした。", monkeypatch, capsys) == (0, "")


def test_warns_when_the_added_test_count_in_the_body_differs(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_a.py": "def test_a():\n    pass\n"})

    code, out = _check(work, "テストを 5 件追加した。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「テストを 5 件追加」が実測（足したテスト 1 件）と違う\n")


def test_test_count_without_the_word_tsuika_next_to_it_is_left_alone(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_a.py": "def test_a():\n    pass\n"})

    assert _check(work, "既存のテスト 1047 件が通る。テストを 1 件追加。", monkeypatch, capsys) == (0, "")


def test_exit_code_is_3_when_the_diff_cannot_be_read(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _check(work, "本文", monkeypatch, capsys, base="no-such-ref")

    assert (code, out) == (3, "")
