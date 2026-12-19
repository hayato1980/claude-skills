#!/usr/bin/env python3
"""SKILL.md が runbook を、通し読みではなく `runbook_section.py` の節引きで指しているかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。テキストを走査すること自体が目的なので、テストではなく CI のステップに置く（判断 0007）。

確かめること:
  - runbook.md への Markdown リンクがある段落（空行区切り。直後のフェンス付きコードブロックを含む）に、`runbook_section.py` の呼び出しがある
  - 呼び出しの見出しが runbook に実在する（`runbook_section.read_section` が空でない）
  - 「通して読む」「N〜M 行を読む」形の指示が無い

終了コード: 0 = すべて満たす / 1 = 違反あり / 3 = 入力が読めない。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from runbook_section import FENCE, read_section

LINK = re.compile(r"\]\(\.?/?runbook\.md[^)]*\)")
CALL = re.compile(r'runbook_section\.py\s+\S*runbook\.md\s+"([^"]+)"')
WHOLE_READ = re.compile(r"通して読む|\d+\s*[〜~-]\s*\d+\s*行を読む")


def paragraphs(text: str) -> list[tuple[int, str]]:
    """(開始行, 本文)。空行で区切る。フェンスの中の空行では切らず、空行の直後に始まるフェンスは直前の段落に含める。"""
    out: list[tuple[int, list[str]]] = []
    fence = ""
    for no, line in enumerate(text.splitlines(), 1):
        m = FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = ""
            out[-1][1].append(line)
            continue
        if m:
            fence = m.group(1)
            if not out:
                out.append((no, []))
            out[-1][1].append(line)
        elif line.strip():
            if not out or out[-1][1] == [] or out[-1][1][-1] == "":
                out.append((no, []))
            out[-1][1].append(line)
        elif out and out[-1][1] and out[-1][1][-1] != "":
            out[-1][1].append("")
    return [(no, "\n".join(lines)) for no, lines in out]


def check(skill: Path, runbook: Path) -> list[str]:
    text = skill.read_text(encoding="utf-8")
    problems = []
    for no, para in paragraphs(text):
        if LINK.search(para) and not CALL.search(para):
            problems.append(f"{skill}:{no}: runbook を指す段落に runbook_section.py の呼び出しが無い")
        for heading in CALL.findall(para):
            if not read_section(runbook, heading).strip():
                problems.append(f"{skill}:{no}: runbook に見出し「{heading}」が無い")
    for m in WHOLE_READ.finditer(text):
        problems.append(f"{skill}: 通し読み・行範囲読みの指示が残っている:「{m.group(0)}」")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", required=True, type=Path)
    parser.add_argument("--runbook", required=True, type=Path)
    args = parser.parse_args()
    try:
        problems = check(args.skill, args.runbook)
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めない: {e}", file=sys.stderr)
        return 3
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
