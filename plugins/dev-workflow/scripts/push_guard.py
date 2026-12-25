"""`git push` の直前に、push 先の PR が ready かを調べる（hooks/impl/guard-ready-push.sh が呼ぶ）。

`python3 -m push_guard` は PreToolUse の JSON を標準入力から読む。止める対象なら `owner/repo PR番号 ブランチ` を標準出力へ 1 行出し、対象でなければ
何も出さない（どちらも exit 0）。状態を確かめられないときは理由を標準エラーに出して exit 1。止めるかどうかの文面は呼び手が持つ。

コマンドは実行せず、字面から読む。GitHub を読むのは、push 先が `claude/issue-<番号>` と分かったときだけ。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass

from session_closeout.bundles import issue_of, repo_from_remote_url
from session_closeout.github import from_env

_HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*\\?(['\"]?)([A-Za-z_]\w*)\1")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=.*", re.DOTALL)
# コマンドの前に置ける語。続く語がコマンドになる。
_PREFIXES = frozenset({"!", "{", "if", "then", "elif", "else", "while", "until", "do", "time", "nohup", "env", "command", "exec"})
# 値を次の語で取るオプション。
_GIT_VALUE_OPTIONS = frozenset({"-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})
_PUSH_VALUE_OPTIONS = frozenset({"-o", "--push-option", "--repo", "--receive-pack", "--exec"})


def _without_heredocs(command: str) -> str:
    """heredoc の本文の行を落とす（本文の中の語はコマンドではなく、引用符が閉じないこともある）。"""
    lines = command.split("\n")
    kept: list[str] = []
    delimiters: list[str] = []
    for number, line in enumerate(lines):
        if delimiters:
            if line.strip() == delimiters[0]:
                delimiters.pop(0)
            continue
        kept.append(line)
        # 閉じる行が後ろに無いものは heredoc と読まない（シフト演算などの `<<`）
        rest = {later.strip() for later in lines[number + 1:]}
        delimiters = [m.group(2) for m in _HEREDOC.finditer(line) if m.group(2) in rest]
    return "\n".join(kept)


def _commands(command: str) -> Iterator[list[str] | str]:
    """単純コマンドの語の列と、サブシェルの開き閉じ（`(` / `)`）を、書いた順に返す。リダイレクトとコメントは落とす。"""
    text = _without_heredocs(command).replace("\\\n", "")
    words: list[str] = []
    word: str | None = None
    redirected = False  # 次の語はリダイレクト先
    i = 0

    def end_word() -> None:
        nonlocal word, redirected
        if word is None:
            return
        if not redirected:
            words.append(word)
        word, redirected = None, False

    while i < len(text):
        c = text[i]
        if c == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end
            word = (word or "") + text[i + 1:end]
            i = end
        elif c == '"':
            word = word or ""
            i += 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\" and text[i + 1:i + 2] in ('"', "\\", "$", "`"):
                    i += 1
                word += text[i]
                i += 1
        elif c == "\\":
            word = (word or "") + text[i + 1:i + 2]
            i += 1
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = (len(text) if end < 0 else end) - 1
        elif c in " \t\r":
            end_word()
        elif c in "<>" or text[i:i + 2] == "&>":
            if word is not None and word.isdigit():  # `2>` の番号は語にしない
                word = None
            end_word()
            while text[i + 1:i + 2] in (">", "&", "|", "<"):
                i += 1
            redirected = True
        elif c in ";&|()\n":
            end_word()
            if words:
                yield words
                words = []
            if c in "()":
                yield c
        else:
            word = (word or "") + c
        i += 1
    end_word()
    if words:
        yield words


@dataclass(frozen=True)
class Push:
    directory: str | None  # push を実行する作業ディレクトリ。字面から決まらなければ None
    args: list[str]  # `push` の後ろの語


def _moved(directory: str | None, path: str) -> str | None:
    """`directory` から `path` へ移った先。変数などで字面から決まらなければ None。"""
    if "$" in path or "`" in path or path == "-":
        return None
    path = os.path.expanduser(path)
    if os.path.isabs(path):
        return path
    return None if directory is None else os.path.join(directory, path)


def _pushes(command: str, cwd: str) -> Iterator[Push]:
    """コマンドに書かれた `git push` を、それぞれの作業ディレクトリと一緒に返す。"""
    directory: str | None = cwd
    outer: list[str | None] = []  # サブシェルに入る前のディレクトリ
    for words in _commands(command):
        if words == "(":
            outer.append(directory)
            continue
        if words == ")":
            directory = outer.pop() if outer else directory
            continue
        rest = list(words)
        while rest and (rest[0] in _PREFIXES or _ASSIGNMENT.fullmatch(rest[0])):
            rest.pop(0)
        if rest[:1] == ["timeout"] and "git" in rest:
            rest = rest[rest.index("git"):]  # timeout はオプションと秒数の後ろにコマンドが来る
        if not rest:
            continue
        if rest[0] in ("cd", "pushd"):
            paths = [w for w in rest[1:] if w == "-" or not w.startswith("-")]
            directory = _moved(directory, paths[0] if paths else "~")
            continue
        if os.path.basename(rest[0]) != "git":
            continue
        here, i = directory, 1
        while i < len(rest) and rest[i].startswith("-"):
            if rest[i] == "-C" and i + 1 < len(rest):
                here = _moved(here, rest[i + 1])
                i += 1
            elif rest[i] in _GIT_VALUE_OPTIONS:
                i += 1
            i += 1
        if rest[i:i + 1] == ["push"]:
            yield Push(here, rest[i + 1:])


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
        if destination in ("HEAD", "@") or "$" in destination or "`" in destination:  # 実行前に値が分からないものは現在のブランチと読む
            destination = _current_branch(push.directory)
        branches.append(destination)
    return remote, branches


def _repo(push: Push, remote: str) -> str:
    url = remote if ":" in remote or "/" in remote else _git(push.directory, "remote", "get-url", "--push", remote)
    return repo_from_remote_url(url)


def ready_pull(command: str, cwd: str) -> str | None:
    """止める対象の `owner/repo PR番号 ブランチ`。無ければ None。確かめられなかった push があり、止める対象も無ければ例外。"""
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
                        return f"{repo} {pr.number} {branch}"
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
        print(found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
