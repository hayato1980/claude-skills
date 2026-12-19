"""scripts/ci/check_all.sh: 差分の基準 origin/main が古いまま検査しない。実 git の一時リポで、偽の検査ツールを PATH の先頭に置く。"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from conftest import REPO_ROOT, check_all_env

# 検査ツールは呼び出しを記録するだけ。python だけは、差分を取る検査が受け取った --base で、実際に見える変更ファイル名を記録する。
FAKE_PYTHON = """#!/bin/sh
case "$*" in
  *check_history_in_added_lines.py*)
    base=$(echo "$*" | sed 's/.*--base //')
    git diff --name-only "$base...HEAD" | sed 's/^/DIFF: /' >> "$FAKE_LOG" ;;
esac
exit 0
"""


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(cwd: Path, name: str) -> None:
    (cwd / name).write_text(name, encoding="utf-8")
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", name)


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.remote = tmp_path / "remote.git"
        git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.work = tmp_path / "work"
        git(tmp_path, "clone", "-q", str(self.remote), str(self.work))
        git(self.work, "checkout", "-q", "-b", "main")
        commit(self.work, "base.txt")
        git(self.work, "push", "-q", "-u", "origin", "main")
        (self.work / "scripts" / "ci").mkdir(parents=True)
        shutil.copy(REPO_ROOT / "scripts" / "ci" / "check_all.sh", self.work / "scripts" / "ci" / "check_all.sh")
        git(self.work, "add", "scripts")
        git(self.work, "commit", "-q", "-m", "scripts")
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "checkout", "-q", "-b", "feature")
        commit(self.work, "feature.txt")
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
            commit(self.other, name)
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
