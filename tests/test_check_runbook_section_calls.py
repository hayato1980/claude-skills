"""check_runbook_section_calls.py: SKILL.md が runbook を節引きで指しているか。

テストは一時ディレクトリに作った文書でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_runbook_section_calls.py"
RUNBOOK = "## 手順\n\n### 1. 一つ目\n本文\n\n### 2. 二つ目\n本文\n"
CALL = '<根>/scripts/runbook_section.py <base>/runbook.md "1. 一つ目"'


def run(tmp_path: Path, skill: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "runbook.md").write_text(RUNBOOK, encoding="utf-8")
    (tmp_path / "SKILL.md").write_text(skill, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--skill", str(tmp_path / "SKILL.md"), "--runbook", str(tmp_path / "runbook.md")],
        capture_output=True, text=True, check=False,
    )


def test_passes_when_each_runbook_link_has_a_call_in_its_paragraph(tmp_path: Path) -> None:
    assert run(tmp_path, f"[r](./runbook.md#a) を引く: `{CALL}`\n\n関係ない段落\n").returncode == 0


def test_a_call_in_a_fence_right_after_the_paragraph_counts(tmp_path: Path) -> None:
    assert run(tmp_path, f"[r](./runbook.md) を引く:\n\n```bash\n{CALL}\n```\n").returncode == 0


def test_a_blank_line_inside_a_longer_fence_does_not_split_the_paragraph(tmp_path: Path) -> None:
    skill = f"[r](./runbook.md) を引く:\n\n````bash\n```\n\n~~~~\n{CALL}\n````\n"
    assert run(tmp_path, skill).returncode == 0


def test_fails_on_a_runbook_link_with_no_call_in_its_paragraph(tmp_path: Path) -> None:
    proc = run(tmp_path, f"[r](./runbook.md) を見る\n\n{CALL}\n")
    assert proc.returncode == 1
    assert "SKILL.md:1" in proc.stderr


def test_fails_on_a_heading_the_runbook_does_not_have(tmp_path: Path) -> None:
    proc = run(tmp_path, '[r](./runbook.md) `<根>/scripts/runbook_section.py <base>/runbook.md "9. 無い"`\n')
    assert proc.returncode == 1
    assert "9. 無い" in proc.stderr


def test_fails_on_a_read_it_through_instruction(tmp_path: Path) -> None:
    for phrase in ("runbook を通して読む", "runbook の 10〜40 行を読む"):
        assert run(tmp_path, f"{phrase}\n").returncode == 1


def test_the_real_review_dialogue_skill_passes() -> None:
    skill_dir = REPO_ROOT / "plugins" / "dev-workflow" / "skills" / "review-dialogue"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--skill", str(skill_dir / "SKILL.md"), "--runbook", str(skill_dir / "runbook.md")],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
