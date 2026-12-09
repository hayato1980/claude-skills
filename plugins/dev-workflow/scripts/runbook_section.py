#!/usr/bin/env python3
"""markdown の節を読む。見出しから、次の同じ階層以上の見出しまで（フェンス内の行は見出しにしない）。
`section_bullets.sh`（利用側 `docs/agents/*.md` の `##` 節の箇条書き用）とは別の規則で、runbook の任意階層の節を本文ごと返す。

使い方: runbook_section.py <markdown> <見出しの文言>   （節の本文を標準出力へ。見つからなければ何も出さず 1 で終わる）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def read_section(path: Path, heading: str) -> str:
    """`heading` と文言が一致する最初の見出しの次の行から、同階層以上の次の見出しの手前までを返す。無ければ空文字。"""
    body: list[str] = []
    level = 0
    fence = ""
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        fenced = FENCE.match(line)
        if fence:
            if fenced and fenced.group(1)[0] == fence[0] and len(fenced.group(1)) >= len(fence):
                fence = ""
        elif fenced:
            fence = fenced.group(1)
        else:
            m = HEADING.match(line)
            if m and level and len(m.group(1)) <= level:
                break
            if m and not level and m.group(2) == heading:
                level = len(m.group(1))
                continue
        if level:
            body.append(line)
    return "".join(body)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    text = read_section(Path(argv[1]), argv[2])
    sys.stdout.write(text)
    return 0 if text.strip() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
