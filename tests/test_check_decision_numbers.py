"""check_decision_numbers.py: docs/decisions/ の番号の重複と、README.md の索引との過不足を検査する。

テストは一時ディレクトリに作った fixture でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_decision_numbers.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True, check=False)


def make_decisions(root: Path, files: list[str], indexed: list[str] | None = None) -> None:
    """files の判断ファイルを作り、indexed（省略時は files 全部）を索引に載せる。"""
    d = root / "docs" / "decisions"
    d.mkdir(parents=True)
    for name in files:
        (d / name).write_text(f"# {name}\n", encoding="utf-8")
    rows = "".join(f"| [{n[:4]}](./{n}) | 題 |\n" for n in (files if indexed is None else indexed))
    (d / "README.md").write_text(f"# 判断の記録\n\n| 番号 | 判断 |\n|---|---|\n{rows}", encoding="utf-8")


def test_passes_when_numbers_are_unique_and_index_matches(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0002-b.md"])
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_naming_the_duplicated_number_and_both_files(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0017-relays-x.md", "0017-reasks-y.md", "0018-z.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0017" in proc.stderr
    assert "0017-relays-x.md" in proc.stderr and "0017-reasks-y.md" in proc.stderr
    assert "0018-z.md" not in proc.stderr


def test_fails_on_a_decision_file_missing_from_the_index(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0002-b.md"], indexed=["0001-a.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0002-b.md" in proc.stderr


def test_fails_on_an_index_row_without_a_file(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"], indexed=["0001-a.md", "0002-gone.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0002-gone.md" in proc.stderr


def test_ignores_files_that_are_not_numbered_decisions(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    (tmp_path / "docs" / "decisions" / "TEMPLATE.md").write_text("# t\n", encoding="utf-8")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_file_listed_twice_in_the_index(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0002-b.md"], indexed=["0001-a.md", "0002-b.md", "0002-b.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0002-b.md" in proc.stderr and "重複" in proc.stderr


def test_exits_3_when_the_decisions_directory_is_missing(tmp_path: Path) -> None:
    proc = run(tmp_path)
    assert proc.returncode == 3


def test_exits_3_when_the_index_is_missing(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    (tmp_path / "docs" / "decisions" / "README.md").unlink()
    proc = run(tmp_path)
    assert proc.returncode == 3
