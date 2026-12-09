#!/usr/bin/env python3
"""文書に、環境依存の絶対パス（/home/ か /root/ で始まるもの）が入っていないかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。
対象は --root 配下の docs/・plugins/ の .md。フェンス付きコードブロックの中は読まない
（コマンド例に絶対パスが入りうるため）。

終了コード: 0 = 該当なし / 1 = 絶対パスあり / 3 = 入力が読めない（--root が無い・UTF-8 でない .md）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from check_link_anchors import outside_fences

ABSOLUTE = re.compile(r"(?<![\w./-])/(?:home|root)/[^\s`'\")>\]]*")
SCANNED = ("docs", "plugins")


def findings(root: Path) -> list[str]:
    problems = []
    for name in SCANNED:
        base = root / name
        if not base.is_dir():
            continue
        for doc in sorted(base.rglob("*.md")):
            for match in ABSOLUTE.finditer(outside_fences(doc.read_text(encoding="utf-8"))):
                problems.append(f"{doc.relative_to(root)}: {match.group(0)}")
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = findings(args.root)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
