"""check_orphaned_links.py: 差分で消えたリポ内リンクの先が、差分後に孤立していないか（#348）。

テストは一時 git リポに base と変更をコミットしてスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from gitrepo import commit, git, write

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_orphaned_links.py"
RUNBOOK = "plugins/p/skills/s/runbook.md"
RESEARCH = "docs/research/measure.md"


@pytest.fixture
def linked_repo(tmp_path: Path) -> Path:
    """手順書の「節」から実測記録へ、README から別の文書へリンクがある base。"""
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    write(path, RUNBOOK, "## 節\n\n実測は [記録](../../../../docs/research/measure.md) にある。\n\n## 残る節\n本文\n")
    write(path, RESEARCH, "# 実測\n")
    write(path, "README.md", "[文書](docs/other.md)\n")
    write(path, "docs/other.md", "# 他\n")
    commit(path, "base")
    git(path, "branch", "base")
    return path


def run(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo), "--base", "base"], capture_output=True, text=True, check=False)


def changed(repo: Path, rel: str, text: str) -> subprocess.CompletedProcess[str]:
    write(repo, rel, text)
    commit(repo, "change")
    return run(repo)


def test_passes_when_nothing_changed(linked_repo: Path) -> None:
    assert run(linked_repo).returncode == 0


def test_fails_when_deleting_a_section_orphans_the_document_it_linked_to(linked_repo: Path) -> None:
    proc = changed(linked_repo, RUNBOOK, "## 残る節\n本文\n")
    assert proc.returncode == 1
    assert RUNBOOK in proc.stderr and RESEARCH in proc.stderr


def test_passes_when_the_link_moved_to_another_document(linked_repo: Path) -> None:
    write(linked_repo, "docs/moved.md", "実測は [記録](./research/measure.md)\n")
    proc = changed(linked_repo, RUNBOOK, "## 残る節\n本文\n")
    assert proc.returncode == 0, proc.stderr


def test_passes_when_another_link_to_it_remains_in_the_same_file(linked_repo: Path) -> None:
    proc = changed(linked_repo, RUNBOOK, "## 残る節\n\n[記録](../../../../docs/research/measure.md)\n")
    assert proc.returncode == 0, proc.stderr


def test_passes_when_the_linked_document_is_deleted_too(linked_repo: Path) -> None:
    (linked_repo / RESEARCH).unlink()
    proc = changed(linked_repo, RUNBOOK, "## 残る節\n本文\n")
    assert proc.returncode == 0, proc.stderr


def test_ignores_external_links_and_links_to_non_documents(linked_repo: Path) -> None:
    write(linked_repo, "docs/a.md", "[w](https://example.com/x) [s](run.sh)\n")
    write(linked_repo, "docs/run.sh", "echo\n")
    commit(linked_repo, "more")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/a.md", "なし\n")
    assert proc.returncode == 0, proc.stderr


def test_does_not_report_a_document_that_was_already_orphaned(linked_repo: Path) -> None:
    write(linked_repo, "docs/lonely.md", "# 誰からも引かれない\n")
    commit(linked_repo, "lonely")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/other.md", "# 他 2\n")
    assert proc.returncode == 0, proc.stderr


def test_exits_3_when_the_base_cannot_be_resolved(linked_repo: Path) -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(linked_repo), "--base", "nope"], capture_output=True, text=True, check=False)
    assert proc.returncode == 3


URL = "https://github.com/hayato1980/claude-skills/blob/main"


def test_fails_when_deleting_a_section_orphans_a_document_linked_by_repository_blob_url(linked_repo: Path) -> None:
    write(linked_repo, RUNBOOK, f"## 節\n\n実測は [記録]({URL}/docs/research/measure.md) にある。\n\n## 残る節\n本文\n")
    commit(linked_repo, "absolute link")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, RUNBOOK, "## 残る節\n本文\n")
    assert proc.returncode == 1
    assert RESEARCH in proc.stderr


def test_a_blob_url_link_elsewhere_keeps_the_document_referenced(linked_repo: Path) -> None:
    write(linked_repo, "docs/moved.md", f"[記録]({URL}/docs/research/measure.md)\n")
    proc = changed(linked_repo, RUNBOOK, "## 残る節\n本文\n")
    assert proc.returncode == 0, proc.stderr


def test_removing_the_relative_link_is_not_an_orphan_when_only_a_blob_url_link_remains(linked_repo: Path) -> None:
    write(linked_repo, "docs/moved.md", f"[記録]({URL}/plugins/p/skills/s/runbook.md)\n")
    write(linked_repo, "docs/b.md", "[r](../plugins/p/skills/s/runbook.md)\n")
    commit(linked_repo, "links to runbook")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/b.md", "なし\n")
    assert proc.returncode == 0, proc.stderr


def test_a_removed_link_to_an_external_site_is_ignored(linked_repo: Path) -> None:
    write(linked_repo, "docs/c.md", "[w](https://example.com/docs/research/measure.md)\n")
    commit(linked_repo, "external")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/c.md", "なし\n")
    assert proc.returncode == 0, proc.stderr


def test_a_removed_blob_url_of_another_repository_is_ignored_even_when_the_path_matches(linked_repo: Path) -> None:
    write(linked_repo, "docs/d.md", "[記録](https://github.com/other/repo/blob/main/docs/research/measure.md)\n")
    commit(linked_repo, "other repo")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/d.md", "なし\n")
    assert proc.returncode == 0, proc.stderr


def test_a_removed_percent_encoded_relative_link_is_reported_by_its_decoded_path(linked_repo: Path) -> None:
    write(linked_repo, "docs/e.md", "[x](f%20g.md)\n")
    write(linked_repo, "docs/f g.md", "# f\n")
    commit(linked_repo, "encoded")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/e.md", "なし\n")
    assert proc.returncode == 1
    assert "docs/f g.md" in proc.stderr


def test_a_removed_relative_link_with_an_encoded_colon_is_not_taken_for_an_external_url(linked_repo: Path) -> None:
    write(linked_repo, "docs/e.md", "[x](f%3Ag.md)\n")
    write(linked_repo, "docs/f:g.md", "# f\n")
    commit(linked_repo, "encoded colon")
    git(linked_repo, "branch", "-f", "base")
    proc = changed(linked_repo, "docs/e.md", "なし\n")
    assert proc.returncode == 1
    assert "docs/f:g.md" in proc.stderr
