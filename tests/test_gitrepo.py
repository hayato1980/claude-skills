"""tests/gitrepo.py: 一時 git リポを作るテストが共有する、git とファイルの補助。実際の git を一時ディレクトリで走らせて確かめる。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from gitrepo import commit, git, write


@pytest.fixture(autouse=True)
def _no_global_git_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """作者がグローバル設定に頼らないことを見るため、HOME の git 設定を空にする。"""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    return path


def test_git_returns_stdout_without_the_trailing_newline(repo: Path) -> None:
    assert git(repo, "symbolic-ref", "--short", "HEAD") == "main"


def test_git_raises_when_the_command_fails(repo: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError):
        git(repo, "rev-parse", "--verify", "no-such-ref")


def test_write_creates_missing_parent_directories(tmp_path: Path) -> None:
    write(tmp_path, "docs/research/note.md", "本文\n")
    assert (tmp_path / "docs" / "research" / "note.md").read_text(encoding="utf-8") == "本文\n"


def test_commit_records_every_change_under_the_given_message(repo: Path) -> None:
    write(repo, "a/b.txt", "x\n")
    commit(repo, "first")
    assert git(repo, "log", "--format=%s") == "first"
    assert git(repo, "ls-files") == "a/b.txt"


def test_commit_needs_no_global_git_identity(repo: Path) -> None:
    write(repo, "a.txt", "x\n")
    commit(repo, "first")
    assert git(repo, "log", "--format=%an <%ae>") == "t <t@example.com>"
