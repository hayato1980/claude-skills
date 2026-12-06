#!/usr/bin/env python3
"""文書の相対リンクが、存在するファイルの存在する見出しを指しているかを確かめる。

終了コード: 0 = すべて解決する / 1 = 切れたリンクあり。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


LINK = re.compile(r"\]\(([^)#\s]*)(?:#([^)\s]*))?\)")
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def heading_slugs(path: Path) -> set[str]:
    """GitHub が見出しから作るアンカー（小文字・空白は -・句読点は除く）を集める。"""
    slugs = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"#{1,6}\s+(.*?)\s*$", line)
        if m:
            slugs.add(re.sub(r"[^\w\- ]", "", m.group(1).lower()).replace(" ", "-"))
    return slugs


def broken_links(root: Path) -> list[str]:
    problems = []
    for doc in sorted(root.rglob("*.md")):
        for target, anchor in LINK.findall(doc.read_text(encoding="utf-8")):
            if SCHEME.match(target):
                continue
            dest = (doc.parent / target).resolve() if target else doc
            label = f"{doc.relative_to(root)} -> {target}" + (f"#{anchor}" if anchor else "")
            if not dest.exists() or (anchor and dest.suffix == ".md" and anchor not in heading_slugs(dest)):
                problems.append(label)
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    problems = broken_links(args.root)
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
