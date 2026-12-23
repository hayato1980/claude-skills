"""judge_gate_checks.sh の判定検証。

ready_wait_merge.sh がポーリングで取った check-runs JSON をファイルで受け取り、
「マージしてよいか」だけを終了コードで返す継ぎ目を検証する。
ブロッキングジョブ名は環境変数 GATE_BLOCKING_JOBS（改行区切り。ジョブ名は空白を含みうる）で受ける。
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conftest import SCRIPTS

SCRIPT = SCRIPTS / "judge_gate_checks.sh"
OK, NG, PENDING, USAGE = 0, 1, 2, 3


def run(*args: str, jobs: str | None = "gate") -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "GATE_BLOCKING_JOBS"}
    if jobs is not None:
        env["GATE_BLOCKING_JOBS"] = jobs
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, check=False, env=env)


def check_run(name: str, *, conclusion: str | None = "success", status: str = "completed", rid: int = 1) -> dict[str, Any]:
    return {"id": rid, "name": name, "status": status, "conclusion": conclusion, "html_url": f"https://example.invalid/{rid}"}


def write(tmp_path: Path, runs: list[dict[str, Any]]) -> Path:
    path = tmp_path / "check-runs.json"
    path.write_text(json.dumps({"check_runs": runs}), encoding="utf-8")
    return path


class TestVerdict:
    def test_success_is_ok(self, tmp_path: Path) -> None:
        assert run(str(write(tmp_path, [check_run("gate")]))).returncode == OK

    def test_failure_is_ng_and_names_the_job(self, tmp_path: Path) -> None:
        proc = run(str(write(tmp_path, [check_run("gate", conclusion="failure", rid=7)])))
        assert proc.returncode == NG
        assert "gate: failure https://example.invalid/7" in proc.stdout

    def test_skipped_is_ng_not_success(self, tmp_path: Path) -> None:
        assert run(str(write(tmp_path, [check_run("gate", conclusion="skipped")]))).returncode == NG

    def test_in_progress_is_pending(self, tmp_path: Path) -> None:
        runs = [check_run("gate", conclusion=None, status="in_progress")]
        assert run(str(write(tmp_path, runs))).returncode == PENDING

    def test_not_yet_appeared_is_pending(self, tmp_path: Path) -> None:
        assert run(str(write(tmp_path, [check_run("unrelated")]))).returncode == PENDING

    def test_unrelated_failure_is_ignored(self, tmp_path: Path) -> None:
        runs = [check_run("gate"), check_run("other", conclusion="failure", rid=2)]
        assert run(str(write(tmp_path, runs))).returncode == OK


class TestJobNamesWithSpaces:
    def test_name_with_spaces_is_one_job(self, tmp_path: Path) -> None:
        runs = [check_run("test (3.13)")]
        assert run(str(write(tmp_path, runs)), jobs="test (3.13)").returncode == OK

    def test_newline_separates_jobs(self, tmp_path: Path) -> None:
        runs = [check_run("test (3.13)", rid=1), check_run("lint", conclusion="failure", rid=2)]
        proc = run(str(write(tmp_path, runs)), jobs="test (3.13)\nlint")
        assert proc.returncode == NG
        assert "lint: failure" in proc.stdout


class TestMultipleBlockingJobs:
    def test_all_must_succeed(self, tmp_path: Path) -> None:
        runs = [check_run("lint", rid=1), check_run("test", rid=2)]
        assert run(str(write(tmp_path, runs)), jobs="lint\ntest").returncode == OK

    def test_ng_wins_over_pending(self, tmp_path: Path) -> None:
        runs = [check_run("lint", conclusion="failure", rid=1), check_run("test", conclusion=None, status="queued", rid=2)]
        assert run(str(write(tmp_path, runs)), jobs="lint\ntest").returncode == NG

    def test_one_pending_one_ok_is_pending(self, tmp_path: Path) -> None:
        runs = [check_run("lint", rid=1), check_run("test", conclusion=None, status="queued", rid=2)]
        assert run(str(write(tmp_path, runs)), jobs="lint\ntest").returncode == PENDING


class TestDuplicateRunsAndBaseline:
    def test_latest_run_wins(self, tmp_path: Path) -> None:
        runs = [check_run("gate", conclusion="skipped", rid=1), check_run("gate", rid=9)]
        assert run(str(write(tmp_path, runs))).returncode == OK

    def test_latest_failure_is_reported_once(self, tmp_path: Path) -> None:
        runs = [check_run("gate", rid=1), check_run("gate", conclusion="failure", rid=9)]
        proc = run(str(write(tmp_path, runs)))
        assert proc.returncode == NG
        assert proc.stdout.count("gate:") == 1

    def test_stale_success_at_or_below_baseline_is_pending(self, tmp_path: Path) -> None:
        assert run(str(write(tmp_path, [check_run("gate", rid=5)])), "5").returncode == PENDING

    def test_run_above_baseline_is_judged(self, tmp_path: Path) -> None:
        assert run(str(write(tmp_path, [check_run("gate", rid=6)])), "5").returncode == OK

    def test_non_numeric_baseline_is_usage_error(self, tmp_path: Path) -> None:
        assert run(str(write(tmp_path, [check_run("gate")])), "abc").returncode == USAGE


class TestPresenceMode:
    """`--presence`: 止めるジョブの run が 1 件でも現れているかだけを見る（結論は見ない）。

    ある = OK(0)、まだ 1 件も無い = PENDING(2)。終了コードの意味は通常モードと同じ。
    """

    def test_a_run_of_a_blocking_job_is_ok_whatever_its_conclusion(self, tmp_path: Path) -> None:
        runs = [check_run("gate", conclusion="failure")]
        assert run("--presence", str(write(tmp_path, runs))).returncode == OK

    def test_a_run_still_in_progress_counts_as_present(self, tmp_path: Path) -> None:
        runs = [check_run("gate", conclusion=None, status="in_progress")]
        assert run("--presence", str(write(tmp_path, runs))).returncode == OK

    def test_no_run_at_all_is_pending(self, tmp_path: Path) -> None:
        assert run("--presence", str(write(tmp_path, []))).returncode == PENDING

    def test_only_unrelated_runs_is_pending(self, tmp_path: Path) -> None:
        assert run("--presence", str(write(tmp_path, [check_run("unrelated")]))).returncode == PENDING

    def test_any_one_of_several_blocking_jobs_is_enough(self, tmp_path: Path) -> None:
        runs = [check_run("test", rid=2)]
        assert run("--presence", str(write(tmp_path, runs)), jobs="lint\ntest").returncode == OK

    def test_name_with_spaces_is_one_job(self, tmp_path: Path) -> None:
        runs = [check_run("test (3.13)")]
        assert run("--presence", str(write(tmp_path, runs)), jobs="test (3.13)").returncode == OK

    def test_blank_lines_in_the_job_list_are_dropped(self, tmp_path: Path) -> None:
        # 空行を「名前が空のジョブ」として数えない（無名の run があっても在るとは見ない）。
        runs = [check_run("", rid=3)]
        assert run("--presence", str(write(tmp_path, runs)), jobs="\n  \ngate\n").returncode == PENDING

    def test_run_at_or_below_baseline_is_not_present(self, tmp_path: Path) -> None:
        assert run("--presence", str(write(tmp_path, [check_run("gate", rid=5)])), "5").returncode == PENDING

    def test_run_above_baseline_is_present(self, tmp_path: Path) -> None:
        assert run("--presence", str(write(tmp_path, [check_run("gate", rid=6)])), "5").returncode == OK

    def test_empty_blocking_jobs_is_still_usage_error(self, tmp_path: Path) -> None:
        assert run("--presence", str(write(tmp_path, [check_run("gate")])), jobs="").returncode == USAGE


class TestBaseline:
    """`--baseline`: 最後の ready_for_review より前に始まった run の最大 id を標準出力に返す。"""

    def baseline(self, tmp_path: Path, runs: list[dict[str, Any]], *event_pages: str) -> subprocess.CompletedProcess[str]:
        paths = []
        for index, page in enumerate(event_pages):
            path = tmp_path / f"events-{index}.json"
            path.write_text(page, encoding="utf-8")
            paths.append(str(path))
        return run("--baseline", str(write(tmp_path, runs)), *paths, jobs=None)

    @staticmethod
    def events(*items: tuple[str, str]) -> str:
        return json.dumps([{"event": event, "created_at": at} for event, at in items])

    @staticmethod
    def started(rid: int, at: str | None) -> dict[str, Any]:
        return {**check_run("gate", rid=rid), "started_at": at}

    def test_the_last_ready_event_across_pages_is_the_border(self, tmp_path: Path) -> None:
        runs = [self.started(3, "2026-01-01T00:00:00Z"), self.started(7, "2026-01-01T00:20:00Z"), self.started(9, "2026-01-01T00:40:00Z")]
        first = self.events(("ready_for_review", "2026-01-01T00:10:00Z"), ("convert_to_draft", "2026-01-01T00:25:00Z"))
        second = self.events(("ready_for_review", "2026-01-01T00:30:00Z"))
        proc = self.baseline(tmp_path, runs, first, second)
        assert (proc.returncode, proc.stdout) == (OK, "7\n")

    def test_runs_not_started_before_the_event_are_above_the_border(self, tmp_path: Path) -> None:
        # 同じ秒に始まった run と、まだ始まっていない run は今回のサイクル。
        runs = [self.started(3, "2026-01-01T00:00:00Z"), self.started(7, "2026-01-01T00:10:00Z"), self.started(9, None)]
        proc = self.baseline(tmp_path, runs, self.events(("ready_for_review", "2026-01-01T00:10:00Z")))
        assert (proc.returncode, proc.stdout) == (OK, "3\n")

    def test_without_a_ready_event_the_border_is_0(self, tmp_path: Path) -> None:
        runs = [self.started(3, "2026-01-01T00:00:00Z")]
        proc = self.baseline(tmp_path, runs, self.events(("labeled", "2026-01-01T00:10:00Z")))
        assert (proc.returncode, proc.stdout) == (OK, "0\n")

    @pytest.mark.parametrize("page", ['{"message": "Bad credentials"}', "[1]", "", '[{"event": "ready_for_review"}]'])
    def test_an_unexpected_events_shape_is_usage_error(self, tmp_path: Path, page: str) -> None:
        proc = self.baseline(tmp_path, [], page)
        assert (proc.returncode, proc.stdout) == (USAGE, "")

    def test_an_unexpected_check_runs_shape_is_usage_error(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs.json"
        runs.write_text('{"message": "Bad credentials"}', encoding="utf-8")
        events = tmp_path / "events.json"
        events.write_text("[]", encoding="utf-8")
        assert run("--baseline", str(runs), str(events)).returncode == USAGE

    def test_no_events_file_is_usage_error(self, tmp_path: Path) -> None:
        assert run("--baseline", str(write(tmp_path, []))).returncode == USAGE


class TestNewestId:
    """`--newest-id`: 今ある run の最大 id を標準出力に返す（run が無ければ 0）。"""

    def test_the_largest_id_is_returned_whatever_the_job_or_order(self, tmp_path: Path) -> None:
        runs = [check_run("gate", rid=7), check_run("other", rid=9), check_run("gate", rid=3)]
        proc = run("--newest-id", str(write(tmp_path, runs)), jobs=None)
        assert (proc.returncode, proc.stdout) == (OK, "9\n")

    def test_no_run_is_0(self, tmp_path: Path) -> None:
        proc = run("--newest-id", str(write(tmp_path, [])), jobs=None)
        assert (proc.returncode, proc.stdout) == (OK, "0\n")

    @pytest.mark.parametrize("body", ['{"message": "Bad credentials"}', '{"check_runs": {"a": 1}}', '{"check_runs": [1, 2]}', ""])
    def test_an_unexpected_check_runs_shape_is_usage_error(self, tmp_path: Path, body: str) -> None:
        path = tmp_path / "x.json"
        path.write_text(body, encoding="utf-8")
        proc = run("--newest-id", str(path), jobs=None)
        assert (proc.returncode, proc.stdout) == (USAGE, "")

    @pytest.mark.parametrize("count", [0, 2], ids=["no-file", "extra-argument"])
    def test_anything_but_one_file_is_usage_error(self, tmp_path: Path, count: int) -> None:
        paths = [str(write(tmp_path, []))] * count
        assert run("--newest-id", *paths, jobs=None).returncode == USAGE


class TestUsage:
    def test_missing_blocking_jobs_is_usage_error(self, tmp_path: Path) -> None:
        proc = run(str(write(tmp_path, [check_run("gate")])), jobs=None)
        assert proc.returncode == USAGE
        assert "GATE_BLOCKING_JOBS" in proc.stderr

    @pytest.mark.parametrize("jobs", ["", "\n\n", "  "], ids=["empty", "newlines-only", "spaces-only"])
    def test_blank_blocking_jobs_is_usage_error(self, tmp_path: Path, jobs: str) -> None:
        proc = run(str(write(tmp_path, [check_run("gate")])), jobs=jobs)
        assert proc.returncode == USAGE
        assert "GATE_BLOCKING_JOBS" in proc.stderr

    def test_no_argument(self) -> None:
        assert run().returncode == USAGE

    def test_missing_file(self, tmp_path: Path) -> None:
        assert run(str(tmp_path / "nope.json")).returncode == USAGE

    def test_malformed_json(self, tmp_path: Path) -> None:
        bad = tmp_path / "bad.json"
        bad.write_text("{not json")
        assert run(str(bad)).returncode == USAGE

    @pytest.mark.parametrize("mode", [[], ["--presence"]], ids=["verdict", "presence"])
    @pytest.mark.parametrize("body", ['{"message": "Bad credentials"}', '{"check_runs": {"a": 1}}', '{"check_runs": [1, 2]}'])
    def test_api_error_shapes_are_usage_not_ng_or_pending(self, tmp_path: Path, body: str, mode: list[str]) -> None:
        # トークン失効のエラー応答を「CI red」や「まだ無い」と誤読させない。
        path = tmp_path / "x.json"
        path.write_text(body)
        assert run(*mode, str(path)).returncode == USAGE

    def test_unknown_option_is_usage_error(self, tmp_path: Path) -> None:
        assert run("--bogus", str(write(tmp_path, [check_run("gate")]))).returncode == USAGE
