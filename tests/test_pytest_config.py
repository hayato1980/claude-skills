"""リポ直下の pytest 設定: テストが `sys.path` を触らずにスクリプトの module を import できる。

設定の中身は読まず、その設定で pytest を走らせて結果を見る（判断 0006・0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT


def run_pytest(test_file: Path) -> subprocess.CompletedProcess[str]:
    """リポの設定（`-c`）で、tests/ の外に置いた 1 テストを走らせる。"""
    cmd = [sys.executable, "-m", "pytest", "-c", str(REPO_ROOT / "pytest.ini"), "-p", "no:cacheprovider", "-q", str(test_file)]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=test_file.parent)


def test_script_modules_import_without_touching_sys_path(tmp_path: Path) -> None:
    test_file = tmp_path / "test_import.py"
    test_file.write_text("def test_imports() -> None:\n    import session_closeout.__main__\n", encoding="utf-8")
    proc = run_pytest(test_file)
    assert proc.returncode == 0, proc.stdout + proc.stderr
