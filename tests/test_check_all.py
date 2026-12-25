"""scripts/ci/check_all.sh: CI と手元の push 前確認が同じ 1 本を流す。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from conftest import REPO_ROOT, check_all_env

from runbook_section import read_section

CHECK_ALL = REPO_ROOT / "scripts" / "ci" / "check_all.sh"
TOOLS = ("python", "ruff", "shellcheck", "git", "npx")


def fake_tools(tmp_path: Path, failing: tuple[str, ...] = ()) -> tuple[dict[str, str], Path]:
    """呼び出しを log に 1 行ずつ記録する偽ツールを PATH の先頭に置く。failing のツールは終了コード 1。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    for name in TOOLS:
        # git は禁止語の `git grep` だけに使う。ヒット無しが終了コード 1 なので、成功と失敗が逆になる。
        inverted = name == "git"
        code = int((name in failing) != inverted)
        tool = bin_dir / name
        tool.write_text(f'#!/bin/sh\necho "{name} $* [GITHUB_TOKEN=${{GITHUB_TOKEN:-}}]" >> "{log}"\nexit {code}\n', encoding="utf-8")
        tool.chmod(0o755)
    env = check_all_env(bin_dir)
    return env, log


def run_check_all(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(CHECK_ALL)], cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False)


def run_check_all_merged(env: dict[str, str]) -> tuple[int, list[str]]:
    """端末で読むのと同じく、標準エラーを標準出力へまとめた終了コードと出力の行。"""
    result = subprocess.run(["bash", str(CHECK_ALL)], cwd=REPO_ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False)
    return result.returncode, result.stdout.splitlines()


def test_runs_every_check_and_passes_when_all_pass(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    result = run_check_all(env)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = log.read_text(encoding="utf-8")
    for expected in ("shellcheck ", "ruff check .", "pytest tests -q", "check_absolute_paths.py", "plugin validate ."):
        assert expected in calls, expected


PASSED_LINE = "すべての検査に通りました"


def test_the_last_line_says_the_run_passed(tmp_path: Path) -> None:
    env, _ = fake_tools(tmp_path)
    code, lines = run_check_all_merged(env)
    assert code == 0, lines
    assert lines[-1] == PASSED_LINE


def test_a_failed_run_ends_with_the_failed_names_and_never_says_it_passed(tmp_path: Path) -> None:
    env, _ = fake_tools(tmp_path, failing=("ruff",))
    code, lines = run_check_all_merged(env)
    assert code == 1
    assert lines[-1] == "失敗した検査: ruff"
    assert PASSED_LINE not in lines


def test_a_failing_check_does_not_hide_the_later_ones_and_the_exit_code_is_nonzero(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path, failing=("ruff",))
    result = run_check_all(env)
    assert result.returncode != 0
    calls = log.read_text(encoding="utf-8")
    assert "ruff check ." in calls and "plugin validate ." in calls, "失敗のあとの検査も流す"


def test_a_private_name_hit_fails_the_run(tmp_path: Path) -> None:
    env, _ = fake_tools(tmp_path, failing=("git",))
    assert run_check_all(env).returncode != 0


def test_the_runbook_check_is_given_the_plugin_root_and_no_list_of_callers(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all(env)
    lines = [line for line in log.read_text(encoding="utf-8").splitlines() if "check_runbook.py" in line]
    assert lines == ["python scripts/ci/check_runbook.py --plugin-root plugins/dev-workflow [GITHUB_TOKEN=]"]


def test_history_check_is_skipped_on_request_and_otherwise_diffs_against_the_given_base(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all({**env, "CHECK_HISTORY_BASE": "skip"})
    assert "check_history_in_added_lines.py" not in log.read_text(encoding="utf-8")
    log.unlink()
    run_check_all({**env, "CHECK_HISTORY_BASE": "origin/develop"})
    assert "check_history_in_added_lines.py --root . --base origin/develop" in log.read_text(encoding="utf-8")


def test_test_file_reads_check_follows_the_history_checks_base(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all({**env, "CHECK_HISTORY_BASE": "skip"})
    assert "check_test_file_reads.py" not in log.read_text(encoding="utf-8")
    log.unlink()
    run_check_all({**env, "CHECK_HISTORY_BASE": "origin/develop"})
    assert "check_test_file_reads.py --root . --base origin/develop" in log.read_text(encoding="utf-8")


def test_orphaned_links_check_follows_the_history_checks_base(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all({**env, "CHECK_HISTORY_BASE": "skip"})
    assert "check_orphaned_links.py" not in log.read_text(encoding="utf-8")
    log.unlink()
    run_check_all({**env, "CHECK_HISTORY_BASE": "origin/develop"})
    assert "check_orphaned_links.py --root . --base origin/develop" in log.read_text(encoding="utf-8")


def test_diff_base_name_is_taken_from_check_diff_base_and_the_old_name_still_works(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all({**env, "CHECK_DIFF_BASE": "origin/develop", "CHECK_HISTORY_BASE": "origin/old"})
    calls = log.read_text(encoding="utf-8")
    assert "check_test_file_reads.py --root . --base origin/develop" in calls
    assert "check_history_in_added_lines.py --root . --base origin/develop" in calls
    log.unlink()
    run_check_all({**env, "CHECK_DIFF_BASE": "skip"})
    assert "check_test_file_reads.py" not in log.read_text(encoding="utf-8")


def test_decision_numbers_check_gets_the_pr_number_when_given(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all({**env, "CHECK_PR_NUMBER": "42"})
    assert "check_decision_numbers.py --root . --pr 42" in log.read_text(encoding="utf-8")


def test_github_token_reaches_only_the_checks_that_read_github(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    run_check_all({**env, "CHECK_GITHUB_TOKEN": "secret"})
    carrying = [line.split()[1] for line in log.read_text(encoding="utf-8").splitlines() if "GITHUB_TOKEN=secret" in line]
    assert carrying == ["scripts/ci/check_decision_numbers.py", "scripts/ci/check_context_budget.py"], carrying


def test_context_budget_check_gets_the_base_and_the_pr_number(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)

    def budget_calls(extra: dict[str, str]) -> list[str]:
        log.unlink(missing_ok=True)
        run_check_all({**env, **extra})
        return [line for line in log.read_text(encoding="utf-8").splitlines() if "check_context_budget.py" in line]

    assert budget_calls({"CHECK_DIFF_BASE": "origin/develop", "CHECK_PR_NUMBER": "42"}) == [
        "python scripts/ci/check_context_budget.py check --root . --base origin/develop --pr 42 [GITHUB_TOKEN=]"
    ]
    assert budget_calls({"CHECK_DIFF_BASE": "origin/develop"}) == [
        "python scripts/ci/check_context_budget.py check --root . --base origin/develop [GITHUB_TOKEN=]"
    ]
    # main への push（skip）でも、合計は HEAD の予算と比べる。
    assert budget_calls({"CHECK_DIFF_BASE": "skip", "CHECK_PR_NUMBER": ""}) == [
        "python scripts/ci/check_context_budget.py check --root . --base HEAD [GITHUB_TOKEN=]"
    ]


def test_the_budget_check_reads_github_with_the_token_given_to_the_checks(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    (tmp_path / "bin" / "python").write_text(f'#!/bin/sh\necho "$1 [$GH_TOKEN,$GITHUB_TOKEN]" >> "{log}"\n', encoding="utf-8")
    run_check_all({**env, "GH_TOKEN": "session", "CHECK_GITHUB_TOKEN": "given"})
    lines = log.read_text(encoding="utf-8").splitlines()
    assert "scripts/ci/check_context_budget.py [given,given]" in lines, lines
    assert "scripts/ci/check_history_in_added_lines.py [session,]" in lines, "ほかの検査には渡さない"


# --- 呼ぶ側と一覧の網羅 ---


def test_push_section_runs_check_all() -> None:
    section = read_section(REPO_ROOT / "docs" / "agents" / "review-dialogue.md", "push 前に流すコマンド")
    assert "bash scripts/ci/check_all.sh" in section, "利用側との契約の見出しが無い、または本文が check_all.sh を呼んでいない"


def test_ci_test_job_runs_check_all_and_does_not_carry_a_copy_of_the_list() -> None:
    import yaml

    workflow = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    runs = [step["run"] for step in workflow["jobs"]["test"]["steps"] if "run" in step]
    assert any("scripts/ci/check_all.sh" in run for run in runs)
    for run in runs:
        assert "check_" not in run.replace("check_all.sh", ""), f"検査を ci.yml に直書きしない: {run}"
        assert "pytest tests" not in run and "ruff check" not in run


# 利用側リポの CI が action 経由で呼ぶ検査。このリポでは別の形で流している。
CALLED_ELSEWHERE = {
    "check_agent_headings.py": "check_heading_references.py が読み込んで呼ぶ",
    "check_relays.py": "このリポの写しは gen.py --check と tests/test_relays.py が見る",
}


def test_every_check_script_is_called_by_check_all(tmp_path: Path) -> None:
    env, log = fake_tools(tmp_path)
    assert run_check_all(env).returncode == 0
    calls = log.read_text(encoding="utf-8")
    scripts = [*(REPO_ROOT / "scripts" / "ci").glob("check_*.py"), *(REPO_ROOT / ".github" / "actions").glob("*/check_*.py")]
    assert scripts
    missing = [p.name for p in scripts if p.name not in calls and p.name not in CALLED_ELSEWHERE]
    assert not missing, f"check_all.sh が流さない検査: {missing}"
