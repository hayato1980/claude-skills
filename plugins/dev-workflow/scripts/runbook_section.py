#!/usr/bin/env python3
"""markdown の節を読む。見出しから、次の同じ階層以上の見出しまで（フェンス内の行は見出しにしない）。
`agent_doc.sh`（利用側 `docs/agents/*.md` の `##` 節の箇条書き用）とは別の規則で、runbook の任意階層の節を本文ごと返す。

使い方: runbook_section.py <markdown> <見出しの文言>   （節の本文を標準出力へ。見つからなければ何も出さず 1 で終わる）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def sections(path: Path) -> list[tuple[int, str, str, list[str]]]:
    """(階層, 見出しの文言, 見出しの行, 本文の行)。本文は次の見出し（階層を問わない）の手前まで。フェンス内の行は見出しにしない。"""
    out: list[tuple[int, str, str, list[str]]] = []
    fence = ""
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        fenced = FENCE.match(line)
        if fence:
            if fenced and fenced.group(1)[0] == fence[0] and len(fenced.group(1)) >= len(fence):
                fence = ""
        elif fenced:
            fence = fenced.group(1)
        elif (m := HEADING.match(line)):
            out.append((len(m.group(1)), m.group(2), line, []))
            continue
        if out:
            out[-1][3].append(line)
    return out


def read_section(path: Path, heading: str) -> str:
    """`heading` と文言が一致する最初の見出しの次の行から、同階層以上の次の見出しの手前までを返す。無ければ空文字。"""
    found = sections(path)
    for i, (level, title, _line, body) in enumerate(found):
        if title != heading:
            continue
        text = list(body)
        for sub_level, _sub_title, sub_line, sub_body in found[i + 1 :]:
            if sub_level <= level:
                break
            text += [sub_line, *sub_body]
        return "".join(text)
    return ""


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    text = read_section(Path(argv[1]), argv[2])
    sys.stdout.write(text)
    return 0 if text.strip() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
