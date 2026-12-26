"""scripts/ci/check_all.sh: 差分の検査が、古い origin/main や未コミットの変更のまま通らない。実 git の一時リポで、偽の検査ツールを PATH の先頭に置く。"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import REPO_ROOT, check_all_env
from gitrepo import commit, git, write

# 検査ツールは呼び出しを記録するだけ。python だけは、差分を取る検査が受け取った --base で、実際に見える変更ファイル名を記録する。
FAKE_PYTHON = """#!/bin/sh
case "$*" in
  *check_history_in_added_lines.py*)
    base=$(echo "$*" | sed 's/.*--base //')
    git diff --name-only "$base...HEAD" | sed 's/^/DIFF: /' >> "$FAKE_LOG" ;;
esac
exit 0
"""


def commit_file(cwd: Path, name: str) -> None:
    """name というファイルを（中身も name で）作り、name をメッセージに 1 コミットにする。"""
    write(cwd, name, name)
    commit(cwd, name)


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.remote = tmp_path / "remote.git"
        git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.work = tmp_path / "work"
        git(tmp_path, "clone", "-q", str(self.remote), str(self.work))
        git(self.work, "checkout", "-q", "-b", "main")
        commit_file(self.work, "base.txt")
        git(self.work, "push", "-q", "-u", "origin", "main")
        (self.work / "scripts" / "ci").mkdir(parents=True)
        shutil.copy(REPO_ROOT / "scripts" / "ci" / "check_all.sh", self.work / "scripts" / "ci" / "check_all.sh")
        commit(self.work, "scripts")
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "checkout", "-q", "-b", "feature")
        commit_file(self.work, "feature.txt")
        self.other = tmp_path / "other"
        git(tmp_path, "clone", "-q", str(self.remote), str(self.other))
        self.log = tmp_path / "calls.log"
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for name in ("ruff", "shellcheck", "npx"):
            (bin_dir / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (bin_dir / "python").write_text(FAKE_PYTHON, encoding="utf-8")
        for tool in bin_dir.iterdir():
            tool.chmod(0o755)
        self.env = {**check_all_env(bin_dir), "FAKE_LOG": str(self.log)}

    def advance_main(self, *names: str) -> None:
        for name in names:
            commit_file(self.other, name)
        git(self.other, "push", "-q", "origin", "main")

    def run(self, **extra: str) -> subprocess.CompletedProcess[str]:
        env = {**self.env, **extra}
        return subprocess.run(["bash", "scripts/ci/check_all.sh"], cwd=self.work, env=env, capture_output=True, text=True, check=False)

    def diff_seen(self) -> list[str]:
        return [line.removeprefix("DIFF: ") for line in self.log.read_text(encoding="utf-8").splitlines() if line.startswith("DIFF: ")]


def test_diff_is_taken_after_fetching_so_a_stale_origin_main_does_not_widen_it(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    s.advance_main("main-only.txt")
    git(s.work, "fetch", "-q", "origin", "main")
    git(s.work, "merge", "-q", "--no-edit", "origin/main")
    git(s.work, "update-ref", "refs/remotes/origin/main", git(s.work, "rev-parse", "origin/main~1"))
    assert "main-only.txt" in git(s.work, "diff", "--name-only", "origin/main...HEAD"), "前提: 古い origin/main では差分が広がる"
    result = s.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert s.diff_seen() == ["feature.txt"]


def test_warns_how_many_commits_main_is_ahead_when_head_has_not_taken_them_in(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    s.advance_main("a.txt", "b.txt")
    result = s.run()
    assert result.returncode == 0, "draft の間は進んでよいので警告で足りる"
    assert "main が 2 コミット進んでいる" in result.stderr


def test_no_warning_when_main_has_not_moved(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    assert "進んでいる" not in s.run().stderr


def test_fetch_failure_is_reported_as_possibly_stale_and_the_run_goes_on(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    git(s.work, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    result = s.run()
    assert result.returncode == 0
    assert "古い可能性" in result.stderr
    assert s.diff_seen() == ["feature.txt"], "fetch に失敗しても検査は流す"


def test_skip_does_not_fetch_or_warn(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    git(s.work, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    result = s.run(CHECK_DIFF_BASE="skip")
    assert "古い可能性" not in result.stderr and "進んでいる" not in result.stderr


def test_warns_even_when_the_clone_fetches_only_a_narrowed_refspec(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    git(s.work, "config", "remote.origin.fetch", "+refs/heads/feature:refs/remotes/origin/feature")
    s.advance_main("a.txt")
    result = s.run()
    assert "main が 1 コミット進んでいる" in result.stderr, "FETCH_HEAD だけが進んで origin/main が古いまま残ってはいけない"


UNCOMMITTED_LINE = "失敗した検査: uncommitted-changes"


def test_an_uncommitted_change_fails_the_run_and_asks_to_commit_first(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    write(s.work, "new.txt", "new")
    result = s.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert "すべての検査に通りました" not in result.stdout
    assert "commit してから" in result.stderr
    assert result.stderr.splitlines()[-1] == UNCOMMITTED_LINE


def modify_tracked(s: Setup) -> None:
    write(s.work, "feature.txt", "changed")


def stage_new(s: Setup) -> None:
    write(s.work, "new.txt", "new")
    git(s.work, "add", "new.txt")


def untracked_while_the_config_hides_it(s: Setup) -> None:
    git(s.work, "config", "status.showUntrackedFiles", "no")
    write(s.work, "new.txt", "new")


@pytest.mark.parametrize("dirty", [modify_tracked, stage_new, untracked_while_the_config_hides_it])
def test_every_kind_of_uncommitted_state_fails_the_run(tmp_path: Path, dirty: Callable[[Setup], None]) -> None:
    s = Setup(tmp_path)
    dirty(s)
    result = s.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.splitlines()[-1] == UNCOMMITTED_LINE


def test_an_unreadable_status_fails_the_run_without_asking_to_commit(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    (s.work / ".git" / "index").write_text("broken", encoding="utf-8")
    result = s.run()
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.splitlines()[-1] == UNCOMMITTED_LINE
    assert "git status に失敗しました" in result.stderr
    assert "commit してから" not in result.stderr, "変更があるとは分かっておらず、commit しても直らない"


def test_uncommitted_changes_are_allowed_when_no_diff_is_checked(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    write(s.work, "new.txt", "new")
    result = s.run(CHECK_DIFF_BASE="skip")
    assert result.returncode == 0, result.stdout + result.stderr


def test_files_made_by_the_checks_themselves_do_not_fail_the_run(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    (tmp_path / "bin" / "npx").write_text("#!/bin/sh\necho made > made-by-a-check.txt\n", encoding="utf-8")
    result = s.run()
    assert (s.work / "made-by-a-check.txt").exists(), "前提: 検査が作業ツリーにファイルを作る"
    assert result.returncode == 0, result.stdout + result.stderr
