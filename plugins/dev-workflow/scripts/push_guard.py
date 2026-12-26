"""`git push` の直前に、push 先の PR が ready かを調べる（hooks/impl/guard-ready-push.sh が呼ぶ）。

`python3 -m push_guard` は PreToolUse の JSON を標準入力から読む。止める対象なら `owner/repo PR番号 ブランチ` を標準出力へ 1 行出し、対象でなければ
何も出さない（どちらも exit 0）。状態を確かめられないときは理由を標準エラーに出して exit 1。止めるかどうかの文面は呼び手が持つ。

コマンドは実行せず、字面から読む（読み取りは `shell_calls`）。GitHub を読むのは、push 先が `claude/issue-<番号>` と分かったときだけ。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass

from session_closeout.bundles import issue_of, repo_from_remote_url
from session_closeout.github import from_env
from shell_calls import calls, resolved

# 値を次の語で取るオプション。
_GIT_VALUE_OPTIONS = frozenset({"-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})
_PUSH_VALUE_OPTIONS = frozenset({"-o", "--push-option", "--repo", "--receive-pack", "--exec"})
# 現在のブランチ名を返すと分かるコマンド置換。`HEAD` と読み替える。
_CURRENT = r"git (?:branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)"
_CURRENT_BRANCH = re.compile(rf"\$\({_CURRENT}\)|`{_CURRENT}`")


@dataclass(frozen=True)
class Push:
    directory: str | None  # push を実行する作業ディレクトリ。字面から決まらなければ None
    args: list[str]  # `push` の後ろの語


def _pushes(command: str, cwd: str) -> Iterator[Push]:
    """コマンドに書かれた `git push` を、それぞれの作業ディレクトリと一緒に返す。"""
    for call in calls(_CURRENT_BRANCH.sub("HEAD", command), "git", cwd):
        here, args, i = call.directory, call.args, 0
        while i < len(args) and args[i].startswith("-"):
            if args[i] == "-C" and i + 1 < len(args):
                here = resolved(here, args[i + 1])
                i += 1
            elif args[i] in _GIT_VALUE_OPTIONS:
                i += 1
            i += 1
        if args[i:i + 1] == ["push"]:
            yield Push(here, args[i + 1:])


def _git(directory: str | None, *args: str) -> str:
    """`git -C directory ...` の出力。ディレクトリが決まらない・git が失敗したときは例外。"""
    if directory is None:
        raise ValueError("push を実行するディレクトリをコマンドから読めません")
    proc = subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ValueError(f"git {' '.join(args)} が失敗しました（{directory}）: {proc.stderr.strip()}")
    return proc.stdout.strip()


def _current_branch(directory: str | None) -> str:
    """現在のブランチ。detached HEAD なら空文字。"""
    _git(directory, "rev-parse", "--git-dir")  # リポでなければここで失敗させる
    try:
        return _git(directory, "symbolic-ref", "--short", "-q", "HEAD")
    except ValueError:
        return ""


def _destinations(push: Push) -> tuple[str, list[str]]:
    """push 先の remote と、書き換えるブランチ名。"""
    positional: list[str] = []
    flags: set[str] = set()
    args = iter(push.args)
    for arg in args:
        if arg.startswith("-"):
            flags.add(arg)
            if arg in _PUSH_VALUE_OPTIONS:
                next(args, None)
        else:
            positional.append(arg)
    remote, refspecs = (positional[0], positional[1:]) if positional else ("origin", [])
    if not refspecs:
        return remote, [] if "--tags" in flags else [_current_branch(push.directory)]
    branches = []
    for refspec in refspecs:
        destination = refspec.removeprefix("+").split(":")[-1].removeprefix("refs/heads/")
        if "$" in destination or "`" in destination:
            raise ValueError(f"push 先の `{destination}` の値をコマンドから読めません")
        if destination in ("HEAD", "@"):
            destination = _current_branch(push.directory)
        branches.append(destination)
    return remote, branches


def _repo(push: Push, remote: str) -> str:
    url = remote if ":" in remote or "/" in remote else _git(push.directory, "remote", "get-url", "--push", remote)
    return repo_from_remote_url(url)


@dataclass(frozen=True)
class ReadyPull:
    repo: str  # owner/repo
    number: int
    branch: str


def ready_pull(command: str, cwd: str) -> ReadyPull | None:
    """push 先の ready の PR。無ければ None。確かめられなかった push があり、ready の PR も無ければ例外。"""
    failure: Exception | None = None
    for push in _pushes(command, cwd):
        try:
            remote, branches = _destinations(push)
            for branch in branches:
                issue = issue_of(branch)
                if issue is None:
                    continue
                repo = _repo(push, remote)
                for pr in from_env(repo).issue(issue).prs:
                    if pr.state == "open" and not pr.draft:
                        return ReadyPull(repo, pr.number, branch)
        except (OSError, ValueError) as e:
            failure = e
    if failure:
        raise failure
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        command = event["tool_input"]["command"]
        cwd = event["cwd"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return 0
    try:
        found = ready_pull(command, cwd)
    except Exception as e:  # どの失敗でも push は止めない
        print(f"guard-ready-push: PR の状態を確かめられませんでした ({type(e).__name__}: {e})。push は止めません。", file=sys.stderr)
        return 1
    if found:
        print(found.repo, found.number, found.branch)
    return 0


if __name__ == "__main__":
    sys.exit(main())
