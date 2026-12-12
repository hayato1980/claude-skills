#!/usr/bin/env python3
"""docs/decisions/ の判断の番号が重複していないか、README.md の索引と過不足がないかを確かめる。

並行する PR が同じ番号を取ると、ファイル名が違うので git は衝突を報せない。それをここで落とす。
このリポ自身の CI 用。

終了コード: 0 = 問題なし / 1 = 番号の重複、または索引との過不足 / 3 = docs/decisions/ が読めない。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

NUMBERED = re.compile(r"^(\d{4})-.+\.md$")
INDEX_LINK = re.compile(r"\]\(\./(\d{4}-[^)\s]+\.md)\)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    decisions = args.root / "docs" / "decisions"
    readme = decisions / "README.md"
    try:
        names = sorted(p.name for p in decisions.iterdir() if NUMBERED.match(p.name))
        index_rows = INDEX_LINK.findall(readme.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めません: {e}", file=sys.stderr)
        return 3

    indexed = set(index_rows)
    problems = []
    by_number: dict[str, list[str]] = defaultdict(list)
    for name in names:
        by_number[NUMBERED.match(name).group(1)].append(name)
    for number, files in by_number.items():
        if len(files) > 1:
            problems.append(f"判断の番号 {number} が重複しています: {', '.join(files)}")
    for name in names:
        if name not in indexed:
            problems.append(f"索引（docs/decisions/README.md）に載っていません: {name}")
    for name, count in sorted(Counter(index_rows).items()):
        if count > 1:
            problems.append(f"索引に重複して載っています: {name}")
    for name in sorted(indexed - set(names)):
        problems.append(f"索引にあるがファイルがありません: {name}")

    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
