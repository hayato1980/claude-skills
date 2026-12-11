"""PostToolUse の入力から、PR を作ったか・head は何かを読む。

- MCP の `create_pull_request`: `tool_input.head`、無ければ応答の `head.ref`。
- Bash: `gh api repos/<o>/<r>/pulls` の POST（または -f/-F/--field/--raw-field/--input 付き）。head は
  コマンドの `head=`、`--input` のファイル、`--input -` の heredoc 本文、作成された PR の応答の順に読む。
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from session_closeout import results

MCP_CREATE = "mcp__github__create_pull_request"
_FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field")
_VALUE_FLAGS = frozenset({"-H", "--header", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"})
_ENDPOINT = re.compile(r"/?repos/[^/\s]+/[^/\s]+/pulls")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_HEREDOC = re.compile(r"""<<-?[ \t]*('[A-Za-z_][A-Za-z0-9_]*'|"[A-Za-z_][A-Za-z0-9_]*"|\\?[A-Za-z_][A-Za-z0-9_]*)""")
_BODY_HEAD = re.compile(r'"head"\s*:\s*"([^"]+)"')
_ISSUE_BRANCH = re.compile(r"claude/issue-(\d+)")


@dataclass(frozen=True)
class PrCreation:
    head: str | None  # None = 作成はしたが head が読めない


ReadFile = Callable[[str], "str | None"]


def issue_of(head: str | None) -> int | None:
    """`claude/issue-<N>`（`owner:` 付きも可）なら N。"""
    if not head:
        return None
    m = _ISSUE_BRANCH.fullmatch(head.split(":", 1)[-1])
    return int(m.group(1)) if m else None


def detect(tool_name: str, tool_input: Any, tool_response: Any, *, cwd: str, read_file: ReadFile) -> PrCreation | None:
    """PR の作成なら `PrCreation`。作成でない・失敗した呼び出しなら None。`read_file` は `--input` のファイルを読む（読めなければ None）。"""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == MCP_CREATE:
        head = tool_input.get("head")
        return PrCreation(head=head if isinstance(head, str) and head else _head_from_response(tool_response))
    if tool_name != "Bash":
        return None
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None
    try:
        creation = _creation_in(command)
    except ValueError:
        # 閉じていない引用などでコマンドが読めない。コマンドだけでは作成とみなさず、応答に作成された PR が写っているかで決める。
        head = _head_from_response(tool_response)
        return None if _failed(tool_response) or head is None else PrCreation(head=head)
    if creation is None or _failed(tool_response):
        return None
    head = _head_from_command(creation, cwd, read_file)
    return PrCreation(head=head if head else _head_from_response(tool_response))


# --- コマンドの読み取り ---


@dataclass(frozen=True)
class _Creation:
    args: list[str]  # `api` の後ろの引数
    bodies: list[str]  # その行が開いた heredoc の本文


def _logical_lines(command: str) -> list[tuple[str, list[str]]]:
    """heredoc の演算子と本文を除き、行継続をつないだ行。本文はそれを開いた行に結び付ける。"""
    out: list[tuple[str, list[str]]] = []
    pending: list[str] = []  # 閉じ待ちの heredoc の目印
    current = ""
    owner: list[str] = []  # いま本文を読んでいる heredoc を開いた行の本文の置き場
    body: list[str] = []
    for line in command.split("\n"):
        if pending:
            if line == pending[0] or line.lstrip(" \t") == pending[0]:
                pending.pop(0)
                owner.append("\n".join(body))
                body = []
            else:
                body.append(line)
            continue
        text = line.replace("<<<", "   ")
        opened = []
        while m := _HEREDOC.search(text):
            opened.append(m.group(1).strip("'\"\\"))
            text = text[: m.start()] + text[m.end():]
        if text.endswith("\\") and not opened:
            current += text[:-1] + " "
            continue
        owner = []
        out.append((current + text, owner))
        current = ""
        pending = opened
    if current:
        out.append((current, []))
    if pending:  # 閉じていない heredoc: 読めた分までを本文とする
        owner.append("\n".join(body))
    return out


def _simple_commands(line: str) -> list[list[str]]:
    """1 行を `; & | ( )` で単純コマンドに分ける。閉じていない引用は ValueError。"""
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    commands: list[list[str]] = [[]]
    for token in lex:
        if token and set(token) <= set(";&|()"):
            commands.append([])
        else:
            commands[-1].append(token)
    return [c for c in commands if c]


def _creation_in(command: str) -> _Creation | None:
    """`gh api …/pulls` の作成の呼び出しのうち最初のもの。無ければ None。引用が閉じていなければ ValueError。"""
    for line, bodies in _logical_lines(command):
        for tokens in _simple_commands(line):
            i = 0
            while i < len(tokens) and _ASSIGN.match(tokens[i]):
                i += 1
            if tokens[i : i + 2] != ["gh", "api"]:
                continue
            args = [t for t in tokens[i + 2 :] if not set(t) <= set("<>")]
            if _is_creation(args):
                return _Creation(args=args, bodies=bodies)
    return None


def _is_creation(args: list[str]) -> bool:
    endpoint = method = None
    has_field = False
    i = 0
    while i < len(args):
        arg = args[i]
        value = args[i + 1] if i + 1 < len(args) else ""
        if arg in ("-X", "--method"):
            method = method or value
            i += 2
        elif arg.startswith(("--method=", "-X=")):
            method = method or arg.split("=", 1)[1]
            i += 1
        elif arg in _FIELD_FLAGS or arg == "--input":
            has_field = True
            i += 2
        elif arg.startswith(("--field=", "--raw-field=", "--input=")):
            has_field = True
            i += 1
        elif arg in _VALUE_FLAGS:
            i += 2
        else:
            if endpoint is None and _ENDPOINT.fullmatch(arg):
                endpoint = arg
            i += 1
    if endpoint is None:
        return False
    return method.upper() == "POST" if method else has_field


def _field_values(args: list[str]) -> list[str]:
    values: list[str] = []
    for i, arg in enumerate(args):
        if arg in _FIELD_FLAGS and i + 1 < len(args):
            values.append(args[i + 1])
        elif arg.startswith(("--field=", "--raw-field=")):
            values.append(arg.split("=", 1)[1])
    return values


def _input_target(args: list[str]) -> str | None:
    for i, arg in enumerate(args):
        if arg == "--input" and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith("--input="):
            return arg.split("=", 1)[1]
    return None


def _head_from_command(creation: _Creation, cwd: str, read_file: ReadFile) -> str | None:
    for value in _field_values(creation.args):
        if value.startswith("head="):
            head = value[len("head="):]
            # 変数展開・コマンド置換は値ではなく名前なので、コマンドからは読めない扱いにして応答へ落とす。
            return None if "$" in head or "`" in head else head or None
    target = _input_target(creation.args)
    if target is None:
        return None
    if target == "-":
        for body in creation.bodies:
            if m := _BODY_HEAD.search(body):
                return m.group(1)
        return None
    text = read_file(target if posixpath.isabs(target) else posixpath.join(cwd, target))
    return _head_ref(_loads(text)) if text is not None else None


# --- 応答の読み取り ---


def _loads(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _head_ref(body: Any) -> str | None:
    head = body.get("head") if isinstance(body, dict) else None
    if isinstance(head, dict):
        head = head.get("ref")
    return head if isinstance(head, str) and head else None


def _response_text(response: Any) -> str | None:
    if response is None:
        return None
    if isinstance(response, dict) and isinstance(response.get("stdout"), str):
        return response["stdout"]
    return response if isinstance(response, str) else json.dumps(response)


def _head_from_response(response: Any) -> str | None:
    text = _response_text(response)
    if text is None:
        return None
    try:
        return _head_ref(results.payload(text))
    except ValueError:
        return None


def _failed(response: Any) -> bool:
    """gh の失敗（stderr の HTTP 4xx/5xx、または number の無い `message` だけの JSON）。"""
    if isinstance(response, dict) and re.search(r"HTTP [45][0-9]{2}", str(response.get("stderr") or "")):
        return True
    text = _response_text(response)
    body = _loads(text) if text else None
    return isinstance(body, dict) and "message" in body and "number" not in body
