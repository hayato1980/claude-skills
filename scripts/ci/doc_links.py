"""文書の検査（check_*.py）が共有する、文書の列挙・フェンスの除外・リンクの形・行き先の解決。

このリポ自身の CI 用（利用側リポへは配らない）。検査ではないので、単独では何も実行しない。
行き先の解決は「パスを返す」だけで、実在するかは呼び手が確かめる（孤立の検査は、差分前の文書のリンクも解決する）。
"""

from __future__ import annotations

import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from runbook_section import lines

LINK = re.compile(r"\]\(([^)#\s]*)(?:#([^)\s]*))?(?:\s+\"[^\"]*\")?\)")
PROSE_LINK = re.compile(r"\[[^\]]*\]\(([^)\s#]*\.md)(?:#[^)\s]*)?(?:\s+\"[^\"]*\")?\)\s?の?「([^」]+)」")
PROSE_NAME = re.compile(r"`([^`\s]+\.md)`\s?の?「([^」]+)」")
BLOB = re.compile(r"^https://github\.com/hayato1980/claude-skills/blob/[^/]+/([^#?]+)")  # このリポ専用の CI なので固定
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
SCANNED = ("README.md", "docs", "plugins")


def outside_fences(text: str) -> str:
    """フェンス付きコードブロックの内側の行（開閉の行を含む）を除いた本文を返す。"""
    return "\n".join(line.rstrip("\r\n") for _no, line, fenced in lines(text) if not fenced)


def documents(root: Path, names: tuple[str, ...] = SCANNED) -> list[Path]:
    found: list[Path] = []
    for name in names:
        path = root / name
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found += path.rglob("*.md")
    return sorted(found)


def is_document(rel: str) -> bool:
    """リポ直下からの相対パス `rel` が、`documents` の対象になる .md か。ファイルは無くてもよい。"""
    return rel.endswith(".md") and any(rel == name or rel.startswith(f"{name}/") for name in SCANNED)


def repo_path(target: str) -> str | None:
    """このリポの GitHub の blob URL（`https://github.com/<owner>/<repo>/blob/<branch>/<パス>`）のパス。それ以外は None。"""
    m = BLOB.match(target)
    return unquote(m.group(1)) if m else None


def link_path(root: Path, doc: Path, target: str, *, decode_relative: bool = False) -> Path | None:
    """文書 `doc` のリンクの `target` が指すパス。このリポの外の URL は None。

    空の `target`（ファイル内のアンカー）は文書自身。実在は確かめず、`..` も畳まない。
    blob URL のパスの % エンコードは解く。相対パスは `decode_relative` のときだけ解く（外部 URL かは解く前の `target` で決める）。
    相対パスを解くのは `linked_paths`（孤立の検査と判断の追記の検査が使う）だけで、リンク切れの検査は書かれたままのパスを確かめる。揃えるとどちらかの検査の結果が変わるので、分けている。
    """
    if SCHEME.match(target):
        inside = repo_path(target)
        return None if inside is None else root / inside
    if not target:
        return doc
    return doc.parent / (unquote(target) if decode_relative else target)


def linked_paths(doc: str, text: str) -> list[str]:
    """文書 `doc`（リポ直下からの相対）の本文のリンクが指す、リポ直下からの相対パス。

    このリポの外の URL とファイル内のアンカーは除く。`..` は畳み、相対パスの % エンコードは解く。
    手順書は利用側へ配られるので、リポ内の文書への参照は GitHub の blob URL で書くことが多く、それも相対パスと同じに数える。
    """
    found = []
    for target, _anchor in LINK.findall(text):
        if target and (path := link_path(Path(), Path(doc), target, decode_relative=True)) is not None:
            found.append(posixpath.normpath(path.as_posix()))
    return found


def prose_path(root: Path, doc: Path, target: str) -> Path | None:
    """散文の参照 `target` が指すパス。このリポの外の URL は None。

    URL と `.` 始まりはリンクと同じに解決する。ほかはファイル名とみなし、文書からの相対 → リポ直下からの相対 → 名前が一意なファイルの順に探す。
    見つからないときは、存在しないパスを返す（実在は呼び手が確かめる）。
    """
    if SCHEME.match(target) or target.startswith("."):
        path = link_path(root, doc, target)
        return None if path is None else path.resolve()
    for base in (doc.parent, root):
        if (base / target).is_file():
            return (base / target).resolve()
    tail = "/" + target
    same_name = [p for p in documents(root) if ("/" + p.relative_to(root).as_posix()).endswith(tail)]
    return same_name[0] if len(same_name) == 1 else doc.parent / target
