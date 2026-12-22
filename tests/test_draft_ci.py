"""check_draft_ci.py: 利用側リポの CI が draft の PR で回らない構成になっているか。

共有スキル（ready_wait_merge.sh・review-dialogue）は、push では CI が走らず、draft → ready の遷移で走る構成を前提にする。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "check_draft_ci.py"

GUARD = "${{ github.event_name != 'pull_request' || !github.event.pull_request.draft }}"


def run(root: Path, ignore: str = "") -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), "--root", str(root), "--ignore-list", ignore]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def workflow(root: Path, name: str, body: str) -> None:
    path = root / ".github" / "workflows" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


GOOD = f"""
on:
  pull_request:
    types: [ready_for_review, opened]
  workflow_dispatch:
jobs:
  gate:
    if: {GUARD}
    runs-on: ubuntu-latest
    steps: [{{run: "true"}}]
  convert-to-draft:
    needs: [gate]
    if: ${{{{ failure() && github.event_name == 'pull_request' }}}}
    runs-on: ubuntu-latest
    steps: [{{run: "true"}}]
"""


def test_the_shape_the_skills_assume_passes(tmp_path: Path) -> None:
    workflow(tmp_path, "lint.yml", GOOD)
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_this_repository_passes_its_own_check() -> None:
    # ラベルを控えるワークフローは draft の PR でも動く（check_all.sh も同じものを外す）。
    proc = run(REPO_ROOT, ignore=".github/workflows/record-budget-raise.yml")
    assert proc.returncode == 0, proc.stderr


def test_no_workflows_directory_passes(tmp_path: Path) -> None:
    assert run(tmp_path).returncode == 0


def test_workflows_not_started_by_pull_requests_are_not_checked(tmp_path: Path) -> None:
    workflow(tmp_path, "cron.yaml", "on:\n  schedule:\n    - cron: '0 0 * * *'\njobs:\n  a:\n    runs-on: x\n    steps: []\n")
    workflow(tmp_path, "main.yml", "on:\n  push:\n    branches: [main]\njobs:\n  a:\n    runs-on: x\n    steps: []\n")
    assert run(tmp_path).returncode == 0


def test_synchronize_is_rejected(tmp_path: Path) -> None:
    workflow(tmp_path, "ci.yml", GOOD.replace("[ready_for_review, opened]", "[ready_for_review, opened, synchronize]"))
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert ".github/workflows/ci.yml" in proc.stderr and "synchronize" in proc.stderr


def test_omitted_types_mean_synchronize(tmp_path: Path) -> None:
    """types を省略すると GitHub は opened / synchronize / reopened で起動する。"""
    for body in (
        GOOD.replace("    types: [ready_for_review, opened]\n", ""),
        GOOD.replace("  pull_request:\n    types: [ready_for_review, opened]\n", "  pull_request:\n"),
        GOOD.replace("on:\n  pull_request:\n    types: [ready_for_review, opened]\n  workflow_dispatch:\n", "on: pull_request\n"),
        GOOD.replace("on:\n  pull_request:\n    types: [ready_for_review, opened]\n  workflow_dispatch:\n", "on: [pull_request, push]\n"),
    ):
        workflow(tmp_path, "ci.yml", body)
        proc = run(tmp_path)
        assert proc.returncode == 1, body
        assert "synchronize" in proc.stderr


def test_ready_for_review_is_required(tmp_path: Path) -> None:
    """無いと draft → ready で CI が走らず、ready_wait_merge.sh は待ち続ける。"""
    workflow(tmp_path, "ci.yml", GOOD.replace("[ready_for_review, opened]", "[opened]"))
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "ready_for_review" in proc.stderr


def test_pull_request_target_is_checked_too(tmp_path: Path) -> None:
    workflow(tmp_path, "ci.yml", GOOD.replace("  pull_request:\n", "  pull_request_target:\n").replace(GUARD, "true"))
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "`gate`" in proc.stderr


def test_a_job_without_a_draft_guard_is_named(tmp_path: Path) -> None:
    workflow(tmp_path, "ci.yml", GOOD.replace(f"    if: {GUARD}\n", ""))
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "`gate`" in proc.stderr
    assert "`convert-to-draft`" in proc.stderr, "ガードの無いジョブにぶら下がるジョブも draft で動く"


def test_an_inverted_guard_does_not_count(tmp_path: Path) -> None:
    workflow(tmp_path, "ci.yml", GOOD.replace(GUARD, "${{ github.event.pull_request.draft }}"))
    assert run(tmp_path).returncode == 1


def test_equivalent_guard_spellings_count(tmp_path: Path) -> None:
    for guard in ("${{ github.event.pull_request.draft == false }}", "github.event.pull_request.draft == false", "'!github.event.pull_request.draft'"):
        workflow(tmp_path, "ci.yml", GOOD.replace(GUARD, guard))
        proc = run(tmp_path)
        assert proc.returncode == 0, (guard, proc.stderr)


def test_a_dependent_job_that_runs_after_skips_is_not_covered_by_its_needs(tmp_path: Path) -> None:
    """always() / !cancelled() は、依存先が draft で飛んでも走る。"""
    for cond in ("always()", "!cancelled()", "always() && github.event_name == 'pull_request'"):
        workflow(tmp_path, "ci.yml", GOOD.replace("failure() && github.event_name == 'pull_request'", cond))
        proc = run(tmp_path)
        assert proc.returncode == 1, cond
        assert "`convert-to-draft`" in proc.stderr and "`gate`" not in proc.stderr


def test_status_functions_that_are_false_after_a_skipped_dependency_are_covered(tmp_path: Path) -> None:
    """依存先が skipped なら success() も failure() も偽（failure() は実走で確認済み）。"""
    for cond in ("success() || failure()", "failure()", "success()", "github.event_name == 'pull_request'"):
        workflow(tmp_path, "ci.yml", GOOD.replace("failure() && github.event_name == 'pull_request'", cond))
        proc = run(tmp_path)
        assert proc.returncode == 0, (cond, proc.stderr)


def test_a_guard_disabled_by_or_does_not_count(tmp_path: Path) -> None:
    """`'true'` との比較は GitHub では数値比較になり（true → 1、'true' → NaN）、draft を除けない。"""
    for guard in (
        "${{ !github.event.pull_request.draft || true }}",
        "${{ github.event_name == 'pull_request' || !github.event.pull_request.draft }}",
        "${{ github.event.pull_request.draft != 'true' }}",
    ):
        workflow(tmp_path, "ci.yml", GOOD.replace(GUARD, guard))
        proc = run(tmp_path)
        assert proc.returncode == 1, guard
        assert "`gate`" in proc.stderr


def test_equivalent_guards_written_differently_count(tmp_path: Path) -> None:
    for guard in (
        "${{ !(github.event.pull_request.draft) }}",
        "${{ github.event.pull_request.draft != true }}",
        "${{ github.event_name != 'pull_request' || github.event.pull_request.draft == false && success() }}",
        "${{ github.event_name == 'push' }}",
        "${{ github.event_name != 'pull_request' || github.event.pull_request.draft == false }}",
        "false",
    ):
        workflow(tmp_path, "ci.yml", GOOD.replace(GUARD, guard))
        proc = run(tmp_path)
        assert proc.returncode == 0, (guard, proc.stderr)


def test_a_condition_that_depends_on_unknown_context_fails_safe(tmp_path: Path) -> None:
    """draft で偽と決まらない式は通さない（通すと黙って draft で走る）。"""
    workflow(tmp_path, "ci.yml", GOOD.replace(GUARD, "${{ github.ref == 'refs/heads/main' || inputs.force }}"))
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "決まりません" in proc.stderr


def test_an_unreadable_condition_is_named(tmp_path: Path) -> None:
    workflow(tmp_path, "ci.yml", GOOD.replace(GUARD, "${{ !github.event.pull_request.draft && ( }}"))
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "読めません" in proc.stderr and "`gate`" in proc.stderr


def test_transitive_needs_are_followed(tmp_path: Path) -> None:
    body = GOOD + "  after:\n    needs: convert-to-draft\n    runs-on: x\n    steps: []\n"
    workflow(tmp_path, "ci.yml", body)
    assert run(tmp_path).returncode == 0


def test_ignored_workflows_are_skipped(tmp_path: Path) -> None:
    workflow(tmp_path, "label.yml", "on: pull_request\njobs:\n  a:\n    runs-on: x\n    steps: []\n")
    assert run(tmp_path).returncode == 1
    assert run(tmp_path, ".github/workflows/label.yml").returncode == 0


def test_a_broken_workflow_is_not_passed_silently(tmp_path: Path) -> None:
    workflow(tmp_path, "ci.yml", "on: [\n")
    proc = run(tmp_path)
    assert proc.returncode == 3
    assert "ci.yml" in proc.stderr
