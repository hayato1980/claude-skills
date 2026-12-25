"""差分の検査（check_*.py）が共有する、git の実行と、`base...HEAD` の差分の取得と解析。

unified diff の読み取り（`diff --git` / `---` / `+++` / `@@`）はここだけが持つ。
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)")


@dataclass(frozen=True)
class Change:
    """差分の 1 行。kind が `+` なら追加行（number は新側の行番号）、`-` なら削除行（number は旧側の行番号）。

    old_path / new_path は `a/` `b/` を除いたパス。`/dev/null` の側（追加のみ・削除のみのファイル）は空文字列。
    """

    old_path: str
    new_path: str
    kind: Literal["+", "-"]
    number: int
    text: str


def parse(text: str) -> list[Change]:
    """unified diff を、追加行と削除行の列にする。

    行は `\n` だけで割る。`@@` を読むまでの `--- ` / `+++ ` はファイルヘッダ、読んだあとの `+` / `-` で始まる行は本文（`++ ` や `-- ` で始まる行を含む）。
    """
    found: list[Change] = []
    old_path = new_path = ""
    old_number = new_number = 0
    in_hunk = False
    for raw in text.split("\n"):  # splitlines は本文の \x0c などでも割って行番号をずらす
        if raw.startswith("diff --git "):
            in_hunk = False
            old_path = new_path = ""
        elif not in_hunk and raw.startswith("--- "):
            old_path = raw[6:] if raw.startswith("--- a/") else ""
        elif not in_hunk and raw.startswith("+++ "):
            new_path = raw[6:] if raw.startswith("+++ b/") else ""
        elif (hunk := HUNK.match(raw)):
            in_hunk = True
            old_number, new_number = int(hunk.group(1)), int(hunk.group(2))
        elif in_hunk and raw.startswith("+"):
            found.append(Change(old_path, new_path, "+", new_number, raw[1:]))
            new_number += 1
        elif in_hunk and raw.startswith("-"):
            found.append(Change(old_path, new_path, "-", old_number, raw[1:]))
            old_number += 1
        elif in_hunk and raw.startswith(" "):
            old_number += 1
            new_number += 1
    return found


def changes(root: Path, base: str, *paths: str) -> list[Change]:
    """`base...HEAD` の追加行・削除行（`paths` があればその下だけ）。取れなければ OSError。"""
    return parse(_diff_text(root, base, *paths))


def _diff_text(root: Path, base: str, *paths: str) -> str:
    """`git diff --unified=0 base...HEAD`（`paths` があればその下だけ）。取れなければ OSError。"""
    return git(root, "diff", "--unified=0", "--no-renames", "--no-color", "--no-ext-diff", f"{base}...HEAD", *(["--", *paths] if paths else []))


def git(root: Path, *args: str) -> str:
    """`git -C root args...` の標準出力。失敗したら OSError。"""
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {args[0]} が失敗しました")
    return result.stdout
