"""check_absolute_paths.py: docs/・plugins/ の Markdown に環境依存の絶対パスが無いか。

テストは一時ディレクトリに作った文書でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_absolute_paths.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True, check=False)


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_fails_on_a_home_user_path_in_docs(tmp_path: Path) -> None:
    write(tmp_path, "docs/research/note.md", "調べた場所は /home/user/claude-skills/x.py だった。\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/research/note.md" in proc.stderr and "/home/user/claude-skills/x.py" in proc.stderr


def test_fails_on_a_root_path_in_plugins(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/skills/s/SKILL.md", "読む: `/root/.claude/plugins/a.md`\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "plugins/p/skills/s/SKILL.md" in proc.stderr


def test_passes_on_relative_paths_and_other_absolute_paths(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "相対 `docs/x.md`、`../b.md`、`/usr/bin/env`、https://example.com/home/user\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_ignores_absolute_paths_inside_fenced_code_blocks(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "```bash\ncd /home/user/work\nls /root/x\n```\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_ignores_files_outside_docs_and_plugins(tmp_path: Path) -> None:
    write(tmp_path, "notes/a.md", "/home/user/x\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_exits_3_when_root_is_missing(tmp_path: Path) -> None:
    proc = run(tmp_path / "無い")
    assert proc.returncode == 3


def test_fails_on_a_path_written_right_after_japanese_text(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "場所は/home/user/x だ。\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "/home/user/x" in proc.stderr


def test_exits_3_when_a_markdown_file_is_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "docs" / "a.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\x00bad")
    proc = run(tmp_path)
    assert proc.returncode == 3
    assert "読めません" in proc.stderr
