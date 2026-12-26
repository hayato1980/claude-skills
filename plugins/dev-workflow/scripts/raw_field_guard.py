"""`gh api` の実行の直前に、`-f` / `--raw-field` へ `@<パス>` を渡していないかを調べる（hooks/impl/guard-ready-push.sh が呼ぶ）。

`python3 -m raw_field_guard` は PreToolUse の JSON を標準入力から読む。止める対象なら `<名前>=@<パス>` を標準出力へ 1 行出し、対象でなければ
何も出さない（どちらも exit 0）。コマンドを読めず、止める値も見つからないときは、理由を標準エラーに出して exit 1。止めるかどうかの文面は呼び手が持つ。

コマンドは実行せず、字面から読む（読み取りは `shell_calls`）。`@` の後ろに空白も全角の句読点（`、。！？`）も無い値だけを、ファイルの指定と読む。
どちらかがある値は、`@名前 …`・`@名前、…` のようなメンションで始まる本文。`$(…)` とバッククォートの置換の中は、値の字に数えない。
`bash -c '…'`・`xargs`・プロセス置換（`@<(…)`）の形は読まない。
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator

from shell_calls import calls

# 値を取るオプション（`gh api`）。短いものは、値を続けて書ける（`-fbody=…`・`-f=body=…`）。
_SHORT_VALUE_OPTIONS = frozenset("XfFHqtp")
_LONG_VALUE_OPTIONS = frozenset({"--method", "--input", "--raw-field", "--field", "--header", "--jq", "--template", "--hostname",
                                 "--cache", "--preview"})
_FILE_VALUE = re.compile(r"@[^\s、。！？]+")
_SUBSTITUTION = re.compile(r"\$\([^()]*\)|`[^`]*`")  # 内側に括弧の無い置換


def _options(args: list[str]) -> Iterator[tuple[str, str]]:
    """値を取るオプションを (名前, 値) で返す。短いオプションは、続けて書いた値のないオプション（`-if`）の後ろも読む。"""
    words = iter(args)
    for word in words:
        if word.startswith("--"):
            name, eq, value = word.partition("=")
            if name in _LONG_VALUE_OPTIONS:
                yield name, value if eq else next(words, "")
        elif word.startswith("-"):
            for i, letter in enumerate(word[1:], start=1):
                if letter in _SHORT_VALUE_OPTIONS:
                    value = word[i + 1:].removeprefix("=") if word[i + 1:] else next(words, "")
                    yield f"-{letter}", value
                    break


def _names_a_file(value: str) -> bool:
    count = 1
    while count:  # 入れ子の置換は、内側から 1 字に畳む
        value, count = _SUBSTITUTION.subn("$", value)
    return _FILE_VALUE.fullmatch(value) is not None


def file_as_raw_field(command: str, cwd: str) -> str | None:
    """raw field に `@<パス>` を渡す最初の値（`<名前>=@<パス>`）。無ければ None。"""
    for call in calls(command, "gh", cwd):
        if call.args[:1] != ["api"]:
            continue
        for name, field in _options(call.args[1:]):
            if name in ("-f", "--raw-field") and _names_a_file(field.partition("=")[2]):
                return field
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        command = event["tool_input"]["command"]
        cwd = event["cwd"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return 0
    try:
        found = file_as_raw_field(command, cwd)
    except Exception as e:  # どの失敗でもコマンドは止めない
        print(f"guard-ready-push: gh api の引数を確かめられませんでした ({type(e).__name__}: {e})。止めません。", file=sys.stderr)
        return 1
    if found:
        print(found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
