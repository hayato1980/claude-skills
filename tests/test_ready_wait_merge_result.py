"""ready_wait_merge.sh の結果語彙: stdout の最後の `result:` 行・終了コード・PUT merge の回数を一緒に確かめる。

GitHub には触れない: READY_MERGE_GH_API を tests/fake_github.py の偽サーバへ向ける。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from conftest import SCRIPTS
from fake_github import PROXY_BLOCK, FakeGitHub, run, serve

SCRIPT = SCRIPTS / "ready_wait_merge.sh"
GATE_DOC = "## CI で止めるジョブ\n\n- `gate`\n"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    (path / "docs" / "agents").mkdir(parents=True)
    git(tmp_path, "init", "-q", str(path))
    git(path, "remote", "add", "origin", "https://github.com/acme/widgets.git")
    (path / "docs" / "agents" / "pr-merge-gate.md").write_text(GATE_DOC, encoding="utf-8")
    return path


def execute(repo: Path, api: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    full_env = {**os.environ, "GH_TOKEN": "t", "READY_MERGE_REPO_ROOT": str(repo), "READY_MERGE_GH_API": api, **env}
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, check=False, env=full_env, timeout=60)


def last_result(proc: subprocess.CompletedProcess[str]) -> str | None:
    lines = [line for line in proc.stdout.splitlines() if line.startswith("result:")]
    return lines[-1] if lines else None


class TestMerge:
    def test_green_ci_merges_and_reports_merged(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = execute(repo, api, "7")
        assert (last_result(proc), proc.returncode, github.merge_calls) == ("result: merged", 0, 1)
        assert proc.stdout.splitlines()[-1] == "result: merged"


def outcome(proc: subprocess.CompletedProcess[str], github: FakeGitHub) -> tuple[str | None, int, int]:
    """全ケースで一緒に確かめる 3 つ: 最後の result: 行・終了コード・PUT merge の回数。"""
    return last_result(proc), proc.returncode, github.merge_calls


DRAFT_RUNS = [[], [run(5)]]  # 最初の GET は ready 化前の baseline（run 無し）、以後は成功 run


class TestReadyForReview:
    def test_graphql_blocked_by_the_agent_proxy_falls_back_to_the_shim(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(403, PROXY_BLOCK))
        with serve(github) as api:
            proc = execute(repo, api, "7")
        assert outcome(proc, github) == ("result: merged", 0, 1)
        assert github.shim_calls == 1

    def test_graphql_403_without_the_proxy_message_is_not_retried_on_the_shim(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(403, {"message": "Forbidden"}))
        with serve(github) as api:
            proc = execute(repo, api, "7")
        assert outcome(proc, github) == ("result: ready-failed", 1, 0)
        assert github.shim_calls == 0

    def test_graphql_200_with_errors_is_ready_failed(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(200, {"errors": [{"message": "boom"}]}))
        with serve(github) as api:
            proc = execute(repo, api, "7")
        assert outcome(proc, github) == ("result: ready-failed", 1, 0)

    def test_shim_failure_is_ready_failed(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(403, PROXY_BLOCK), shim=(500, {"message": "x"}))
        with serve(github) as api:
            proc = execute(repo, api, "7")
        assert outcome(proc, github) == ("result: ready-failed", 1, 0)


FAST = {"READY_MERGE_POLL_INTERVAL": "1", "READY_MERGE_TIMEOUT": "2", "READY_MERGE_PRECHECK_DELAY": "0"}


class TestWaitForCi:
    def test_red_ci_does_not_merge(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, "failure")]])
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: ci-red", 1, 0)

    def test_pending_forever_times_out_without_merging(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, None)]])
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: timeout", 1, 0)

    def test_pending_then_success_merges(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, None)], [run(5, "success")]])
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: merged", 0, 1)

    def test_only_a_stale_run_from_before_ready_times_out(self, repo: Path) -> None:
        # 前サイクルの green が残っているだけ（baseline 以下の id）。今回の結果として読まない。
        github = FakeGitHub(draft=True, check_runs=[[run(5, "success")]])
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: timeout", 1, 0)

    def test_ready_pr_without_a_run_for_its_head_is_no_ci_run(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[]])
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: no-ci-run", 1, 0)

    def test_green_with_no_merge_stops_without_merging(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = execute(repo, api, "--no-merge", "7", **FAST)
        assert outcome(proc, github) == ("result: green-no-merge", 0, 0)

    @pytest.mark.parametrize("name", ["READY_MERGE_POLL_INTERVAL", "READY_MERGE_TIMEOUT", "READY_MERGE_PRECHECK_DELAY"])
    @pytest.mark.parametrize("value", ["abc", "-1", "1.5", ""])
    def test_a_time_setting_that_is_not_a_non_negative_integer_is_config_error(self, repo: Path, name: str, value: str) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = execute(repo, api, "7", **{**FAST, name: value})
        assert outcome(proc, github) == ("result: config-error", 1, 0)
        assert github.requests == []


class TestMergeResponse:
    def test_409_is_head_moved_and_the_payload_pins_the_judged_head(self, repo: Path) -> None:
        github = FakeGitHub(head_sha="deadbeef", merge=(409, {"message": "Head branch was modified"}))
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: head-moved", 1, 1)
        assert github.merge_bodies == [{"merge_method": "squash", "sha": "deadbeef"}]

    def test_405_is_merge_conflict(self, repo: Path) -> None:
        github = FakeGitHub(merge=(405, {"message": "Pull Request is not mergeable"}))
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: merge-conflict", 1, 1)

    def test_500_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub(merge=(500, {"message": "boom"}))
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 1)


class TestPrState:
    @pytest.mark.parametrize(
        ("state", "merged", "expected"),
        [("open", True, "result: already-merged"), ("closed", False, "result: pr-closed")],
    )
    def test_a_finished_pr_is_not_touched(self, repo: Path, state: str, merged: bool, expected: str) -> None:
        github = FakeGitHub(pr_state=state, pr_merged=merged)
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == (expected, 1, 0)

    def test_unknown_pr_is_pr_not_found(self, repo: Path) -> None:
        github = FakeGitHub(pr=8)
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: pr-not-found", 1, 0)

    def test_closed_port_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            pass  # サーバを止めたあとの URL = 閉じたポート
        proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)


class TestUsage:
    @pytest.mark.parametrize(
        "args",
        [("--bogus", "7"), ("7", "8"), ("abc",), ("--skip-local-gate",), ("--skip-local-gate", "  ", "7"), ("--skip-local-gate", "--no-merge", "7")],
    )
    def test_bad_arguments_are_usage_error_with_no_request(self, repo: Path, args: tuple[str, ...]) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = execute(repo, api, *args, **FAST)
        assert outcome(proc, github) == ("result: usage-error", 1, 0)
        assert github.requests == []

    def test_usage_error_is_not_hidden_by_a_broken_repo_setting(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = execute(repo, api, "--bogus", READY_MERGE_REPO_ROOT="/nonexistent")
        assert last_result(proc) == "result: usage-error"

    def test_missing_gate_config_is_config_error(self, repo: Path) -> None:
        (repo / "docs" / "agents" / "pr-merge-gate.md").unlink()
        github = FakeGitHub()
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: config-error", 1, 0)
        assert github.requests == []


class TestPostMerge:
    POST_MERGE_DOC = GATE_DOC + "\n## マージ後に main で流すコマンド\n\n- `{command}`\n"

    def merged_with(self, repo: Path, command: str, merge_sha: str) -> tuple[subprocess.CompletedProcess[str], FakeGitHub]:
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text(self.POST_MERGE_DOC.format(command=command), encoding="utf-8")
        github = FakeGitHub(merge=(200, {"merged": True, "sha": merge_sha}))
        with serve(github) as api:
            return execute(repo, api, "7", READY_MERGE_GIT_REMOTE=str(repo), **FAST), github

    def test_red_command_on_main_is_merged_post_merge_red_with_exit_0(self, repo: Path) -> None:
        git(repo, "-c", "user.name=t", "-c", "user.email=t@e.x", "commit", "-q", "--allow-empty", "-m", "base")
        sha = git(repo, "rev-parse", "HEAD")
        proc, github = self.merged_with(repo, "false", sha)
        assert outcome(proc, github) == ("result: merged-post-merge-red", 0, 1)

    def test_a_check_that_could_not_run_is_merged_post_merge_unverified_with_exit_0(self, repo: Path) -> None:
        proc, github = self.merged_with(repo, "true", "")  # 応答にマージのコミット SHA が無い
        assert outcome(proc, github) == ("result: merged-post-merge-unverified", 0, 1)

    def test_green_command_stays_merged(self, repo: Path) -> None:
        git(repo, "-c", "user.name=t", "-c", "user.email=t@e.x", "commit", "-q", "--allow-empty", "-m", "base")
        sha = git(repo, "rev-parse", "HEAD")
        proc, github = self.merged_with(repo, "true", sha)
        assert outcome(proc, github) == ("result: merged", 0, 1)


class TestLocalGate:
    def draft_with_gate(self, repo: Path, command: str) -> FakeGitHub:
        doc = GATE_DOC + f"\n## ready 前に実行するコマンド\n\n- `{command}`\n"
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text(doc, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@e.x", "commit", "-q", "-m", "doc")
        return FakeGitHub(draft=True, check_runs=DRAFT_RUNS, head_sha=git(repo, "rev-parse", "HEAD"))

    def test_failing_command_is_local_gate_failed_and_never_readies(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "false")
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: local-gate-failed", 1, 0)
        assert github.calls("POST", "/graphql") == []

    def test_head_that_differs_from_the_pr_is_local_head_mismatch(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "true")
        github.head_sha = "0" * 40
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: local-head-mismatch", 1, 0)

    def test_uncommitted_change_is_local_dirty(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "true")
        (repo / "scratch.txt").write_text("x")
        with serve(github) as api:
            proc = execute(repo, api, "7", **FAST)
        assert outcome(proc, github) == ("result: local-dirty", 1, 0)

    def test_unpostable_skip_reason_is_skip_comment_failed(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "true")  # 偽サーバは comments を知らず 404 を返す
        with serve(github) as api:
            proc = execute(repo, api, "--skip-local-gate", "別 PR で検査済み", "7", **FAST)
        assert outcome(proc, github) == ("result: skip-comment-failed", 1, 0)
