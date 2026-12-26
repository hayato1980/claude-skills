"""`git push` の直前に、push 先の PR が ready かを調べる（hooks/impl/guard-ready-push.sh が呼ぶ）。

`python3 -m push_guard` は PreToolUse の JSON を標準入力から読む。止める対象なら `owner/repo PR番号 ブランチ` を標準出力へ 1 行出し、対象でなければ
何も出さない（どちらも exit 0）。状態を確かめられないときは理由を標準エラーに出して exit 1。止めるかどうかの文面は呼び手が持つ。

コマンドは実行せず、字面から読む。GitHub を読むのは、push 先が `claude/issue-<番号>` と分かったときだけ。
`pr_creation/detect.py` の読み取りを使わないのは、あちらは行ごとに shlex で割るので、ここで要るコマンド全体の読み（引用符を含むコメント、
行をまたぐ `$(…)`、`cd` とサブシェル）ができないため。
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
_KEYWORDS = frozenset({"!", "{", "if", "then", "elif", "else", "while", "until", "do"})
# 後ろにコマンドを取るコマンド。オプションや秒数の形はそれぞれなので、後ろの最初の `git` をコマンドと読む。
_WRAPPERS = frozenset({"command", "env", "exec", "nice", "nohup", "stdbuf", "sudo", "time", "timeout"})
# 値を次の語で取るオプション。
_GIT_VALUE_OPTIONS = frozenset({"-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})
_PUSH_VALUE_OPTIONS = frozenset({"-o", "--push-option", "--repo", "--receive-pack", "--exec"})
# 現在のブランチ名を返すと分かるコマンド置換。`HEAD` と読み替える。
_CURRENT = r"git (?:branch --show-current|rev-parse --abbrev-ref HEAD|symbolic-ref --short HEAD)"
_CURRENT_BRANCH = re.compile(rf"\$\({_CURRENT}\)|`{_CURRENT}`")
_CLOSERS = {"'": "'", '"': '"', "$'": "'", "$(": ")", "(": ")"}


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


def _opened(text: str, i: int, inside: str) -> str | None:
    """`inside` の中の位置 `i` で始まる引用や括弧。始まらなければ None。"""
    if inside in ("'", "$'"):
        return None
    if text.startswith("$(", i):
        return "$("
    if inside == '"':  # 二重引用符の中の引用符と括弧は、ただの文字
        return None
    if text.startswith("$'", i):
        return "$'"
    return text[i] if text[i] in "'\"(" else None


def _closing(text: str, start: int, opener: str) -> int:
    """位置 `start` の `opener` を閉じる文字の位置。入れ子を飛ばして探し、閉じていなければ `ValueError`。"""
    i = start + len(opener)
    while i < len(text):
        if text[i] == _CLOSERS[opener]:
            return i
        if text[i] == "\\" and opener != "'":
            i += 2
            continue
        if inner := _opened(text, i, opener):
            i = _closing(text, i, inner)
        i += 1
    raise ValueError(f"コマンドの `{opener}` が閉じていません")


def _commands(command: str) -> Iterator[list[str] | str]:
    """単純コマンドの語の列と、サブシェルの開き閉じ（`(` / `)`）を、書いた順に返す。リダイレクトとコメントは落とす。
    引用が閉じていなければ、そこで `ValueError`。"""
    text = _without_heredocs(command).replace("\\\n", "")
    text = _CURRENT_BRANCH.sub("HEAD", text)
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
        if c == "'" or text.startswith("$'", i):
            opener = "'" if c == "'" else "$'"
            end = _closing(text, i, opener)
            word = (word or "") + text[i + len(opener):end]
            i = end
        elif c == '"':
            end = _closing(text, i, c)
            word = (word or "") + re.sub(r'\\(["\\$`])', r"\1", text[i + 1:end])
            i = end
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
    pushed: list[str | None] = []  # pushd で積んだディレクトリ
    outer: list[tuple[str | None, list[str | None]]] = []  # サブシェルに入る前の状態
    for words in _commands(command):
        if words == "(":
            outer.append((directory, list(pushed)))
            continue
        if words == ")":
            if outer:
                directory, pushed = outer.pop()
            continue
        rest = list(words)
        while rest and (rest[0] in _KEYWORDS or _ASSIGNMENT.fullmatch(rest[0])):
            rest.pop(0)
        if rest and rest[0] in _WRAPPERS:
            rest = next((rest[n:] for n, w in enumerate(rest) if os.path.basename(w) == "git"), [])
        if not rest:
            continue
        if rest[0] == "popd":
            directory = pushed.pop() if pushed else None
            continue
        if rest[0] in ("cd", "pushd"):
            paths = [w for w in rest[1:] if w == "-" or not w.startswith("-")]
            if rest[0] == "pushd":
                pushed.append(directory)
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
