"""ready_wait_merge.sh の結果語彙: stdout の最後の `result:` 行・終了コード・PUT merge の回数を一緒に確かめる。

GitHub には触れない: READY_MERGE_GH_API を tests/fake_github.py の偽サーバへ向ける。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import REMOTE_URL_FORMS, SCRIPTS, UNREADABLE_REMOTE_URLS
from fake_github import DRAFT_RUNS, DROP, GATE_DOC, PROXY_BLOCK, FakeGitHub, issue_event, old_run, run, run_script, serve
from gitrepo import git

def last_result(proc: subprocess.CompletedProcess[str]) -> str | None:
    lines = [line for line in proc.stdout.splitlines() if line.startswith("result:")]
    return lines[-1] if lines else None


class TestMerge:
    def test_green_ci_merges_and_reports_merged(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        assert (last_result(proc), proc.returncode, github.merge_calls) == ("result: merged", 0, 1)
        assert proc.stdout.splitlines()[-1] == "result: merged"


def outcome(proc: subprocess.CompletedProcess[str], github: FakeGitHub) -> tuple[str | None, int, int]:
    """全ケースで一緒に確かめる 3 つ: 最後の result: 行・終了コード・PUT merge の回数。"""
    return last_result(proc), proc.returncode, github.merge_calls


class TestReadyForReview:
    def test_graphql_blocked_by_the_agent_proxy_falls_back_to_the_shim(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(403, PROXY_BLOCK))
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        assert outcome(proc, github) == ("result: merged", 0, 1)
        assert github.shim_calls == 1

    def test_graphql_403_without_the_proxy_message_is_not_retried_on_the_shim(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(403, {"message": "Forbidden"}))
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        assert outcome(proc, github) == ("result: ready-failed", 1, 0)
        assert github.shim_calls == 0

    def test_graphql_200_with_errors_is_ready_failed(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(200, {"errors": [{"message": "boom"}]}))
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        assert outcome(proc, github) == ("result: ready-failed", 1, 0)

    def test_shim_failure_is_ready_failed(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, graphql=(403, PROXY_BLOCK), shim=(500, {"message": "x"}))
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        assert outcome(proc, github) == ("result: ready-failed", 1, 0)


FAST = {"READY_MERGE_POLL_INTERVAL": "1", "READY_MERGE_TIMEOUT": "2", "READY_MERGE_PRECHECK_DELAY": "0"}


class TestWaitForCi:
    def test_red_ci_does_not_merge(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, "failure")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: ci-red", 1, 0)

    def test_pending_forever_times_out_without_merging(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, None)]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: timeout", 1, 0)

    def test_pending_then_success_merges(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, None)], [run(5, "success")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merged", 0, 1)

    def test_only_a_stale_run_from_before_ready_times_out(self, repo: Path) -> None:
        # 前サイクルの green が残っているだけ（baseline 以下の id）。今回の結果として読まない。
        github = FakeGitHub(draft=True, check_runs=[[run(5, "success")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: timeout", 1, 0)

    def test_ready_pr_without_a_run_for_its_head_is_no_ci_run(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: no-ci-run", 1, 0)

    def test_ready_pr_with_only_an_unrelated_run_for_its_head_is_no_ci_run(self, repo: Path) -> None:
        # 止めるジョブ（gate）ではない run があっても、CI が走ったとは見ない。
        github = FakeGitHub(check_runs=[[run(5, "success", name="unrelated")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: no-ci-run", 1, 0)

    def test_ready_pr_with_a_malformed_check_runs_response_is_judge_error(self, repo: Path) -> None:
        # 事前確認でも待機ループでも、形が想定外の応答（トークン失効のエラー応答など）は judge の用法エラー。
        github = FakeGitHub(check_runs_body={"message": "Bad credentials"})
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: judge-error", 1, 0)

    def test_green_with_no_merge_stops_without_merging(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "--no-merge", "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: green-no-merge", 0, 0)

    def test_the_precheck_waits_30_seconds_by_default(self, repo: Path, tmp_path: Path) -> None:
        # sleep を偽物にして、待ちの秒数だけを記録する（実際には待たない）。
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        slept = tmp_path / "slept"
        (fake_bin / "sleep").write_text(f'#!/bin/sh\necho "$1" >> "{slept}"\n')
        (fake_bin / "sleep").chmod(0o755)
        github = FakeGitHub(check_runs=[[]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env={"PATH": f"{fake_bin}:{os.environ['PATH']}", "READY_MERGE_PRECHECK_DELAY": None})
        assert outcome(proc, github) == ("result: no-ci-run", 1, 0)
        assert slept.read_text().split() == ["30"]

    @pytest.mark.parametrize("name", ["READY_MERGE_POLL_INTERVAL", "READY_MERGE_TIMEOUT", "READY_MERGE_PRECHECK_DELAY"])
    @pytest.mark.parametrize("value", ["abc", "-1", "1.5", ""])
    def test_a_time_setting_that_is_not_a_non_negative_integer_is_config_error(self, repo: Path, name: str, value: str) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env={**FAST, name: value})
        assert outcome(proc, github) == ("result: config-error", 1, 0)
        assert github.requests == []


class TestReadyPrIgnoresRunsFromBeforeTheLastReady:
    """既に ready の PR: 直近の ready_for_review より前に始まった run は、今回の結果として読まない。"""

    def test_only_an_old_success_is_no_ci_run(self, repo: Path) -> None:
        github = FakeGitHub(events=[issue_event("ready_for_review")], check_runs=[[old_run(5)]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: no-ci-run", 1, 0)

    # 新しい run は 3 回目の GET で現れる（それまでは古い run だけ）。
    def test_an_old_success_then_a_new_failure_is_ci_red(self, repo: Path) -> None:
        old = old_run(5)
        github = FakeGitHub(events=[issue_event("ready_for_review")], check_runs=[[old], [old], [old, run(9, "failure")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: ci-red", 1, 0)

    def test_an_old_skipped_then_a_new_success_is_merged(self, repo: Path) -> None:
        old = old_run(5, "skipped")
        github = FakeGitHub(events=[issue_event("ready_for_review")], check_runs=[[old], [old], [old, run(9)]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merged", 0, 1)

    def test_a_new_success_that_is_already_there_is_merged(self, repo: Path) -> None:
        github = FakeGitHub(events=[issue_event("ready_for_review")], check_runs=[[old_run(5, "failure"), run(9)]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merged", 0, 1)

    def test_a_failing_events_fetch_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub()
        original = github.respond

        def respond(method: str, path: str) -> tuple[int, object]:
            if method == "GET" and path.endswith("/issues/7/events"):
                return 500, {"message": "boom"}
            return original(method, path)

        github.respond = respond  # type: ignore[method-assign]
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)

    def test_the_last_ready_event_is_found_beyond_the_first_100_events(self, repo: Path) -> None:
        # 1 ページ目にあるのは前サイクルの ready 化だけ。直近の ready 化は 2 ページ目。
        events = [issue_event("ready_for_review", "2025-12-31T00:00:00Z"), *[issue_event("labeled")] * 99, issue_event("ready_for_review")]
        github = FakeGitHub(events=events, check_runs=[[old_run(5)]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: no-ci-run", 1, 0)


class TestMergeResponse:
    def test_409_is_head_moved_and_the_payload_pins_the_judged_head(self, repo: Path) -> None:
        github = FakeGitHub(head_sha="deadbeef", merge=(409, {"message": "Head branch was modified"}))
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: head-moved", 1, 1)
        assert github.merge_bodies == [{"merge_method": "squash", "sha": "deadbeef"}]

    @pytest.mark.parametrize("message", ["Pull Request is not mergeable", "Pull Request has merge conflicts"])
    def test_405_on_an_unmerged_pr_is_merge_conflict(self, repo: Path, message: str) -> None:
        github = FakeGitHub(merge=(405, {"message": message}))
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merge-conflict", 1, 1)

    @pytest.mark.parametrize("message", ["Merge already in progress", "Pull Request is not mergeable", "Pull Request has merge conflicts"])
    def test_405_on_a_pr_that_did_merge_is_merged_whatever_the_message(self, repo: Path, message: str) -> None:
        github = FakeGitHub(merge=(405, {"message": message}), merged_after_merge_put=True)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merged", 0, 1)
        assert len(github.calls("GET", "/pulls/7")) == 2  # 405 の後で PR を取り直している

    def test_405_on_a_pr_merged_at_another_head_is_api_error(self, repo: Path) -> None:
        # 判定した head（abc123）ではない head がマージされていた。CI を確かめていないので「マージしました」と言わない。
        github = FakeGitHub(merge=(405, {"message": "Merge already in progress"}), merged_after_merge_put=True)
        original = github.respond

        def respond(method: str, path: str) -> tuple[int, object]:
            status, payload = original(method, path)
            if method == "GET" and path.endswith("/pulls/7") and github.merge_calls > 0 and isinstance(payload, dict):
                payload = {**payload, "head": {"sha": "f00d"}}
            return status, payload

        github.respond = respond  # type: ignore[method-assign]
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 1)

    def test_405_merge_already_in_progress_on_a_pr_not_yet_merged_is_merge_unconfirmed(self, repo: Path) -> None:
        github = FakeGitHub(merge=(405, {"message": "Merge already in progress"}))
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merge-unconfirmed", 1, 1)

    @pytest.mark.parametrize("message", ["Merge already in progress", "Pull Request is not mergeable"])
    def test_405_when_the_refetch_fails_is_merge_unconfirmed_whatever_the_message(self, repo: Path, message: str) -> None:
        github = FakeGitHub(merge=(405, {"message": message}))
        original = github.respond

        def respond(method: str, path: str) -> tuple[int, object]:
            if method == "GET" and path.endswith("/pulls/7") and github.merge_calls > 0:
                return 500, {"message": "boom"}
            return original(method, path)

        github.respond = respond  # type: ignore[method-assign]
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merge-unconfirmed", 1, 1)
        assert proc.stderr.splitlines()[0].startswith("PR を取り直せませんでした（HTTP 500）")

    def test_500_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub(merge=(500, {"message": "boom"}))
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 1)


    def test_a_dropped_connection_on_the_merge_put_is_merge_unconfirmed(self, repo: Path) -> None:
        github = FakeGitHub(merge=(DROP, None))
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: merge-unconfirmed", 1, 1)

    def test_a_dropped_connection_before_the_merge_is_still_api_error(self, repo: Path) -> None:
        github = FakeGitHub(check_runs_status=DROP)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)


# `url.<base>.insteadOf` が origin を書き換える環境でも、書いたとおりの形で本体に渡す。
NO_GIT_CONFIG = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_COUNT": "0"}


class TestRemoteUrlForms:
    @pytest.mark.parametrize("origin", REMOTE_URL_FORMS)
    def test_owner_and_repo_come_from_the_last_two_segments_of_origin(self, repo: Path, origin: str) -> None:
        git(repo, "remote", "set-url", "origin", origin)
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=NO_GIT_CONFIG)
        assert outcome(proc, github) == ("result: merged", 0, 1)

    @pytest.mark.parametrize("origin", UNREADABLE_REMOTE_URLS)
    def test_origin_without_owner_and_repo_stops_before_calling_the_api(self, repo: Path, origin: str) -> None:
        git(repo, "remote", "set-url", "origin", origin)
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=NO_GIT_CONFIG)
        assert outcome(proc, github) == ("result: config-error", 1, 0)
        assert github.requests == []


class TestPrState:
    @pytest.mark.parametrize(
        ("state", "merged", "expected"),
        [("open", True, "result: already-merged"), ("closed", False, "result: pr-closed")],
    )
    def test_a_finished_pr_is_not_touched(self, repo: Path, state: str, merged: bool, expected: str) -> None:
        github = FakeGitHub(pr_state=state, pr_merged=merged)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == (expected, 1, 0)

    def test_unknown_pr_is_pr_not_found(self, repo: Path) -> None:
        github = FakeGitHub(pr=8)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: pr-not-found", 1, 0)

    def test_closed_port_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            pass  # サーバを止めたあとの URL = 閉じたポート
        proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)


class TestBlankJobNames:
    """事前確認（既に ready の PR）と judge は、空白だけのジョブ名を同じに扱う。"""

    def test_a_job_named_only_by_a_wide_space_counts_in_both(self, repo: Path) -> None:
        # C ロケールでは全角空白は「空白」ではない。事前確認が judge と別の規則だと、ここで食い違う。
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text("## CI で止めるジョブ\n\n- `\u3000`\n", encoding="utf-8")
        github = FakeGitHub(check_runs=[[run(5, name="\u3000")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env={**FAST, "LC_ALL": "C"})
        assert outcome(proc, github) == ("result: merged", 0, 1)


class TestUsage:
    @pytest.mark.parametrize(
        "args",
        [("--bogus", "7"), ("7", "8"), ("abc",), ("--skip-local-gate",), ("--skip-local-gate", "  ", "7"), ("--skip-local-gate", "--no-merge", "7")],
    )
    def test_bad_arguments_are_usage_error_with_no_request(self, repo: Path, args: tuple[str, ...]) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, *args, extra_env=FAST)
        assert outcome(proc, github) == ("result: usage-error", 1, 0)
        assert github.requests == []

    def test_plugin_root_passed_through_by_a_stale_relay_is_stale_relay_with_no_request(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "--plugin-root", "/some/root", "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: stale-relay", 1, 0)
        assert github.requests == []

    def test_usage_error_is_not_hidden_by_a_broken_repo_setting(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "--bogus", extra_env={"READY_MERGE_REPO_ROOT": "/nonexistent"})
        assert last_result(proc) == "result: usage-error"

    def test_missing_gate_config_is_config_error(self, repo: Path) -> None:
        (repo / "docs" / "agents" / "pr-merge-gate.md").unlink()
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: config-error", 1, 0)
        assert github.requests == []


class TestPostMerge:
    POST_MERGE_DOC = GATE_DOC + "\n## マージ後に main で流すコマンド\n\n- `{command}`\n"

    def merged_with(self, repo: Path, command: str, merge_sha: str) -> tuple[subprocess.CompletedProcess[str], FakeGitHub]:
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text(self.POST_MERGE_DOC.format(command=command), encoding="utf-8")
        github = FakeGitHub(merge=(200, {"merged": True, "sha": merge_sha}))
        with serve(github) as api:
            return run_script(repo, api, "7", extra_env={**FAST, "READY_MERGE_GIT_REMOTE": str(repo)}), github

    def test_red_command_on_main_is_merged_post_merge_red_with_exit_0(self, repo: Path) -> None:
        git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        sha = git(repo, "rev-parse", "HEAD")
        proc, github = self.merged_with(repo, "false", sha)
        assert outcome(proc, github) == ("result: merged-post-merge-red", 0, 1)

    def test_a_check_that_could_not_run_is_merged_post_merge_unverified_with_exit_0(self, repo: Path) -> None:
        proc, github = self.merged_with(repo, "true", "")  # 応答にマージのコミット SHA が無い
        assert outcome(proc, github) == ("result: merged-post-merge-unverified", 0, 1)

    def test_405_then_merged_runs_the_check_on_the_merge_commit_of_the_refetched_pr(self, repo: Path) -> None:
        # PUT の 405 の応答に sha は無い。取り直した PR の merge_commit_sha を取って確認が流れたから red になる。
        git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        sha = git(repo, "rev-parse", "HEAD")
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text(self.POST_MERGE_DOC.format(command="false"), encoding="utf-8")
        github = FakeGitHub(merge=(405, {"message": "Merge already in progress"}), merged_after_merge_put=True, merge_sha=sha)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env={**FAST, "READY_MERGE_GIT_REMOTE": str(repo)})
        assert outcome(proc, github) == ("result: merged-post-merge-red", 0, 1)
        assert f"  マージのコミット: {sha}（PR #7 のマージは完了済み）" in proc.stderr.splitlines()

    def test_green_command_stays_merged(self, repo: Path) -> None:
        git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        sha = git(repo, "rev-parse", "HEAD")
        proc, github = self.merged_with(repo, "true", sha)
        assert outcome(proc, github) == ("result: merged", 0, 1)


class TestLocalGate:
    def draft_with_gate(self, repo: Path, command: str) -> FakeGitHub:
        doc = GATE_DOC + f"\n## ready 前に実行するコマンド\n\n- `{command}`\n"
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text(doc, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "doc")
        return FakeGitHub(draft=True, check_runs=DRAFT_RUNS, head_sha=git(repo, "rev-parse", "HEAD"))

    def test_failing_command_is_local_gate_failed_and_never_readies(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "false")
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: local-gate-failed", 1, 0)
        assert github.calls("POST", "/graphql") == []

    def test_head_that_differs_from_the_pr_is_local_head_mismatch(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "true")
        github.head_sha = "0" * 40
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: local-head-mismatch", 1, 0)

    def test_uncommitted_change_is_local_dirty(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "true")
        (repo / "scratch.txt").write_text("x")
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: local-dirty", 1, 0)

    def test_unpostable_skip_reason_is_skip_comment_failed(self, repo: Path) -> None:
        github = self.draft_with_gate(repo, "true")
        github.comment_status = 403
        with serve(github) as api:
            proc = run_script(repo, api, "--skip-local-gate", "別 PR で検査済み", "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: skip-comment-failed", 1, 0)


class TestApiFailures:
    def test_check_runs_500_on_a_ready_pr_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub(check_runs_status=500)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)

    def test_check_runs_500_when_taking_the_baseline_of_a_draft_pr_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs_status=500)
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)
        assert github.ready_calls == 0

    def test_check_runs_500_while_waiting_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, None)]])
        original = github.respond

        def respond(method: str, path: str) -> tuple[int, object]:
            if method == "GET" and path.endswith("/check-runs") and github._check_runs_gets >= 2:  # baseline と事前確認の後
                return 500, {"message": "boom"}
            return original(method, path)

        github.respond = respond  # type: ignore[method-assign]
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)

    def test_pr_search_500_is_api_error(self, repo: Path) -> None:
        github = FakeGitHub(pr_search=(500, {"message": "boom"}))
        git(repo, "checkout", "-q", "-b", "claude/issue-7")
        with serve(github) as api:
            proc = run_script(repo, api, extra_env=FAST)
        assert outcome(proc, github) == ("result: api-error", 1, 0)

    def test_no_open_pr_for_the_branch_is_pr_not_found(self, repo: Path) -> None:
        github = FakeGitHub(pr_search=(200, []))
        git(repo, "checkout", "-q", "-b", "claude/issue-7")
        with serve(github) as api:
            proc = run_script(repo, api, extra_env=FAST)
        assert outcome(proc, github) == ("result: pr-not-found", 1, 0)

    def test_pr_found_by_branch_is_merged(self, repo: Path) -> None:
        github = FakeGitHub()
        git(repo, "checkout", "-q", "-b", "claude/issue-7")
        with serve(github) as api:
            proc = run_script(repo, api, extra_env=FAST)
        assert outcome(proc, github) == ("result: merged", 0, 1)


class TestHumanMessages:
    def test_the_heading_comes_before_its_detail_on_stderr(self, repo: Path) -> None:
        github = FakeGitHub(draft=True, check_runs=DRAFT_RUNS, comment_status=403)
        doc = GATE_DOC + "\n## ready 前に実行するコマンド\n\n- `true`\n"
        (repo / "docs" / "agents" / "pr-merge-gate.md").write_text(doc, encoding="utf-8")
        git(repo, "commit", "-qam", "doc")
        github.head_sha = git(repo, "rev-parse", "HEAD")
        with serve(github) as api:
            proc = run_script(repo, api, "--skip-local-gate", "理由", "7", extra_env=FAST)
        lines = proc.stderr.splitlines()
        assert "PR コメントに失敗しました" in lines[0]
        assert "ready にしません" in lines[1]


def next_step_and_result(proc: subprocess.CompletedProcess[str]) -> list[str]:
    """stdout の末尾 2 行: 次にやること行と `result:` 行。"""
    return proc.stdout.splitlines()[-2:]


def is_next_step(line: str, kind: str) -> bool:
    return line.startswith(f"{kind} ") and bool(line[len(kind):].strip())


class TestNextStep:
    """語ごとの文は ready_wait_merge.words（全語の列の検査は CI の check_ready_wait_merge_words.py）。
    ここは、成功・待ちの途中の失敗・API を呼ぶ前の失敗の 3 つの経路で、`result:` の直前に出ることを確かめる。"""

    def test_merged_prints_a_do_line_before_the_result_line(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        step, result = next_step_and_result(proc)
        assert is_next_step(step, "do") and result == "result: merged"

    def test_red_ci_prints_a_judge_line_before_the_result_line(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, "failure")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        step, result = next_step_and_result(proc)
        assert is_next_step(step, "judge") and result == "result: ci-red"
        assert (proc.returncode, github.merge_calls) == (1, 0)

    def test_a_judge_line_points_at_the_runbook_table_row_of_its_word(self, repo: Path) -> None:
        github = FakeGitHub(check_runs=[[run(5, "failure")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST)
        step, _ = next_step_and_result(proc)
        assert "7-2c" in step and "`ci-red`" in step

    def test_a_failure_before_any_api_call_still_prints_its_line(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "--bogus")
        step, result = next_step_and_result(proc)
        assert is_next_step(step, "do") and result == "result: usage-error"
        assert proc.returncode == 1

    def test_exactly_one_next_step_line_is_printed(self, repo: Path) -> None:
        github = FakeGitHub()
        with serve(github) as api:
            proc = run_script(repo, api, "7")
        assert sum(is_next_step(line, k) for line in proc.stdout.splitlines() for k in ("do", "judge")) == 1


def script_with_words(tmp_path: Path, old: str, new: str) -> Path:
    """スクリプト置き場の複製を作り、`.words` の `old` の行を `new` に書き換えて、複製の本体を返す。"""
    copy = tmp_path / "plugin" / "scripts"
    shutil.copytree(SCRIPTS, copy)
    shutil.copy(SCRIPTS.parent / "agent-headings.json", copy.parent)
    words = copy / "ready_wait_merge.words"
    text = words.read_text(encoding="utf-8")
    assert old in text
    words.write_text(text.replace(old, new, 1), encoding="utf-8")
    return copy / "ready_wait_merge.sh"


class TestExitCodeComesFromTheWordsFile:
    """終了コードの契約は ready_wait_merge.words の第 2 列だけ。"""

    def test_a_failure_word_exits_with_its_listed_code(self, repo: Path, tmp_path: Path) -> None:
        script = script_with_words(tmp_path, "ci-red 1 judge", "ci-red 3 judge")
        github = FakeGitHub(check_runs=[[run(5, "failure")]])
        with serve(github) as api:
            proc = run_script(repo, api, "7", extra_env=FAST, script=script)
        assert outcome(proc, github) == ("result: ci-red", 3, 0)
