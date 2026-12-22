#!/usr/bin/env python3
"""文書の相対リンクと、このリポ `hayato1980/claude-skills` の GitHub の blob URL が、存在するファイルの存在する見出しを指しているかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。
対象は --root 配下の README.md・docs/・plugins/ の .md。フェンス付きコードブロックの中は読まない。
`plugins/dev-workflow/scripts/ready_wait_merge.sh` は、中に書いた `docs/decisions/…` のパスがファイルを指すかだけを確かめる。
このリポの blob URL は、リンクでも散文の参照でも、リポ内のパスに読み替えて確かめる。ほかの外部 URL は見ない。

切れ方の種類:
  - リンク先のファイルが無い
  - `plugins/<プラグイン>/` 配下の文書のリンク先が、そのプラグインの根の外にある（利用側ではキャッシュに入った根の中だけが読まれる。外の文書は GitHub の絶対 URL で指す）
  - リンク先（または同じファイル内）に、アンカーに合う見出しが無い
  - `ready_wait_merge.sh` の中の判断のパスにファイルが無い（番号だけでファイル名が無いものも含む）
  - 散文の参照 `<ファイル>.md の「見出し」`・`[文字列](<ファイル>.md)「見出し」`（「の」は省いてよい）が、実在しないファイルや、その見出しを含まない文書を指す
    （`docs/research/` は当時の文言の引用を含むので見ない。ファイル名は文書からの相対 → リポ直下からの相対 → リポ内で末尾が一意に合うファイルの順に探す。見出しは部分一致で、前後の記号・番号を許す）

終了コード: 0 = すべて解決する / 1 = 切れたリンクあり / 3 = 入力が読めない（--root が無い・UTF-8 でない対象ファイル）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

from doc_links import LINK, PROSE_LINK, PROSE_NAME, SCHEME, documents, link_path, outside_fences, resolve_named
from runbook_section import sections

RECORDS = ("docs", "research")  # 日付つきの調査記録は、当時の文書の文言を引用するので散文の参照を見ない
SCRIPTS_CITING_DECISIONS = ("plugins/dev-workflow/scripts/ready_wait_merge.sh",)
DECISION_PATH = re.compile(r"docs/decisions/[A-Za-z0-9_.-]+")


def heading_texts(path: Path) -> list[str]:
    return [title for _level, title, _line, _body in sections(path)]


def heading_slugs(path: Path) -> set[str]:
    """GitHub が見出しから作るアンカー（小文字・空白は -・句読点は除く）を集める。"""
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heading_texts(path)}


def plugin_root(root: Path, doc: Path) -> Path | None:
    """文書が `plugins/<プラグイン>/` 配下なら、そのプラグインの根。それ以外は None。"""
    parts = doc.relative_to(root).parts
    return root / parts[0] / parts[1] if parts[0] == "plugins" and len(parts) > 2 else None


def broken_links(root: Path) -> list[str]:
    problems = []
    for doc in documents(root):
        plugin = plugin_root(root, doc)
        for target, anchor in LINK.findall(outside_fences(doc.read_text(encoding="utf-8"))):
            path = link_path(root, doc, target)
            if path is None:
                continue
            dest = path.resolve()
            is_url = SCHEME.match(target) is not None
            label = f"{doc.relative_to(root)} -> {target}"
            if not is_url and plugin is not None and not dest.is_relative_to(plugin.resolve()):
                problems.append(f"{label}（プラグインの根の外）")
            elif not dest.exists() or (
                anchor and dest.suffix == ".md" and unquote(anchor) not in heading_slugs(dest)
            ):
                problems.append(label + (f"#{anchor}" if anchor else ""))
    return problems


def broken_prose_references(root: Path) -> list[str]:
    problems = []
    for doc in documents(root):
        if doc.relative_to(root).parts[:2] == RECORDS:
            continue
        text = outside_fences(doc.read_text(encoding="utf-8"))
        for target, quoted in PROSE_LINK.findall(text) + [(name, quote) for name, quote in PROSE_NAME.findall(text)]:
            if SCHEME.match(target) or target.startswith("."):
                path = link_path(root, doc, target)
                if path is None:
                    continue
                dest: Path | None = path.resolve()
            else:
                dest = resolve_named(root, doc, target)
            label = f"{doc.relative_to(root)} -> {target} の「{quoted}」"
            if dest is None or not dest.is_file():
                problems.append(f"{label}（ファイルが無い）")
            elif dest.suffix == ".md" and not any(quoted in h for h in heading_texts(dest)):
                problems.append(f"{label}（その見出しが無い）")
    return problems


def broken_decision_paths(root: Path) -> list[str]:
    problems = []
    for name in SCRIPTS_CITING_DECISIONS:
        script = root / name
        if not script.is_file():
            continue
        for found in DECISION_PATH.findall(script.read_text(encoding="utf-8")):
            path = found.rstrip(".")  # 文末の句点はパスに含めない
            if not (root / path).is_file():
                problems.append(f"{name} -> {path}")
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = broken_links(args.root) + broken_prose_references(args.root) + broken_decision_paths(args.root)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
