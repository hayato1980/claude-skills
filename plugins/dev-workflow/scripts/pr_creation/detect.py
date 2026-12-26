"""PostToolUse の入力から、PR を作ったか・head は何か・どのリポの何番かを読む。

- MCP の `create_pull_request`: `tool_input.head`、無ければ応答の `head.ref`。
- Bash: `gh api repos/<o>/<r>/pulls` の POST（または -f/-F/--field/--raw-field/--input 付き）。head は
  コマンドの `head=`、`--input` のファイル、`--input -` の heredoc 本文、作成された PR の応答の順に読む。コマンド文字列の読み方は
  `shell_calls` が持つ。`--input` の相対パスは、呼び出しの作業ディレクトリ（`cd` の後）から読む。

作った PR の owner/repo と番号: 応答に PR の URL（`https://github.com/<o>/<r>/pull/<N>`）があれば両方ともそこから読む。JSON の
オブジェクトなら `html_url`・`url` の値、そうでなければ URL だけの行（`--jq .html_url`。行が違う PR を指し合うときは読まない）。
URL が無ければ、番号は JSON の `number`、リポは MCP の `owner`・`repo` か Bash のエンドポイントから読む。変数・`{owner}` の
エンドポイントはリポが読めないので、`gh` がリポを解決する呼び出しの作業ディレクトリ（`cd` の後）を `directory` に残す。

途中経過の印: 題が `WIP_MARK`（`[WIP]`。大文字・先頭・角括弧つき。印はこの 1 つだけ）で始まる PR は、途中経過の draft として
`PrCreation.wip` を立てる。題は head と同じ経路（`title=`・`--input` のファイル・heredoc 本文・応答）で読み、読めなければ印なしとして扱う。

規則の経緯（旧 hook `pr-review-dispatch.sh` から引き継いだもの。形はすべて tests/test_pr_creation.py の表で固定してある）:

- #74: GitHub MCP が使えない環境では PR を `gh api` で作る。Bash の入力でも作成を拾う。
- #116: 改行区切りの 2 行目以降や先行する heredoc の後ろの `gh api` も作成と見なし、heredoc 本文の中の `gh api …/pulls` や
  `"head"` は拾わない。head の本文は、その呼び出し（`--input -`）とパイプの上流が開いた heredoc だけを読む。
- #146（B1）: `head="$BR"` の `$BR` は変数の名前でありブランチ名ではない。値に `$`・バッククォートを含む head は、
  どの経路（`head=`・`--input` のファイル・heredoc 本文）でも読めない扱いにして、応答の確認へ回す。
- 応答に作成された PR（`number` と head を持つ単一のオブジェクト）があれば作成。無ければ、失敗した応答（stderr の HTTP 4xx/5xx、
  stdout・文字列の応答の gh のエラー行、number の無い message だけの JSON）は作成と見なさない。
- バックグラウンドへ回った呼び出し（`backgroundTaskId` のある応答）は、まだ結果が無いので作成と見なさない。

コマンド行から読めない形（Python の heredoc の中や `python -c` から呼ぶなど）: コマンド全体に
`…/pulls` のエンドポイントがあり、応答が作成された PR（`number` と head を持つ単一のオブジェクト）のときだけ作成と見なす。
head は応答から読む。スクリプトのファイルから実行する形・エンドポイントを変数に入れた形は、コマンドに文字列が無いので拾えない。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from session_closeout import results
from shell_calls import Call, calls, resolved

MCP_CREATE = "mcp__github__create_pull_request"
_FIELD_FLAGS = frozenset({"-f", "-F", "--field", "--raw-field"})
_VALUE_FLAGS = frozenset({"-H", "--header", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"})
_ENDPOINT = re.compile(r"/?repos/[^/\s]+/[^/\s]+/pulls(?:\?\S*)?")
_REPO_IN_ENDPOINT = re.compile(r"/?repos/([\w.-]+/[\w.-]+)/pulls")
_PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/([0-9]+)")
WIP_MARK = "[WIP]"
_ENDPOINT_IN_TEXT = re.compile(_ENDPOINT.pattern + r"(?![\w/])")
_HTTP_ERROR = r"HTTP [45][0-9]{2}"
# gh のエラー行。`2>&1` では応答の JSON と同じ行に続くので、行頭には固定しない。
_GH_ERROR = re.compile(rf"\bgh: (?:[^\n]*\({_HTTP_ERROR}\)|{_HTTP_ERROR})")
_JSON_START = re.compile(r"[{\[]")


@dataclass(frozen=True)
class PrCreation:
    head: str | None  # None = 作成はしたが head が読めない
    wip: bool = False  # 題が `WIP_MARK` で始まる（途中経過の draft）
    repo: str | None = None  # 作った先の owner/repo
    number: int | None = None  # 作った PR の番号
    directory: str | None = None  # repo が読めない Bash の呼び出しだけ: その作業ディレクトリ


ReadFile = Callable[[str], "str | None"]


def detect(tool_name: str, tool_input: Any, tool_response: Any, *, cwd: str, read_file: ReadFile) -> PrCreation | None:
    """PR の作成なら `PrCreation`。作成でない・失敗した呼び出しなら None。`read_file` は `--input` のファイルを読む（読めなければ None）。"""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == MCP_CREATE:
        head, title = tool_input.get("head"), tool_input.get("title")
        owner, name = tool_input.get("owner"), tool_input.get("repo")
        repo = f"{owner}/{name}" if isinstance(owner, str) and isinstance(name, str) else None
        return _created(head if isinstance(head, str) else None, title if isinstance(title, str) else None, tool_response, repo)
    if tool_name != "Bash":
        return None
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None
    try:
        creation = _creation_in(command, cwd)
    except ValueError:
        # 閉じていない引用などでコマンドが読めない。コマンドだけでは作成とみなさず、応答に作成された PR が写っているかで決める。
        return None if _failed_or_pending(tool_response) or _head_from_response(tool_response) is None else _created(None, None, tool_response)
    if creation is None:
        return _creation_in_unparsed_command(command, tool_response)
    if not creation.is_creation or _failed_or_pending(tool_response):
        return None
    return _created(_readable(_from_command(creation, "head", _head_ref, read_file)),
                    _from_command(creation, "title", _title_text, read_file), tool_response,
                    _repo_of(creation.endpoint), creation.directory)


def _repo_of(endpoint: str) -> str | None:
    m = _REPO_IN_ENDPOINT.match(endpoint)
    return m.group(1) if m else None


def _created(head: str | None, title: str | None, response: Any, repo: str | None = None,
             directory: str | None = None) -> PrCreation:
    """コマンド（または MCP の入力）から読めた head・題を優先し、空・読めなければ応答で補う。head・題の空の扱いはここで 1 つにそろえる。
    リポと番号は、応答の URL を優先する。"""
    url_repo, number = _pr_from_response(response)
    repo = url_repo or repo
    return PrCreation(head=head or _head_from_response(response), wip=_marked(title or _title_from_response(response)),
                      repo=repo, number=number, directory=None if repo else directory)


# --- コマンドの読み取り ---


def _creation_in_unparsed_command(command: str, response: Any) -> PrCreation | None:
    """module docstring の「コマンド行から読めない形」。"""
    endpoint = _ENDPOINT_IN_TEXT.search(command)
    if not endpoint:
        return None
    head = _created_pr_head(response)
    return _created(head, None, response, _repo_of(endpoint.group())) if head else None


@dataclass(frozen=True)
class _Creation:
    """`gh api …/pulls` の 1 回の呼び出しを、引数の 1 回の走査で読んだ結果。"""

    is_creation: bool
    endpoint: str
    fields: dict[str, str]  # -f head=… / -f title=… の値（最初のもの）
    input_target: str | None  # --input の値（`-` は標準入力）
    directory: str | None  # 呼び出しの作業ディレクトリ。字面から決まらなければ None
    bodies: list[str]  # 呼び出しの heredoc の本文


def _creation_in(command: str, cwd: str) -> _Creation | None:
    """`gh api …/pulls` の呼び出しのうち、作成の最初のもの。作成が無いときは、コマンドのエンドポイントが全部読めた呼び出しのものなら
    その 1 件目（`is_creation` が偽）、読めていないエンドポイントが残れば None。引用が閉じていなければ ValueError。"""
    others: list[_Creation] = []  # 読めたが作成でない呼び出し（GET・`--jq` 付きなど）
    for call in calls(command, "gh", cwd):
        if call.args[:1] == ["api"] and (read := _read_call(call)):
            if read.is_creation:
                return read
            others.append(read)
    if len(_ENDPOINT_IN_TEXT.findall(command)) > len(others):
        return None
    return others[0] if others else None


def _flag(arg: str) -> tuple[str, str | None]:
    """`--name=value` を (name, value) に分ける。`=` の無い引数は (arg, None)。短い `-X=…` も同じ。"""
    name, eq, inline = arg.partition("=")
    return (name, inline) if eq and name.startswith("-") else (arg, None)


def _read_call(call: Call) -> _Creation | None:
    """1 回の走査で endpoint・method・field・input をまとめて読み、`…/pulls` の呼び出しなら `_Creation`（作成かどうかは `is_creation`）、そうでなければ None。"""
    endpoint = method = input_target = None
    fields: dict[str, str] = {}
    has_field = False
    args = call.args[1:]  # `api` の後ろ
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
                key, eq, field_value = value.partition("=")
                if eq and key in ("head", "title"):
                    fields.setdefault(key, field_value)
        else:
            if endpoint is None and _ENDPOINT.fullmatch(args[i]):
                endpoint = args[i]
            i += 1
    if endpoint is None:
        return None
    created = method.upper() == "POST" if method else has_field
    return _Creation(created, endpoint, fields, input_target, call.directory, call.heredocs)


def _readable(head: str | None) -> str | None:
    """変数展開・コマンド置換（`$BR`・`…`）は値ではなく名前なので、コマンドからは読めない扱いにして応答へ落とす（B1）。"""
    return None if not head or "$" in head or "`" in head else head


def _from_command(creation: _Creation, name: str, extract: Callable[[Any], str | None], read_file: ReadFile) -> str | None:
    """コマンドから `name`（head・title）の値を読む。`-f name=…`、`--input -` の heredoc 本文、`--input` のファイルの順。`extract` はファイルの JSON から値を取り出す。"""
    if name in creation.fields:
        return creation.fields[name]
    target = creation.input_target
    if target is None:
        return None
    if target == "-":
        pattern = re.compile(rf'"{name}"\s*:\s*"((?:[^"\\]|\\.)*)"')
        return next((_loads(f'"{m.group(1)}"') or m.group(1) for body in creation.bodies if (m := pattern.search(body))), None)
    path = resolved(creation.directory, target)
    text = None if path is None else read_file(path)
    return extract(_loads(text)) if text is not None else None


def _marked(title: str | None) -> bool:
    return bool(title) and title.startswith(WIP_MARK)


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


def _title_text(body: Any) -> str | None:
    title = body.get("title") if isinstance(body, dict) else None
    return title if isinstance(title, str) and title else None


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


def _title_from_response(response: Any) -> str | None:
    text = _response_text(response)
    if text is None:
        return None
    try:
        body = results.payload(text)
    except ValueError:
        return None
    return _title_text(body)


def _pr_from_response(response: Any) -> tuple[str | None, int | None]:
    """応答が指す PR の (owner/repo, 番号)。読み方は module docstring。"""
    text = _response_text(response)
    if text is None:
        return None, None
    try:
        body = results.payload(text)
    except ValueError:
        body = {}
    for key in ("html_url", "url"):
        value = body.get(key)
        if isinstance(value, str) and (m := _PR_URL.fullmatch(value)):
            return m.group(1), int(m.group(2))
    if isinstance(body.get("number"), int):
        return None, body["number"]
    named = {m.groups() for line in text.splitlines() if (m := _PR_URL.fullmatch(line.strip()))}
    if len(named) != 1:
        return None, None
    repo, number = named.pop()
    return repo, int(number)


def _pr_head(body: Any) -> str | None:
    """`body` が作成された PR（`number` と head を持つオブジェクト）なら head の ref。"""
    return _head_ref(body) if isinstance(body, dict) and "number" in body else None


def _created_pr_head(response: Any) -> str | None:
    """応答が作成された PR（`number` と head を持つ単一のオブジェクト。一覧の配列は除く）なら head の ref。"""
    text = _response_text(response)
    if text is None:
        return None
    try:
        return _pr_head(results.payload(text))
    except ValueError:
        return None


def _json_values(text: str) -> Iterator[Any]:
    """テキストの中の JSON のオブジェクトと配列を、外側の単位で順に返す。途中で切れた値は、中の読める値を返す。

    切れた一覧や検索結果の行も拾うので、作成かどうかの判定には使わず、失敗と読まないための確認にだけ使う。
    """
    decoder = json.JSONDecoder()
    end = 0
    for start in _JSON_START.finditer(text):
        if start.start() < end:
            continue
        try:
            value, end = decoder.raw_decode(text, start.start())
        except json.JSONDecodeError:
            continue
        yield value


def _failed_or_pending(response: Any) -> bool:
    """失敗した、または結果がまだ無いと分かる応答。規則は module docstring。"""
    printed = _json_values(_response_text(response) or "")  # 前後に別の出力があっても読む（`; echo`・`| jq .`）
    if _created_pr_head(response) or any(map(_pr_head, printed)):
        return False
    if isinstance(response, dict) and response.get("backgroundTaskId"):
        return True
    if isinstance(response, dict) and re.search(_HTTP_ERROR, str(response.get("stderr") or "")):
        return True
    text = _response_text(response)
    if text and _GH_ERROR.search(text):
        return True
    body = _loads(text) if text else None
    return isinstance(body, dict) and "message" in body and "number" not in body
