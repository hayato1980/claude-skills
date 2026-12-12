"""Python の静的検査。リポ全体で ruff が通ること（未使用 import・未使用変数・効かない noqa）。"""

from __future__ import annotations

import shutil
from pathlib import Path

from conftest import REPO_ROOT
from ruff_runner import run_ruff


def test_ruff_passes_on_the_whole_repository() -> None:
    result = run_ruff(cwd=REPO_ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_ruff_rejects_syntax_newer_than_the_supported_python(tmp_path: Path) -> None:
    # 3.12 以降でしか通らない構文（PEP 701: f-string の引用符の入れ子）。
    shutil.copy(REPO_ROOT / "ruff.toml", tmp_path / "ruff.toml")
    (tmp_path / "nest.py").write_text('x = 1\nprint(f"{"a" if x else "b"}")\n', encoding="utf-8")
    result = run_ruff(cwd=tmp_path)
    output = result.stdout + result.stderr
    # rc 1 = 違反あり（設定が壊れた rc 2 と区別する）。理由が構文の版であることまで見る。
    assert result.returncode == 1, output
    assert "invalid-syntax" in output, output
