#!/usr/bin/env python3
"""差分で消えたリポ内リンクの先の文書が、差分後のどこからも引かれなくなっていないかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。
節や段落を消すと、その中にあった外向きのリンク（実測記録・判断など）が、唯一の参照ごと消えることがある。
--base との差分で消えた行のリンク（`check_link_anchors.py` と同じ対象文書・同じリンクの形）のうち、
先が .md（リンクで引かれる文書。スクリプトや設定ファイルは、コードや CI から path で引かれるのでリンクの有無で孤立を決められない）で、差分後の対象文書のどこからも（自分自身を除いて）リンクされていないものを落とす。差分前から孤立していた文書は見ない。

終了コード: 0 = 該当なし / 1 = 孤立あり / 3 = 入力が読めない（--root が無い・--base が引けない）。
"""

from __future__ import annotations

import argparse
import posixpath
import re
import sys
from pathlib import Path

from git_diff import diff_against
from urllib.parse import unquote

from check_link_anchors import LINK, SCHEME, documents, outside_fences, repo_path

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+")
HINT = "リンクを残す先（別の節・文書）へ移すか、文書ごと消すかを決める"


def in_scope(path: str) -> bool:
    return path.endswith(".md") and (path == "README.md" or path.startswith(("docs/", "plugins/")))


def targets_of(doc: str, text: str) -> list[str]:
    """文書 `doc`（リポ直下からの相対）の本文のリンクを、リポ直下からの相対の .md のパスにして返す。"""
    found = []
    for target, _anchor in LINK.findall(text):
        if not target:
            continue
        if SCHEME.match(target):
            inside = repo_path(target)  # 手順書は利用側へ配られるので、リポ内の文書への参照は GitHub の blob URL で書くことが多い
            if inside is None:
                continue
            dest = posixpath.normpath(inside)
        else:
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(doc), unquote(target)))
        if dest.endswith(".md") and dest != doc:
            found.append(dest)
    return found


def removed_links(diff: str) -> dict[str, set[str]]:
    """差分で消えた行のリンク先 -> それを消した文書。"""
    out: dict[str, set[str]] = {}
    old_path = ""
    in_hunk = False
    for raw in diff.splitlines():
        if raw.startswith("diff --git "):
            in_hunk = False
            old_path = ""
        elif not in_hunk and raw.startswith("--- "):
            old_path = raw[6:] if raw.startswith("--- a/") else ""
        elif HUNK.match(raw):
            in_hunk = True
        elif in_hunk and raw.startswith("-") and in_scope(old_path):
            for dest in targets_of(old_path, raw[1:]):
                out.setdefault(dest, set()).add(old_path)
    return out


def orphans(root: Path, diff: str) -> list[str]:
    removed = removed_links(diff)
    if not removed:
        return []
    referenced: set[str] = set()
    for doc in documents(root):
        rel = doc.relative_to(root).as_posix()
        referenced.update(targets_of(rel, outside_fences(doc.read_text(encoding="utf-8"))))
    return [
        f"{', '.join(sorted(sources))}: 消したリンクの先 {dest} が、どこからも引かれなくなった。{HINT}"
        for dest, sources in sorted(removed.items())
        if (root / dest).is_file() and dest not in referenced
    ]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", required=True, help="比べる元（ブランチ・コミット）。base...HEAD の差分を見る")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = orphans(args.root, diff_against(args.root, args.base))
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
