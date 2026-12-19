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


def run_uncalled(tmp_path: Path, runbook: str, *callers: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "runbook.md").write_text(runbook, encoding="utf-8")
    args = [sys.executable, str(SCRIPT), "--runbook", str(tmp_path / "runbook.md")]
    for n, text in enumerate(callers):
        (tmp_path / f"caller{n}.md").write_text(text, encoding="utf-8")
        args += ["--reached-by", str(tmp_path / f"caller{n}.md")]
    return subprocess.run(args, capture_output=True, text=True, check=False)


def call(heading: str) -> str:
    return f'`<根>/scripts/runbook_section.py <base>/runbook.md "{heading}"`\n'


def test_passes_when_every_numbered_section_is_called_by_one_of_the_callers(tmp_path: Path) -> None:
    proc = run_uncalled(tmp_path, RUNBOOK, call("1. 一つ目"), call("2. 二つ目"))
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_numbered_section_no_caller_calls(tmp_path: Path) -> None:
    proc = run_uncalled(tmp_path, RUNBOOK, call("1. 一つ目"))
    assert proc.returncode == 1
    assert "2. 二つ目" in proc.stderr and "1. 一つ目" not in proc.stderr


def test_a_call_to_the_parent_section_reaches_its_subsections(tmp_path: Path) -> None:
    runbook = "## 親\n\n本文\n\n### 1. 子\n本文\n\n#### 1-1. 孫\n本文\n"
    assert run_uncalled(tmp_path, runbook, call("親")).returncode == 0


def test_a_numbered_section_that_only_points_elsewhere_need_not_be_called(tmp_path: Path) -> None:
    runbook = "### 1. 本体\n本文\n\n### 2. 閉じる\n\n→ [本体](#1-本体)\n"
    assert run_uncalled(tmp_path, runbook, call("1. 本体")).returncode == 0


def test_sections_without_a_step_number_need_not_be_called(tmp_path: Path) -> None:
    runbook = "## 役割\n\n本文\n\n### 1. 手順\n本文\n"
    assert run_uncalled(tmp_path, runbook, call("1. 手順")).returncode == 0


def test_the_real_runbook_has_no_uncalled_numbered_section() -> None:
    skills = REPO_ROOT / "plugins" / "dev-workflow" / "skills"
    proc = subprocess.run(
        [
            sys.executable, str(SCRIPT), "--runbook", str(skills / "review-dialogue" / "runbook.md"),
            "--reached-by", str(skills / "review-dialogue" / "SKILL.md"),
            "--reached-by", str(skills / "create-ccw-session" / "child-review-dispatch.md"),
            "--reached-by", str(skills / "review-dialogue" / "runbook.md"),
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
