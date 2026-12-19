"""PostToolUse の入力から、PR を作ったか・head は何かを読む。

- MCP の `create_pull_request`: `tool_input.head`、無ければ応答の `head.ref`。
- Bash: `gh api repos/<o>/<r>/pulls` の POST（または -f/-F/--field/--raw-field/--input 付き）。head は
  コマンドの `head=`、`--input` のファイル、`--input -` の heredoc 本文、作成された PR の応答の順に読む。

規則の経緯（旧 hook `pr-review-dispatch.sh` から引き継いだもの。形はすべて tests/test_pr_creation.py の表で固定してある）:

- #74: GitHub MCP が使えない環境では PR を `gh api` で作る。Bash の入力でも作成を拾う。
- #116: heredoc の演算子と本文を除き、行継続をつないだ 1 行ずつを見る。改行区切りの 2 行目以降や先行する heredoc の後ろの
  `gh api` も作成と見なし、heredoc 本文の中の `gh api …/pulls` や `"head"` は拾わない。
  head の本文は、それを開いた行（`--input -`）のものだけを読む。
- #146（B1）: `head="$BR"` の `$BR` は変数の名前でありブランチ名ではない。値に `$`・バッククォートを含む head は、
  どの経路（`head=`・`--input` のファイル・heredoc 本文）でも読めない扱いにして、応答の確認へ回す。
- 作成に失敗した応答（HTTP 4xx/5xx、number の無い message だけの JSON）は作成と見なさない。

heredoc の中（Python の `subprocess` など）から呼んだ形: 本文は任意のプログラムで、引数を静的には読めない。本文に
`gh api …/pulls` の行があり、応答が作成された PR（number を持つ JSON か `/pull/<N>` の URL）を示すときだけ作成と見なす。
head は応答、無ければ本文の `claude/issue-<N>`。応答が作成を示さなければ、本文に文字列があるだけでは拾わない。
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
_FIELD_FLAGS = frozenset({"-f", "-F", "--field", "--raw-field"})
_VALUE_FLAGS = frozenset({"-H", "--header", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"})
_ENDPOINT = re.compile(r"/?repos/[^/\s]+/[^/\s]+/pulls")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_HEREDOC = re.compile(r"""<<-?[ \t]*('[A-Za-z_][A-Za-z0-9_]*'|"[A-Za-z_][A-Za-z0-9_]*"|\\?[A-Za-z_][A-Za-z0-9_]*)""")
_BODY_HEAD = re.compile(r'"head"\s*:\s*"([^"]+)"')
_ISSUE_BRANCH = re.compile(r"claude/issue-(\d+)")
_BODY_CALL = re.compile(r"\bgh\b[^\n]*\bapi\b[^\n]*/?repos/[^/\s'\"]+/[^/\s'\"]+/pulls(?![\w/])")
_BODY_ISSUE_HEAD = re.compile(r"claude/issue-\d+")
_PR_URL = re.compile(r"/pull/\d+")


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
    if creation is None:
        return _creation_in_heredoc_body(command, tool_response)
    if _failed(tool_response):
        return None
    head = _head_from_command(creation, cwd, read_file)
    return PrCreation(head=head if head else _head_from_response(tool_response))


# --- コマンドの読み取り ---


def _creation_in_heredoc_body(command: str, response: Any) -> PrCreation | None:
    """Python などの heredoc の本文から `gh api …/pulls` を呼んだ形。本文は静的には読めないので、作成されたと応答が示すときだけ拾う。

    本文に呼び出し（`gh`・`api`・`…/pulls` が同じ行）があり、応答が作成された PR（number を持つ JSON か `/pull/<N>` の URL）を
    示し、失敗でないとき。head は応答、無ければ本文の `claude/issue-<N>`。
    """
    if _failed(response) or not any(_BODY_CALL.search(b) for _, bodies in _logical_lines(command) for b in bodies):
        return None
    text = _response_text(response) or ""
    head = _head_from_response(response)
    if head is None and not (_PR_URL.search(text) or '"number"' in text):
        return None
    if head is None:
        head = next((m.group(0) for _, bodies in _logical_lines(command) for b in bodies if (m := _BODY_ISSUE_HEAD.search(b))), None)
    return PrCreation(head=head)


@dataclass(frozen=True)
class _Creation:
    """`gh api …/pulls` の 1 回の呼び出しを、引数の 1 回の走査で読んだ結果。"""

    is_creation: bool
    head_field: str | None  # -f head=… の値
    input_target: str | None  # --input の値（`-` は標準入力）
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
            if creation := _read_call(args, bodies):
                return creation
    return None


def _flag(arg: str) -> tuple[str, str | None]:
    """`--name=value` を (name, value) に分ける。`=` の無い引数は (arg, None)。短い `-X=…` も同じ。"""
    name, eq, inline = arg.partition("=")
    return (name, inline) if eq and name.startswith("-") else (arg, None)


def _read_call(args: list[str], bodies: list[str]) -> _Creation | None:
    """1 回の走査で endpoint・method・field・input をまとめて読み、作成なら `_Creation`、そうでなければ None。"""
    endpoint = method = head_field = input_target = None
    has_field = False
    i = 0
    while i < len(args):
        name, inline = _flag(args[i])
        takes_value = name in ({"-X", "--method", "--input"} | _FIELD_FLAGS | _VALUE_FLAGS)
        if takes_value:
            value = inline if inline is not None else (args[i + 1] if i + 1 < len(args) else "")
            i += 1 if inline is not None else 2
            if name in ("-X", "--method"):
                method = method or value
            elif name == "--input":
                has_field, input_target = True, input_target or value
            elif name in _FIELD_FLAGS:
                has_field = True
                if value.startswith("head=") and head_field is None:
                    head_field = value[len("head="):]
        else:
            if endpoint is None and _ENDPOINT.fullmatch(args[i]):
                endpoint = args[i]
            i += 1
    if endpoint is None:
        return None
    created = method.upper() == "POST" if method else has_field
    return _Creation(created, head_field, input_target, bodies) if created else None


def _readable(head: str | None) -> str | None:
    """変数展開・コマンド置換（`$BR`・`…`）は値ではなく名前なので、コマンドからは読めない扱いにして応答へ落とす（B1）。"""
    return None if not head or "$" in head or "`" in head else head


def _head_from_command(creation: _Creation, cwd: str, read_file: ReadFile) -> str | None:
    if creation.head_field is not None:
        return _readable(creation.head_field)
    target = creation.input_target
    if target is None:
        return None
    if target == "-":
        return _readable(next((m.group(1) for body in creation.bodies if (m := _BODY_HEAD.search(body))), None))
    text = read_file(target if posixpath.isabs(target) else posixpath.join(cwd, target))
    return _readable(_head_ref(_loads(text))) if text is not None else None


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
