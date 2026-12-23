"""ruff の設定（ruff.toml）が、対象の Python より新しい構文を落とすこと。リポ全体の検査は check_all.sh の `ruff check .` が流す。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from conftest import REPO_ROOT


def test_ruff_rejects_syntax_newer_than_the_supported_python(tmp_path: Path) -> None:
    # 3.12 以降でしか通らない構文（PEP 701: f-string の引用符の入れ子）。
    shutil.copy(REPO_ROOT / "ruff.toml", tmp_path / "ruff.toml")
    (tmp_path / "nest.py").write_text('x = 1\nprint(f"{"a" if x else "b"}")\n', encoding="utf-8")
    result = subprocess.run(["ruff", "check", "."], cwd=tmp_path, capture_output=True, text=True, check=False)
    output = result.stdout + result.stderr
    # rc 1 = 違反あり（設定が壊れた rc 2 と区別する）。理由が構文の版であることまで見る。
    assert result.returncode == 1, output
    assert "invalid-syntax" in output, output
