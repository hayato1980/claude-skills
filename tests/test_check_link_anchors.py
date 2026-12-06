"""check_link_anchors.py: 文書の相対リンクとその見出しアンカーが切れていないか。

テストは一時ディレクトリに作った文書でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_link_anchors.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True, check=False)


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_passes_when_every_link_and_anchor_resolves(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "# 題\n\n## 呼び出し例\n\n[同じ階層](b.md#呼び出し例) [ファイル内](#呼び出し例) [./付き](./b.md#呼び出し例)\n")
    write(tmp_path, "docs/b.md", "## 呼び出し例\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_broken_anchor_in_a_link_without_dot_slash(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](b.md#無い見出し)\n")
    write(tmp_path, "docs/b.md", "## 有る見出し\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/a.md" in proc.stderr and "無い見出し" in proc.stderr


def test_fails_on_a_broken_in_file_anchor(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "## 有る見出し\n\n[x](#無い見出し)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/a.md" in proc.stderr and "無い見出し" in proc.stderr


def test_fails_on_a_link_to_a_missing_file_even_without_an_anchor(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](無いファイル.md) [y](./も無い.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "無いファイル.md" in proc.stderr and "も無い.md" in proc.stderr


def test_ignores_external_links_and_non_markdown_targets(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[w](https://example.com/x#y) [m](mailto:a@b.c) [s](run.sh) [t](run.sh#L3)\n")
    write(tmp_path, "docs/run.sh", "echo\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_passes_on_this_repository() -> None:
    proc = run(REPO_ROOT)
    assert proc.returncode == 0, proc.stderr
