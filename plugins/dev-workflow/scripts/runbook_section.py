#!/usr/bin/env python3
"""markdown の節を読む。見出しから、次の同じ階層以上の見出しまで（フェンス内の行は見出しにしない）。
`agent_doc.py`（利用側 `docs/agents/*.md` の `##` 節の値用）とは別の規則で、runbook の任意階層の節を本文ごと返す。
フェンスの開閉は `lines` が持ち、`agent_doc.py` も同じ規則で読む。

使い方: runbook_section.py <markdown> <見出しの文言>   （節の本文を標準出力へ。見出しが見つからなければ、標準出力には何も出さず、
標準エラーにその旨と文書の見出しの一覧を出して 1 で終わる。節の本文が空でも 1）
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_LINE = re.compile(r"[^\n]*\n|[^\n]+")
_CALL = re.compile(r'runbook_section\.py\s+(\S*runbook\.md)\s+"([^"]+)"')


def lines(text: str) -> list[tuple[int, str, bool]]:
    """(行番号, 本文, フェンスの中か)。行番号は 1 始まり。行は `\\n` だけで割り（`\\x0c`・`\\u2028` などでは割らない）、本文は改行を残す。開く行・閉じる行も「中」に数える。閉じ忘れは末尾まで中。
    フェンスは、同じ文字（`` ` `` か `~`）で 3 つ以上、インデント 0〜3 の行で開き、同じ文字で開きと同じかより長い行で閉じる。"""
    out: list[tuple[int, str, bool]] = []
    fence = ""
    for no, line in enumerate(_LINE.findall(text), 1):
        marker = _FENCE.match(line)
        if fence:
            if marker and marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence):
                fence = ""
            out.append((no, line, True))
        elif marker:
            fence = marker.group(1)
            out.append((no, line, True))
        else:
            out.append((no, line, False))
    return out


def calls(text: str) -> list[tuple[str, str]]:
    """`runbook_section.py <…>/runbook.md "<見出し>"` の呼び出しの (書かれた runbook のパス, 見出し) を、出現順に返す。手順書が runbook の節を引く書き方の規則。"""
    return _CALL.findall(text)


def sections(path: Path) -> list[tuple[int, str, str, list[str]]]:
    """(階層, 見出しの文言, 見出しの行, 本文の行)。本文は次の見出し（階層を問わない）の手前まで。フェンス内の行は見出しにしない。"""
    out: list[tuple[int, str, str, list[str]]] = []
    for _no, line, fenced in lines(path.read_text(encoding="utf-8")):
        if not fenced and (m := HEADING.match(line)):
            out.append((len(m.group(1)), m.group(2), line, []))
        elif out:
            out[-1][3].append(line)
    return out


def span(found: list[tuple[int, str, str, list[str]]], index: int) -> range:
    """`sections` の `index` 番目の節が占める添字の範囲。見出し自身から、同階層以上の次の見出しの手前まで（下の階層は含む）。"""
    level = found[index][0]
    end = index + 1
    while end < len(found) and found[end][0] > level:
        end += 1
    return range(index, end)


def duplicate_headings(path: Path) -> list[str]:
    """同じ文言の見出しを 2 つ以上持つ文言（階層は問わない）を、最初に現れた順に 1 度ずつ返す。`read_section` は最初の 1 つしか返せないので、同名の 2 つ目以降は引けない。"""
    counts = Counter(title for _level, title, _line, _body in sections(path))
    return [title for title, n in counts.items() if n > 1]


def read_section(path: Path, heading: str) -> str:
    """`heading` と文言が一致する最初の見出しの次の行から、同階層以上の次の見出しの手前までを返す。無ければ空文字。"""
    found = sections(path)
    for i, (_level, title, _line, body) in enumerate(found):
        if title != heading:
            continue
        text = list(body)
        for _sub_level, _sub_title, sub_line, sub_body in found[i + 1 : span(found, i).stop]:
            text += [sub_line, *sub_body]
        return "".join(text)
    return ""


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    path, heading = Path(argv[1]), argv[2]
    titles = [title for _level, title, _line, _body in sections(path)]
    if heading not in titles:
        print(f"runbook_section.py: 見出し「{heading}」が {path} に見つからない。この文書の見出し:", *titles, sep="\n", file=sys.stderr)
        return 1
    text = read_section(path, heading)
    sys.stdout.write(text)
    return 0 if text.strip() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
