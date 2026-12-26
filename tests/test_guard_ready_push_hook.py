"""hook `guard-ready-push`（PreToolUse、matcher `Bash`）: ready の PR への `git push` を、実行の前に止める（#307）。

hook 本体を stdin の PreToolUse 入力で起動し、終了コード（2 = 止める）・stderr・偽の GitHub（loopback）が受けた読みで固定する。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from conftest import HOOKS, SHELL_WRAPPINGS

from fake_github import Request, serve_routes
from gitrepo import commit, git

HOOK = HOOKS / "impl" / "guard-ready-push.sh"
REPO = "acme/widgets"
BRANCH = "claude/issue-72"

READY = {"number": 9, "state": "open", "merged_at": None, "draft": False}


def make_repo(path: Path, branch: str = BRANCH) -> Path:
    """`branch` に 1 コミットを持ち、origin が `REPO` のリポ。"""
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", branch)
    git(path, "remote", "add", "origin", f"https://github.com/{REPO}")
    (path / "f").write_text("x", encoding="utf-8")
    commit(path, "init")
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "repo")


@contextmanager
def guarded(cwd: Path, command: str, pulls: list[dict[str, Any]], *, issue_status: int = 200,
            token: str | None = "tok") -> Iterator[tuple[subprocess.CompletedProcess[str], list[Request]]]:
    """偽の GitHub を立て、hook を 1 回起動する。受けたリクエストの列は、hook が終わった後に読む。"""
    routes = {("GET", f"/repos/{REPO}/issues/72"): (issue_status, {"state": "open"}),
              ("GET", f"/repos/{REPO}/pulls"): (200, pulls)}
    with serve_routes(routes) as (api, seen):
        env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        env["GITHUB_API_URL"] = api
        env["no_proxy"] = "127.0.0.1"
        if token is not None:
            env["GH_TOKEN"] = token
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}
        proc = subprocess.run(["bash", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
                              check=False, env=env, timeout=60)
        yield proc, seen


def test_a_push_to_a_ready_pr_is_blocked_with_what_to_do_instead(repo: Path) -> None:
    with guarded(repo, f"git push -u origin {BRANCH}", [READY]) as (proc, seen):
        pass
    assert proc.returncode == 2, proc.stderr
    assert f"{BRANCH} の PR #9 は ready" in proc.stderr
    assert f"repos/{REPO}/pulls/9/ccr/convert_to_draft" in proc.stderr
    assert "push せずに待つ" in proc.stderr
    assert "終了時の hook" in proc.stderr
    assert any("head=acme%3Aclaude%2Fissue-72" in r.path for r in seen)


@pytest.mark.parametrize(
    "pulls",
    [
        pytest.param([{**READY, "draft": True}], id="draft"),
        pytest.param([], id="no-pr-yet"),
        pytest.param([{**READY, "state": "closed", "merged_at": "2026-01-01T00:00:00Z"}], id="merged"),
    ],
)
def test_a_push_without_a_ready_open_pr_passes_quietly(repo: Path, pulls: list[dict[str, Any]]) -> None:
    with guarded(repo, f"git push -u origin {BRANCH}", pulls) as (proc, _seen):
        pass
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize(
    "command",
    ["ls -la", "git status", "git log --grep=push", 'echo "git push"', 'git commit -m "docs: git push の前に draft を確かめる"',
     "git stash push", "git help push", "true # git push", "cat <<'EOF' > note.md\ngit push\nEOF",
     """git commit -m "$(cat <<'EOF'\ngit push\nEOF\n)\"""", "cat > note.md <<'PR-BODY'\ngit push\nPR-BODY"],
)
def test_a_command_that_does_not_push_reads_nothing(repo: Path, command: str) -> None:
    with guarded(repo, command, [READY]) as (proc, seen):
        pass
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    assert seen == []


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push origin",
        "git push -u origin HEAD",
        'git push -u origin "$(git branch --show-current)"',
        "git push -u origin $(git branch --show-current)",
        f"git push -f origin +{BRANCH}",
        f"git push origin main:{BRANCH}",
        f"git push origin HEAD:refs/heads/{BRANCH}",
        f"git push origin --delete {BRANCH}",
        "git -c core.hooksPath=/dev/null push -o ci.skip origin",
        "python -m pytest -q && git push",
        "git fetch origin main; git push 2>&1 | tail -5",
        "# it's ready\ngit push",
        "echo issue#72 && git push",
        "git commit -m \"$(cat <<'EOF'\nfix: don't \"quote\nEOF\n)\" && git push",
        "for i in 1 2 3; do git push && break; sleep 2; done",
        "if ! git push; then echo retry; fi",
        "GIT_TRACE=1 timeout 60 git push",
        "timeout -k 5 600 git push",
        'python3 -c "print(1 << shift)"\ngit push',
        "git add -A &&\\\n  git push",
        "git commit -m $'fix: it\\'s done' && git push",
        'git commit -m "$(printf "%s" "fix #307: x")" && git push',
        'git commit -m "$(printf \'%s\\n\\n%s\' "fix: don\'t" "body")" && git push',
        'git commit -m "$(echo "a) $(date)")" && git push',
        'git push origin "$(git rev-parse --abbrev-ref HEAD)"',
        "git push origin HEAD:$(git symbolic-ref --short HEAD)",
        "git push origin `git branch --show-current`",
        "env -u GITHUB_TOKEN git push",
        "time -p git push",
        "timeout 60 /usr/bin/git push",
        "t=$(echo ${title%%(*}); git push",
        "nice -n 10 git push",
    ],
)
def test_the_forms_of_a_push_to_the_current_issue_branch_are_blocked(repo: Path, command: str) -> None:
    with guarded(repo, command, [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr


@pytest.mark.parametrize("wrapping", SHELL_WRAPPINGS)
def test_a_wrapped_push_is_blocked(repo: Path, wrapping: str) -> None:
    with guarded(repo, wrapping.format("git push"), [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr


@pytest.mark.parametrize(
    "command",
    ["git push origin main", "git push origin HEAD:main", "git push origin v1.0.0", "git push --tags",
     "git push -u origin claude/issue-72-retry"],
)
def test_a_push_to_another_branch_reads_nothing(repo: Path, command: str) -> None:
    with guarded(repo, command, [READY]) as (proc, seen):
        pass
    assert (proc.returncode, proc.stderr) == (0, "")
    assert seen == []


@pytest.mark.parametrize("branch", ["main", "claude/brave-otter-x1y2z3"])
def test_a_push_from_another_branch_reads_nothing(tmp_path: Path, branch: str) -> None:
    with guarded(make_repo(tmp_path / "other", branch), "git push", [READY]) as (proc, seen):
        pass
    assert (proc.returncode, proc.stderr) == (0, "")
    assert seen == []


@pytest.mark.parametrize("command", ["cd {repo} && git push", "git -C {repo} push", "(cd {repo}; git push)", "pushd {repo} && git push"])
def test_the_directory_the_push_runs_in_decides_the_branch(tmp_path: Path, repo: Path, command: str) -> None:
    elsewhere = make_repo(tmp_path / "elsewhere", "main")
    with guarded(elsewhere, command.format(repo=repo), [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr


def test_popd_goes_back_to_the_directory_before_pushd(tmp_path: Path, repo: Path) -> None:
    other = make_repo(tmp_path / "other", "main")
    with guarded(repo, f"pushd {other} && ls; popd; git push", [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr
    with guarded(other, f"pushd {repo} && ls; popd; git push", [READY]) as (proc, seen):
        pass
    assert (proc.returncode, proc.stderr, seen) == (0, "", [])


@pytest.mark.parametrize("command", ["cd {other} | cat; git push", "true | cd {other}; git push", "cd {other} & git push"])
def test_a_cd_in_a_pipeline_or_in_the_background_does_not_move_the_push(tmp_path: Path, repo: Path, command: str) -> None:
    other = make_repo(tmp_path / "other", "main")
    with guarded(repo, command.format(other=other), [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr


def test_a_cd_inside_a_subshell_does_not_move_the_push_outside_it(tmp_path: Path, repo: Path) -> None:
    other = make_repo(tmp_path / "other", "main")
    with guarded(repo, f"(cd {other} && git status) && git push", [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr


def assert_passed_saying_it_could_not_check(proc: subprocess.CompletedProcess[str]) -> None:
    assert (proc.returncode, proc.stdout) == (1, ""), proc.stderr  # exit 1 は止めない（non-blocking）
    assert "guard-ready-push: PR の状態を確かめられませんでした" in proc.stderr


@pytest.mark.parametrize("failure", [{"issue_status": 500}, {"token": None}])
def test_an_unreadable_pr_state_does_not_block_and_says_so(repo: Path, failure: dict[str, Any]) -> None:
    with guarded(repo, "git push", [READY], **failure) as (proc, _seen):
        pass
    assert_passed_saying_it_could_not_check(proc)


@pytest.mark.parametrize(
    "command",
    ['cd "$WORKDIR" && git push', "cd /no/such/dir && git push", "git push nowhere " + BRANCH,
     # 閉じていない引用符は、その後ろを読めない
     "echo 'oops && git push", 'git commit -m "$(echo x && git push',
     # push 先が値の分からない式
     'BRANCH=main; git push origin "$BRANCH"', 'git push origin "HEAD:${BRANCH}"', "git push origin $(cat branch.txt)",
     "popd; git push"],
)
def test_a_push_whose_target_cannot_be_read_does_not_block_and_says_so(repo: Path, command: str) -> None:
    with guarded(repo, command, [READY]) as (proc, _seen):
        pass
    assert_passed_saying_it_could_not_check(proc)


@pytest.mark.parametrize(
    "command",
    ["gh api repos/o/r/issues/1/comments -F body=@note.md && git push",
     # gh api の門が読めないと言っても、push の門は働く
     "git push; echo 'gh api @"],
)
def test_the_gh_api_check_does_not_hide_the_push_check(repo: Path, command: str) -> None:
    with guarded(repo, command, [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr
    assert "push を止めました" in proc.stderr


def test_an_unreadable_push_does_not_hide_a_ready_one(repo: Path) -> None:
    with guarded(repo, f"git push nowhere {BRANCH}; git push", [READY]) as (proc, _seen):
        pass
    assert proc.returncode == 2, proc.stderr


@pytest.mark.parametrize("stdin", ["", "git push {not json", '["git push"]'])
def test_unreadable_input_is_fail_soft(stdin: str) -> None:
    proc = subprocess.run(["bash", str(HOOK)], input=stdin, capture_output=True, text=True, check=False, timeout=60)
    assert (proc.returncode, proc.stdout) == (0, "")


def test_without_python3_the_push_is_not_blocked_and_it_says_so(repo: Path, tmp_path: Path) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("bash", "cat", "dirname"):
        found = shutil.which(tool)
        assert found
        (bindir / tool).symlink_to(found)
    payload = json.dumps({"cwd": str(repo), "tool_input": {"command": "git push"}})
    proc = subprocess.run([str(bindir / "bash"), str(HOOK)], input=payload, capture_output=True, text=True, check=False,
                          env={"PATH": str(bindir)}, timeout=60)
    assert_passed_saying_it_could_not_check(proc)
