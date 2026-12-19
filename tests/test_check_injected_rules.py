"""check_injected_rules.py: hook が差し込む runbook の節が、単体で読めるか（#250）。

テストは一時ディレクトリに作った runbook でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_injected_rules.py"
HEADING = "hook が差し込む最低限"


def run(tmp_path: Path, section_body: str) -> subprocess.CompletedProcess[str]:
    runbook = tmp_path / "runbook.md"
    runbook.write_text(f"### {HEADING}\n\n{section_body}\n\n### 1. 次の節\n手順 9 を見る。→ [x](#y)\n", encoding="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), "--runbook", str(runbook)], capture_output=True, text=True, check=False)


def test_fails_on_a_step_number_reference(tmp_path: Path) -> None:
    proc = run(tmp_path, "1. 閉じる（→ 手順 9）。")
    assert proc.returncode == 1
    assert "手順" in proc.stderr


def test_fails_on_an_arrow_link_and_a_markdown_link(tmp_path: Path) -> None:
    proc = run(tmp_path, "1. 閉じる（→ [ラウンドの閉じ方](#a)）。\n2. [x](./y.md) を見る。")
    assert proc.returncode == 1
    assert proc.stderr.count("単体で読めない参照") >= 2


def test_a_flow_of_arrows_between_actions_is_not_a_reference(tmp_path: Path) -> None:
    proc = run(tmp_path, "1. 4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じる。")
    assert proc.returncode == 0, proc.stderr


def test_references_outside_the_section_are_not_read(tmp_path: Path) -> None:
    assert run(tmp_path, "1. 返信の先頭に `[修正]` を付ける。").returncode == 0


def test_exits_3_when_the_runbook_has_no_such_section(tmp_path: Path) -> None:
    runbook = tmp_path / "runbook.md"
    runbook.write_text("### 別の節\n本文\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--runbook", str(runbook)], capture_output=True, text=True, check=False)
    assert proc.returncode == 3


def test_the_real_runbook_section_has_no_relative_reference() -> None:
    runbook = REPO_ROOT / "plugins" / "dev-workflow" / "skills" / "review-dialogue" / "runbook.md"
    proc = subprocess.run([sys.executable, str(SCRIPT), "--runbook", str(runbook)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
