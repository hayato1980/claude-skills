"""シェルのコマンド文字列から、あるプログラムの呼び出しを読み取る。

コマンドは実行せず、字面から読む。heredoc・引用・コメント・行継続・前置きの語・サブシェル・コマンド置換 `$(…)`・`cd` の規則は、
このモジュールだけが持つ。バッククォートの置換と `bash -c '…'` の中は読まない。`case` は構文として扱わない
（枝の `)` は、区切りか `$(` の閉じとして読む）。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

# 閉じる行が後ろにあるものだけを heredoc と読む（`$((1<<N))` などのシフトは違う）。
# 区切りの語は、引用付きなら引用の中身の全部、引用なしなら空白と記号の手前まで。
_HEREDOC = re.compile(r"""<<-?[ \t]*(?:(['"])(?P<quoted>.+?)\1|\\?(?P<bare>[A-Za-z_][^\s;&|<>()'"`]*))""")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=.*", re.DOTALL)
# コマンドの前に置ける語。続く語がコマンドになる。
_KEYWORDS = frozenset({"!", "{", "if", "then", "elif", "else", "while", "until", "do"})
# 後ろにコマンドを取るコマンド。オプションや秒数の形はそれぞれなので、後ろの最初の探すプログラム名をコマンドと読む。
_WRAPPERS = frozenset({"command", "env", "exec", "nice", "nohup", "stdbuf", "sudo", "time", "timeout"})


@dataclass(frozen=True)
class Call:
    args: list[str]  # プログラム名の後ろの語（リダイレクトは除く）
    directory: str | None  # 呼び出しの作業ディレクトリ。字面から決まらなければ None
    heredocs: list[str] = field(default_factory=list)  # この呼び出し（とパイプの上流）が開いた heredoc の本文


def resolved(directory: str | None, path: str) -> str | None:
    """作業ディレクトリ `directory` から見た `path`。変数などで字面から決まらなければ None。"""
    if "$" in path or "`" in path or path == "-":
        return None
    path = os.path.expanduser(path)
    if os.path.isabs(path):
        return path
    return None if directory is None else os.path.join(directory, path)


def calls(command: str, program: str, cwd: str) -> Iterator[Call]:
    """`program` の呼び出しを、読み終えた順に返す（`$(…)` の中の呼び出しは、外側の呼び出しより先）。
    引用や `$(` が閉じていなければ、そこまでの呼び出しを返した後で `ValueError`。"""
    parser = _Parser(command, program, cwd)
    error: ValueError | None = None
    try:
        parser.commands(0, substitution=False)
    except ValueError as e:
        error = e
    yield from parser.found
    if error:
        raise error


@dataclass(frozen=True)
class _Cwd:
    """`cd`・`pushd` で変わる状態。サブシェルに入るときは控えて、出るときに戻す。"""

    directory: str | None
    pushed: tuple[str | None, ...] = ()  # pushd で積んだディレクトリ


class _Parser:
    def __init__(self, text: str, program: str, cwd: str) -> None:
        self.text = text
        self.program = program
        self.found: list[Call] = []
        self.cwd = _Cwd(cwd)
        self.pending: list[tuple[str, list[str]]] = []  # 本文をまだ読んでいない heredoc の (区切りの語, 本文の置き場)

    def commands(self, i: int, *, substitution: bool) -> int:
        """位置 `i` からコマンドの並びを読む。`substitution` なら対応する `)` の位置を、そうでなければ末尾の位置を返す。"""
        text = self.text
        words: list[str] = []
        word: str | None = None
        redirected = False  # 次の語はリダイレクト先
        heredocs: list[str] = []  # いまのパイプラインの heredoc の本文
        piped = False  # 直前の区切りが `|`
        subshells: list[_Cwd] = []  # サブシェルに入る前の状態

        def add(part: str) -> None:
            nonlocal word
            word = (word or "") + part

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
                end = self.single_quoted(i)
                add(text[i + (1 if c == "'" else 2):end])
                i = end
            elif c == '"':
                value, i = self.double_quoted(i)
                add(value)
            elif text.startswith(("$(", "${"), i):
                end = self.substitution(i) if text[i + 1] == "(" else self.expansion(i)
                add(text[i:end + 1])
                i = end
            elif c == "\\":
                if text[i + 1:i + 2] != "\n":  # 行継続は何も残さない
                    add(text[i + 1:i + 2])
                i += 1
            elif c == "#" and word is None:
                end = text.find("\n", i)
                i = (len(text) if end < 0 else end) - 1
            elif c in " \t\r":
                end_word()
            elif c in "<>" or text.startswith("&>", i):
                if word is not None and word.isdigit():  # `2>` の番号は語にしない
                    word = None
                end_word()
                if text.startswith("<<", i) and not text.startswith("<<<", i) and (end := self.heredoc(i, heredocs)):
                    i = end - 1
                else:
                    while text[i + 1:i + 2] in (">", "&", "|", "<"):
                        i += 1
                    redirected = True
            elif c in ";&|()\n":
                end_word()
                redirected = False
                pipe = c == "|" and text[i + 1:i + 2] != "|" and text[i - 1:i] != "|"
                background = c == "&" and text[i + 1:i + 2] != "&" and text[i - 1:i] not in ("&", "|")
                ran = bool(words)
                if words:
                    before = self.cwd
                    self.command(words, heredocs)
                    words = []
                    if pipe or piped or background:  # パイプと `&` のコマンドはサブシェルで動く
                        self.cwd = before
                if c == "\n":
                    i = self.bodies(i)
                    if ran or not piped:  # `a |` の後の改行は、パイプが次の行へ続く
                        heredocs, piped = [], False
                elif pipe:
                    piped = True
                    if text[i + 1:i + 2] == "&":  # `|&` は 1 つの区切り
                        i += 1
                else:
                    heredocs, piped = [], False
                if c == "(":
                    subshells.append(self.cwd)
                elif c == ")":
                    if subshells:
                        self.cwd = subshells.pop()
                    elif substitution:
                        return i
            else:
                add(c)
            i += 1
        if substitution:
            raise ValueError("コマンドの `$(` が閉じていません")
        end_word()
        if words:
            self.command(words, heredocs)
        return i

    def substitution(self, i: int) -> int:
        """位置 `i` の `$(…)` の中を読み、対応する `)` の位置を返す。中の `cd` は外へ持ち出さない。"""
        outer = self.cwd
        end = self.commands(i + 2, substitution=True)
        self.cwd = outer
        return end

    def expansion(self, i: int) -> int:
        """位置 `i` の `${…}` を閉じる `}` の位置。中の括弧や記号はコマンドの区切りではない。中の `$(…)` はコマンドとして読む。"""
        text = self.text
        j = i + 2
        while j < len(text):
            if text[j] == "}":
                return j
            if text[j] == "\\":
                j += 1
            elif text[j] == "'":
                j = self.single_quoted(j)
            elif text[j] == '"':
                j = self.double_quoted(j)[1]
            elif text.startswith("$(", j):
                j = self.substitution(j)
            elif text.startswith("${", j):
                j = self.expansion(j)
            j += 1
        raise ValueError("コマンドの `${` が閉じていません")

    def single_quoted(self, i: int) -> int:
        """位置 `i` の `'…'` か `$'…'` を閉じる `'` の位置。`$'…'` だけはバックスラッシュが次の字を逃がす。"""
        escapes = self.text[i] == "$"
        j = i + (2 if escapes else 1)
        while j < len(self.text):
            if self.text[j] == "'":
                return j
            j += 2 if escapes and self.text[j] == "\\" else 1
        raise ValueError("コマンドの `'` が閉じていません")

    def double_quoted(self, i: int) -> tuple[str, int]:
        """位置 `i` の `"…"` の値と、閉じる `"` の位置。中の `$(…)` はコマンドとして読み、値には字面のまま残す。"""
        text = self.text
        value = ""
        j = i + 1
        while j < len(text):
            if text[j] == '"':
                return value, j
            if text[j] == "\\":
                escaped = text[j + 1:j + 2]
                if escaped != "\n":
                    value += escaped if escaped in ('"', "\\", "$", "`") else "\\" + escaped
                j += 2
            elif text.startswith("$(", j):
                end = self.substitution(j)
                value += text[j:end + 1]
                j = end + 1
            else:
                value += text[j]
                j += 1
        raise ValueError('コマンドの `"` が閉じていません')

    def heredoc(self, i: int, sink: list[str]) -> int | None:
        """位置 `i` が heredoc の演算子なら本文を待つ列に加え、区切りの語の次の位置を返す。違えば None。"""
        m = _HEREDOC.match(self.text, i)
        delimiter = m and (m["quoted"] or m["bare"])
        if not delimiter or delimiter not in (line.strip() for line in self.text[m.end():].split("\n")[1:]):
            return None
        self.pending.append((delimiter, sink))
        return m.end()

    def bodies(self, newline: int) -> int:
        """位置 `newline` の改行に続く、待っている heredoc の本文を読み、最後に読んだ行を終える改行の位置を返す。"""
        end = newline
        while self.pending:
            delimiter, sink = self.pending.pop(0)
            body: list[str] = []
            while end < len(self.text):
                start = end + 1
                end = self.text.find("\n", start)
                end = len(self.text) if end < 0 else end
                line = self.text[start:end]
                if line.strip() == delimiter:
                    break
                body.append(line)
            sink.append("\n".join(body))
        return end

    def command(self, words: list[str], heredocs: list[str]) -> None:
        """単純コマンド 1 つ。`cd` なら作業ディレクトリを移し、探すプログラムの呼び出しなら記録する。"""
        rest = list(words)
        while rest and (rest[0] in _KEYWORDS or _ASSIGNMENT.fullmatch(rest[0])):
            rest.pop(0)
        if rest and rest[0] in _WRAPPERS:
            rest = next((rest[n:] for n, w in enumerate(rest) if os.path.basename(w) == self.program), [])
        if not rest:
            return
        if rest[0] == "popd":
            *pushed, directory = self.cwd.pushed or (None,)
            self.cwd = _Cwd(directory, tuple(pushed))
        elif rest[0] in ("cd", "pushd"):
            paths = [w for w in rest[1:] if w == "-" or not w.startswith("-")]
            pushed = self.cwd.pushed + ((self.cwd.directory,) if rest[0] == "pushd" else ())
            self.cwd = _Cwd(resolved(self.cwd.directory, paths[0] if paths else "~"), pushed)
        elif os.path.basename(rest[0]) == self.program:
            self.found.append(Call(rest[1:], self.cwd.directory, heredocs))
