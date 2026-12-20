"""scripts/ci/git_diff.py: unified diff の解析（`parse`）と、`base...HEAD` の取得（`changes`）。

`parse` は diff 文字列を渡して返り値の `Change` を見る。`changes` は一時 git リポに base と変更をコミットして呼ぶ。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from fake_github import git

sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))

from git_diff import Change, changes, parse


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)


def write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def diff_repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    write(path, "docs/a.md", "one\ntwo\nthree\n")
    write(path, "tests/t.py", "x = 1\n")
    commit(path, "base")
    git(path, "branch", "base")
    return path


def test_reads_body_lines_that_look_like_file_headers() -> None:
    diff = (
        "diff --git a/doc.md b/doc.md\n"
        "--- a/doc.md\n"
        "+++ b/doc.md\n"
        "@@ -3 +3 @@\n"
        "--- removed\n"
        "+++ added\n"
    )

    assert parse(diff) == [
        Change(old_path="doc.md", new_path="doc.md", kind="-", number=3, text="-- removed"),
        Change(old_path="doc.md", new_path="doc.md", kind="+", number=3, text="++ added"),
    ]


def test_an_added_file_has_no_old_path_and_a_deleted_file_has_no_new_path() -> None:
    diff = (
        "diff --git a/new.md b/new.md\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/new.md\n"
        "@@ -0,0 +1,2 @@\n"
        "+one\n"
        "+two\n"
        "diff --git a/gone.md b/gone.md\n"
        "deleted file mode 100644\n"
        "--- a/gone.md\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-bye\n"
    )

    assert parse(diff) == [
        Change(old_path="", new_path="new.md", kind="+", number=1, text="one"),
        Change(old_path="", new_path="new.md", kind="+", number=2, text="two"),
        Change(old_path="gone.md", new_path="", kind="-", number=1, text="bye"),
    ]


def test_numbers_restart_at_every_hunk_header() -> None:
    diff = (
        "diff --git a/doc.md b/doc.md\n"
        "--- a/doc.md\n"
        "+++ b/doc.md\n"
        "@@ -2,0 +3,2 @@\n"
        "+a\n"
        "+b\n"
        "@@ -10,2 +12 @@\n"
        "-c\n"
        "-d\n"
        "+e\n"
    )

    assert [(c.kind, c.number, c.text) for c in parse(diff)] == [
        ("+", 3, "a"),
        ("+", 4, "b"),
        ("-", 10, "c"),
        ("-", 11, "d"),
        ("+", 12, "e"),
    ]


def test_context_lines_advance_both_numbers() -> None:
    diff = (
        "diff --git a/doc.md b/doc.md\n"
        "--- a/doc.md\n"
        "+++ b/doc.md\n"
        "@@ -5,4 +5,4 @@\n"
        " keep\n"
        "-old\n"
        "+new\n"
        " keep too\n"
        "\\ No newline at end of file\n"
    )

    assert [(c.kind, c.number, c.text) for c in parse(diff)] == [("-", 6, "old"), ("+", 6, "new")]


def test_form_feed_inside_a_body_line_does_not_shift_later_numbers() -> None:
    diff = "diff --git a/a.py b/a.py\n--- /dev/null\n+++ b/a.py\n@@ -0,0 +1,3 @@\n+x = 1\x0c\n+\x0c\n+b = 2\n"

    assert [(c.number, c.text) for c in parse(diff)] == [(1, "x = 1\x0c"), (2, "\x0c"), (3, "b = 2")]


def test_changes_reads_the_diff_between_base_and_head(diff_repo: Path) -> None:
    write(diff_repo, "docs/a.md", "one\nTWO\nthree\nfour\n")
    write(diff_repo, "docs/b.md", "new\n")
    commit(diff_repo, "change")

    assert changes(diff_repo, "base") == [
        Change(old_path="docs/a.md", new_path="docs/a.md", kind="-", number=2, text="two"),
        Change(old_path="docs/a.md", new_path="docs/a.md", kind="+", number=2, text="TWO"),
        Change(old_path="docs/a.md", new_path="docs/a.md", kind="+", number=4, text="four"),
        Change(old_path="", new_path="docs/b.md", kind="+", number=1, text="new"),
    ]


def test_changes_limits_the_diff_to_the_given_paths(diff_repo: Path) -> None:
    write(diff_repo, "docs/a.md", "changed\n")
    write(diff_repo, "tests/t.py", "x = 2\n")
    commit(diff_repo, "change")

    assert {c.new_path for c in changes(diff_repo, "base", "tests")} == {"tests/t.py"}


def test_changes_raises_oserror_when_base_does_not_exist(diff_repo: Path) -> None:
    with pytest.raises(OSError):
        changes(diff_repo, "no-such-base")
