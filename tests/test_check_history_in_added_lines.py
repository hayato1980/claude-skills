"""check_history_in_added_lines.py: 手順書・差し込み文の追加行に経緯が入っていないか（判断 0021）。

テストは一時 git リポに base と変更をコミットしてスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from fake_github import git

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_history_in_added_lines.py"
SKILL = "plugins/p/skills/s/SKILL.md"
HOOK = "plugins/p/hooks/impl/inject.sh"


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)


def write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def history_repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    write(path, "README.md", "x\n")
    commit(path, "base")
    git(path, "branch", "base")
    return path


def run(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo), "--base", "base"], capture_output=True, text=True, check=False)


def changed(repo: Path, rel: str, text: str) -> subprocess.CompletedProcess[str]:
    write(repo, rel, text)
    commit(repo, "change")
    return run(repo)


@pytest.mark.parametrize(
    "line",
    [
        "この手順は → #234 で決めた。",
        "この手順は（#234）で決めた。",
        "この手順は (#234) で決めた。",
        "2026-12-19 に実測したら 3 回かかった。",
        "2026年12月の実測では 3 回だった。",
        "以前は手で流していた。",
        "レビューで見つかった。",
        "同じ例がある。",
    ],
)
def test_fails_on_history_in_an_added_skill_line(history_repo: Path, line: str) -> None:
    proc = changed(history_repo, SKILL, f"# s\n\n{line}\n")
    assert proc.returncode == 1
    assert proc.stderr.count("\n") == 1
    assert f"{SKILL}:3:" in proc.stderr and "判断 0021" in proc.stderr


@pytest.mark.parametrize(
    "line",
    [
        "実測では 3 回かかる。",
        "理由は [research](../../../../docs/research/instructions-audit-2026-12.md) を見る。",
        "例示は `#<番号>` の形で書く。",
        "判断は [0021](../../../../docs/decisions/0021-skill-docs-do-not-carry-history.md)。",
    ],
)
def test_passes_on_shapes_the_decision_allows(history_repo: Path, line: str) -> None:
    proc = changed(history_repo, SKILL, f"# s\n\n{line}\n")
    assert proc.returncode == 0, proc.stderr


def test_ignores_history_that_is_already_in_the_base(history_repo: Path) -> None:
    write(history_repo, SKILL, "# s\n\n以前は手で流していた。\n")
    commit(history_repo, "old")
    git(history_repo, "branch", "-f", "base")
    proc = changed(history_repo, SKILL, "# s\n\n以前は手で流していた。\n\n手順を足す。\n")
    assert proc.returncode == 0, proc.stderr


def test_ignores_history_in_files_outside_the_scope(history_repo: Path) -> None:
    write(history_repo, "docs/research/a.md", "以前は手で流していた。→ #234\n")
    write(history_repo, "plugins/p/README.md", "以前は手で流していた。\n")
    commit(history_repo, "docs")
    proc = run(history_repo)
    assert proc.returncode == 0, proc.stderr


def test_checks_code_lines_of_hook_scripts_but_not_comment_lines(history_repo: Path) -> None:
    proc = changed(history_repo, HOOK, "#!/bin/bash\n# 以前は手で流していた（#234）\n")
    assert proc.returncode == 0, proc.stderr
    proc = changed(history_repo, HOOK, "#!/bin/bash\n# 以前は手で流していた\necho '以前は手で流していた'\n")
    assert proc.returncode == 1
    assert f"{HOOK}:3:" in proc.stderr


def test_checks_pr_creation_scripts(history_repo: Path) -> None:
    rel = "plugins/p/scripts/pr_creation/render.py"
    proc = changed(history_repo, rel, 'TEXT = "レビューで見つかった"\n')
    assert proc.returncode == 1
    assert f"{rel}:1:" in proc.stderr


def test_ignores_a_line_moved_within_the_diff(history_repo: Path) -> None:
    moved = "例: → #683 のような書き方。\n"
    write(history_repo, "plugins/p/skills/s/a.md", moved)
    commit(history_repo, "old")
    git(history_repo, "branch", "-f", "base")
    (history_repo / "plugins/p/skills/s/a.md").unlink()
    proc = changed(history_repo, "plugins/p/skills/s/b.md", moved)
    assert proc.returncode == 0, proc.stderr


def test_still_fails_on_a_line_that_was_edited_while_moving(history_repo: Path) -> None:
    write(history_repo, "plugins/p/skills/s/a.md", "例: → #683 のような書き方。\n")
    commit(history_repo, "old")
    git(history_repo, "branch", "-f", "base")
    (history_repo / "plugins/p/skills/s/a.md").unlink()
    proc = changed(history_repo, "plugins/p/skills/s/b.md", "例: → #684 のような書き方。\n")
    assert proc.returncode == 1


def test_reports_every_finding_one_line_each(history_repo: Path) -> None:
    proc = changed(history_repo, SKILL, "以前は手で流していた。\nレビューで見つかった。\n")
    assert proc.returncode == 1
    assert len(proc.stderr.splitlines()) == 2


def test_exits_3_when_the_base_does_not_exist(history_repo: Path) -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(history_repo), "--base", "無い"], capture_output=True, text=True, check=False)
    assert proc.returncode == 3
    assert "読めません" in proc.stderr


def test_fails_on_history_moved_in_from_a_file_outside_the_scope(history_repo: Path) -> None:
    line = "以前は手で流していた（#234）。\n"
    write(history_repo, "docs/research/a.md", line)
    commit(history_repo, "old")
    git(history_repo, "branch", "-f", "base")
    (history_repo / "docs/research/a.md").unlink()
    proc = changed(history_repo, SKILL, line)
    assert proc.returncode == 1
    assert f"{SKILL}:1:" in proc.stderr


def test_checks_added_lines_that_start_with_plus_signs(history_repo: Path) -> None:
    proc = changed(history_repo, SKILL, "++ 以前は手で流していた。\n以前は手で流していた。\n")
    assert proc.returncode == 1
    assert len(proc.stderr.splitlines()) == 2


def test_counts_removed_lines_that_start_with_minus_signs_as_moved(history_repo: Path) -> None:
    moved = "-- 以前は手で流していた。\n"
    write(history_repo, "plugins/p/skills/s/a.md", moved)
    commit(history_repo, "old")
    git(history_repo, "branch", "-f", "base")
    (history_repo / "plugins/p/skills/s/a.md").unlink()
    proc = changed(history_repo, "plugins/p/skills/s/b.md", moved)
    assert proc.returncode == 0, proc.stderr
