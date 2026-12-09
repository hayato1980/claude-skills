#!/usr/bin/env python3
"""文書の相対リンクが、存在するファイルの存在する見出しを指しているかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。
対象は --root 配下の README.md・docs/・plugins/ の .md。フェンス付きコードブロックの中は読まない。

切れ方の種類:
  - リンク先のファイルが無い
  - リンク先（または同じファイル内）に、アンカーに合う見出しが無い

終了コード: 0 = すべて解決する / 1 = 切れたリンクあり / 3 = 入力が読めない（--root が無い・UTF-8 でない .md）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

LINK = re.compile(r"\]\(([^)#\s]*)(?:#([^)\s]*))?(?:\s+\"[^\"]*\")?\)")
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
SCANNED = ("README.md", "docs", "plugins")


def outside_fences(text: str) -> str:
    """フェンス付きコードブロックの内側の行を除いた本文を返す。"""
    kept = []
    fence = ""
    for line in text.splitlines():
        m = FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = ""
        elif m:
            fence = m.group(1)
        else:
            kept.append(line)
    return "\n".join(kept)


def heading_slugs(path: Path) -> set[str]:
    """GitHub が見出しから作るアンカー（小文字・空白は -・句読点は除く）を集める。"""
    slugs = set()
    for line in outside_fences(path.read_text(encoding="utf-8")).splitlines():
        m = re.match(r"#{1,6}\s+(.*?)\s*$", line)
        if m:
            slugs.add(re.sub(r"[^\w\- ]", "", m.group(1).lower()).replace(" ", "-"))
    return slugs


def documents(root: Path, names: tuple[str, ...] = SCANNED) -> list[Path]:
    found: list[Path] = []
    for name in names:
        path = root / name
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found += path.rglob("*.md")
    return sorted(found)


def broken_links(root: Path) -> list[str]:
    problems = []
    for doc in documents(root):
        for target, anchor in LINK.findall(outside_fences(doc.read_text(encoding="utf-8"))):
            if SCHEME.match(target):
                continue
            dest = (doc.parent / target).resolve() if target else doc
            if not dest.exists() or (
                anchor and dest.suffix == ".md" and unquote(anchor) not in heading_slugs(dest)
            ):
                problems.append(f"{doc.relative_to(root)} -> {target}" + (f"#{anchor}" if anchor else ""))
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = broken_links(args.root)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
