#!/usr/bin/env python3
"""runbook の手順番号つきの節が、どの手順書からも引かれずに残っていないかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。`check_runbook_section_calls.py`（呼び出しの見出しが実在するか）の逆向き。
runbook の見出しのうち手順番号を持つもの（`### 3. …`・`#### 7-1. …`）が、`--reached-by` で渡した文書（複数可）の
`runbook_section.py <runbook> "<見出し>"` の呼び出しのどれからも引かれないとき落とす。
親の節を引けば子の節も引かれたことになる。本文が「→ …」の 1 行だけの節（ほかの節への指し示し）は見ない。

終了コード: 0 = すべて引かれる / 1 = 引かれない節あり / 3 = 入力が読めない。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from runbook_section import sections

CALL = re.compile(r'runbook_section\.py\s+\S*runbook\.md\s+"([^"]+)"')
STEP_NUMBER = re.compile(r"^\d+(?:-\d+[a-z]?)?\.\s")


def uncalled(runbook: Path, callers: list[Path]) -> list[str]:
    called = {heading for caller in callers for heading in CALL.findall(caller.read_text(encoding="utf-8"))}
    found = sections(runbook)
    reached: set[int] = set()
    for i, (level, title, _line, _body) in enumerate(found):
        if title not in called:
            continue
        reached.add(i)
        for j in range(i + 1, len(found)):
            if found[j][0] <= level:
                break
            reached.add(j)
    names = ", ".join(c.name for c in callers)
    problems = []
    for i, (_level, title, _line, body) in enumerate(found):
        lines = [x.strip() for x in body if x.strip()]
        pointer_only = len(lines) == 1 and lines[0].startswith("→")
        if STEP_NUMBER.match(title) and i not in reached and not pointer_only:
            problems.append(f"{runbook}: 節「{title}」が、{names} のどの呼び出しからも引かれていない")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runbook", required=True, type=Path)
    parser.add_argument("--reached-by", required=True, type=Path, action="append")
    args = parser.parse_args()
    try:
        problems = uncalled(args.runbook, args.reached_by)
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めない: {e}", file=sys.stderr)
        return 3
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
