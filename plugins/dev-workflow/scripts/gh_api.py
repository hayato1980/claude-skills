"""`gh api` の引数の読み方。どのオプションが値を取るかの表は、このモジュールだけが持つ。"""

from __future__ import annotations

from collections.abc import Iterator

# 短いものは、値を続けて書ける（`-fbody=…`・`-f=body=…`）。
_SHORT_VALUE_OPTIONS = frozenset("XfFHqtp")
_LONG_VALUE_OPTIONS = frozenset({"--method", "--input", "--raw-field", "--field", "--header", "--jq", "--template", "--hostname",
                                 "--cache", "--preview"})


def arguments(args: list[str]) -> Iterator[tuple[str | None, str]]:
    """`api` の後ろの語を順に読み、値を取るオプションは (名前, 値)、それ以外の語は (None, 語) で返す。
    短いオプションは、続けて書いた値のないオプション（`-if`）の後ろも読む。"""
    words = iter(args)
    for word in words:
        if word.startswith("--"):
            name, eq, value = word.partition("=")
            if name in _LONG_VALUE_OPTIONS:
                yield name, value if eq else next(words, "")
                continue
        elif word.startswith("-"):
            letter_at = next((i for i, letter in enumerate(word) if i and letter in _SHORT_VALUE_OPTIONS), None)
            if letter_at:
                attached = word[letter_at + 1:]
                yield f"-{word[letter_at]}", attached.removeprefix("=") if attached else next(words, "")
                continue
        yield None, word
