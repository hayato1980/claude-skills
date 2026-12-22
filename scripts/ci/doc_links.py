"""文書の検査（check_*.py）が共有する、文書の列挙・フェンスの除外・リンクの形・行き先の解決。

このリポ自身の CI 用（利用側リポへは配らない）。検査ではないので、単独では何も実行しない。
行き先の解決は「パスを返す」だけで、実在するかは呼び手が確かめる（孤立の検査は、差分前の文書のリンクも解決する）。
"""

from __future__ import annotations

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
    """
    if SCHEME.match(target):
        inside = repo_path(target)
        return None if inside is None else root / inside
    if not target:
        return doc
    return doc.parent / (unquote(target) if decode_relative else target)


def resolve_named(root: Path, doc: Path, name: str) -> Path | None:
    """散文の参照のファイル名を、文書からの相対 → リポ直下からの相対 → 名前が一意なファイルの順に探す。"""
    for base in (doc.parent, root):
        if (base / name).is_file():
            return (base / name).resolve()
    tail = "/" + name
    same_name = [p for p in documents(root) if ("/" + p.relative_to(root).as_posix()).endswith(tail)]
    return same_name[0] if len(same_name) == 1 else None
