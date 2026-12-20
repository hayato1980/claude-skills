#!/usr/bin/env python3
"""文書の相対リンクが、存在するファイルの存在する見出しを指しているかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。
対象は --root 配下の README.md・docs/・plugins/ の .md。フェンス付きコードブロックの中は読まない。

切れ方の種類:
  - リンク先のファイルが無い
  - `plugins/<プラグイン>/` 配下の文書のリンク先が、そのプラグインの根の外にある（利用側ではキャッシュに入った根の中だけが読まれる。外の文書は GitHub の絶対 URL で指す）
  - リンク先（または同じファイル内）に、アンカーに合う見出しが無い
  - 散文の参照 `<ファイル>.md の「見出し」`・`[文字列](<ファイル>.md)「見出し」`（「の」は省いてよい）が、実在しないファイルや、その見出しを含まない文書を指す
    （リンク先がこのリポ `hayato1980/claude-skills` の GitHub の blob URL なら、リポ内のパスに読み替える。ほかの外部 URL は見ない）
    （`docs/research/` は当時の文言の引用を含むので見ない。ファイル名は文書からの相対 → リポ直下からの相対 → リポ内で末尾が一意に合うファイルの順に探す。見出しは部分一致で、前後の記号・番号を許す）

終了コード: 0 = すべて解決する / 1 = 切れたリンクあり / 3 = 入力が読めない（--root が無い・UTF-8 でない .md）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

LINK = re.compile(r"\]\(([^)#\s]*)(?:#([^)\s]*))?(?:\s+\"[^\"]*\")?\)")
PROSE_LINK = re.compile(r"\[[^\]]*\]\(([^)\s#]*\.md)(?:#[^)\s]*)?(?:\s+\"[^\"]*\")?\)\s?の?「([^」]+)」")
PROSE_NAME = re.compile(r"`([^`\s]+\.md)`\s?の?「([^」]+)」")
BLOB = re.compile(r"^https://github\.com/hayato1980/claude-skills/blob/[^/]+/([^#?]+)")  # このリポ専用の CI なので固定
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
RECORDS = ("docs", "research")  # 日付つきの調査記録は、当時の文書の文言を引用するので散文の参照を見ない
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


def heading_texts(path: Path) -> list[str]:
    out = []
    for line in outside_fences(path.read_text(encoding="utf-8")).splitlines():
        m = re.match(r"#{1,6}\s+(.*?)\s*$", line)
        if m:
            out.append(m.group(1))
    return out


def heading_slugs(path: Path) -> set[str]:
    """GitHub が見出しから作るアンカー（小文字・空白は -・句読点は除く）を集める。"""
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heading_texts(path)}


def documents(root: Path, names: tuple[str, ...] = SCANNED) -> list[Path]:
    found: list[Path] = []
    for name in names:
        path = root / name
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found += path.rglob("*.md")
    return sorted(found)


def plugin_root(root: Path, doc: Path) -> Path | None:
    """文書が `plugins/<プラグイン>/` 配下なら、そのプラグインの根。それ以外は None。"""
    parts = doc.relative_to(root).parts
    return root / parts[0] / parts[1] if parts[0] == "plugins" and len(parts) > 2 else None


def broken_links(root: Path) -> list[str]:
    problems = []
    for doc in documents(root):
        plugin = plugin_root(root, doc)
        for target, anchor in LINK.findall(outside_fences(doc.read_text(encoding="utf-8"))):
            if SCHEME.match(target):
                continue
            dest = (doc.parent / target).resolve() if target else doc.resolve()
            label = f"{doc.relative_to(root)} -> {target}"
            if plugin is not None and not dest.is_relative_to(plugin.resolve()):
                problems.append(f"{label}（プラグインの根の外）")
            elif not dest.exists() or (
                anchor and dest.suffix == ".md" and unquote(anchor) not in heading_slugs(dest)
            ):
                problems.append(label + (f"#{anchor}" if anchor else ""))
    return problems


def resolve_named(root: Path, doc: Path, name: str) -> Path | None:
    """散文の参照のファイル名を、文書からの相対 → リポ直下からの相対 → 名前が一意なファイルの順に探す。"""
    for base in (doc.parent, root):
        if (base / name).is_file():
            return (base / name).resolve()
    tail = "/" + name
    same_name = [p for p in documents(root) if ("/" + p.relative_to(root).as_posix()).endswith(tail)]
    return same_name[0] if len(same_name) == 1 else None


def repo_path(target: str) -> str | None:
    """このリポの GitHub の blob URL（`https://github.com/<owner>/<repo>/blob/<branch>/<パス>`）のパス。それ以外は None。"""
    m = BLOB.match(target)
    return unquote(m.group(1)) if m else None


def broken_prose_references(root: Path) -> list[str]:
    problems = []
    for doc in documents(root):
        if doc.relative_to(root).parts[:2] == RECORDS:
            continue
        text = outside_fences(doc.read_text(encoding="utf-8"))
        for target, quoted in PROSE_LINK.findall(text) + [(name, quote) for name, quote in PROSE_NAME.findall(text)]:
            if SCHEME.match(target):
                inside = repo_path(target)
                if inside is None:
                    continue
                dest: Path | None = (root / inside).resolve()
            elif target.startswith("."):
                dest = (doc.parent / target).resolve()
            else:
                dest = resolve_named(root, doc, target)
            label = f"{doc.relative_to(root)} -> {target} の「{quoted}」"
            if dest is None or not dest.is_file():
                problems.append(f"{label}（ファイルが無い）")
            elif dest.suffix == ".md" and not any(quoted in h for h in heading_texts(dest)):
                problems.append(f"{label}（その見出しが無い）")
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = broken_links(args.root) + broken_prose_references(args.root)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
