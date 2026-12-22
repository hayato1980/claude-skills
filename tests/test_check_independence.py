"""文書の 3 つの検査が、別の検査を部品にせず動くか。

検査 1 本と、検査でない module だけを一時ディレクトリに写して実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from gitrepo import commit, git, write


@pytest.mark.parametrize(
    ("check", "extra_args"),
    [
        ("check_link_anchors.py", []),
        ("check_orphaned_links.py", ["--base", "HEAD"]),
        ("check_absolute_paths.py", []),
    ],
)
def test_a_document_check_runs_without_the_other_checks(tmp_path: Path, check: str, extra_args: list[str]) -> None:
    copy = tmp_path / "copy"
    shutil.copytree(REPO_ROOT / "scripts" / "ci", copy / "scripts" / "ci", ignore=shutil.ignore_patterns("check_*", "__pycache__"))
    shutil.copy(REPO_ROOT / "scripts" / "ci" / check, copy / "scripts" / "ci" / check)
    shutil.copytree(REPO_ROOT / "plugins" / "dev-workflow" / "scripts", copy / "plugins" / "dev-workflow" / "scripts")
    target = tmp_path / "target"
    git(tmp_path, "init", "-q", str(target))
    write(target, "docs/a.md", "# a\n")
    commit(target, "a")

    proc = subprocess.run(
        [sys.executable, str(copy / "scripts" / "ci" / check), "--root", str(target), *extra_args],
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
