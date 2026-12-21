"""check_runbook_duplicate_headings.py: runbook に同名の見出しが無いか。

テストは一時ディレクトリに作った文書でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import PLUGIN, REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_runbook_duplicate_headings.py"


def run(runbook: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--runbook", str(runbook)], capture_output=True, text=True, check=False)


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "runbook.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_passes_when_every_heading_is_unique(tmp_path: Path) -> None:
    proc = run(write(tmp_path, "## 手順\n\n### 1. 一つ目\n本文\n\n### 2. 二つ目\n本文\n"))
    assert proc.returncode == 0, proc.stderr


def test_fails_on_two_headings_with_the_same_text_and_names_it(tmp_path: Path) -> None:
    proc = run(write(tmp_path, "## 手順\n\n### 1. 一つ目\n本文\n\n## 別\n\n### 1. 一つ目\n本文\n"))
    assert proc.returncode == 1
    assert "1. 一つ目" in proc.stderr


def test_a_heading_like_line_in_a_fence_is_not_a_duplicate(tmp_path: Path) -> None:
    assert run(write(tmp_path, "## A\n```\n## A\n```\n")).returncode == 0


def test_exits_3_when_the_runbook_cannot_be_read(tmp_path: Path) -> None:
    assert run(tmp_path / "無い.md").returncode == 3


def test_the_real_review_dialogue_runbook_passes() -> None:
    proc = run(PLUGIN / "skills" / "review-dialogue" / "runbook.md")
    assert proc.returncode == 0, proc.stderr
