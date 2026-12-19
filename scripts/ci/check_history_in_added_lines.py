#!/usr/bin/env python3
"""手順書と hook の差し込み文の追加行に、経緯が入っていないかを確かめる（判断 0021）。

このリポ自身の CI 用（利用側リポへは配らない）。
--base との差分の追加行だけを見る。既存の行は見ない。
対象:
  - plugins/*/skills/ の .md（手順書）
  - plugins/*/hooks/ の .sh と plugins/*/scripts/pr_creation/ の .py（差し込み文を持つスクリプト。コメント行は除く）
差分の中で別の場所へ動いただけの行（同じ文が削除側にもある）は見ない。

終了コード: 0 = 該当なし / 1 = 経緯あり / 3 = 入力が読めない（--root が無い・--base が引けない）。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

REFERENCE = re.compile(r"(?:→|->)\s*#\d+|[（(]#\d+[）)]")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{4}年\d{1,2}月")
PHRASE = re.compile(r"以前は|で見つかった|例がある")
FILE_NAME_WITH_DATE = re.compile(r"[\w./-]*\d{4}-\d{2}(?:-\d{2})?[\w./-]*\.md")
COMMENT = re.compile(r"\s*#")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")
HINT = "経緯は判断記録・research・issue へ移し、手順と理由 1 文だけを残す（判断 0021）"


def in_scope(path: str) -> str | None:
    """対象なら "doc" か "script"、対象外なら None。"""
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or parts[0] != "plugins":
        return None
    if parts[2] == "skills" and path.endswith(".md"):
        return "doc"
    if parts[2] == "hooks" and path.endswith(".sh"):
        return "script"
    if parts[2:4] == ("scripts", "pr_creation") and path.endswith(".py"):
        return "script"
    return None


def history_in(line: str) -> str | None:
    """行に経緯の形があれば、その部分。無ければ None。日付入りファイル名の research へのリンクは見ない。"""
    text = FILE_NAME_WITH_DATE.sub("", line)
    for pattern in (REFERENCE, DATE, PHRASE):
        match = pattern.search(text)
        if match:
            return match.group(0)
    return None


def added_lines(diff: str) -> tuple[list[tuple[str, int, str]], Counter[str]]:
    """差分から、追加行 (パス, 行番号, 本文) と、削除行の本文の数を取り出す。"""
    added: list[tuple[str, int, str]] = []
    removed: Counter[str] = Counter()
    path = ""
    number = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else ""
        elif raw.startswith("--- "):
            continue
        elif (hunk := HUNK.match(raw)):
            number = int(hunk.group(1))
        elif raw.startswith("+"):
            added.append((path, number, raw[1:]))
            number += 1
        elif raw.startswith("-"):
            removed[raw[1:]] += 1
    return added, removed


def findings(diff: str) -> list[str]:
    added, removed = added_lines(diff)
    problems = []
    for path, number, line in added:
        kind = in_scope(path)
        if kind is None:
            continue
        if kind == "script" and (COMMENT.match(line) or not line.strip()):
            continue
        if removed[line] > 0:
            removed[line] -= 1
            continue
        found = history_in(line)
        if found:
            problems.append(f"{path}:{number}: 経緯の形「{found}」。{HINT}")
    return problems


def diff_against(root: Path, base: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--unified=0", "--no-color", "--no-ext-diff", f"{base}...HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git diff が失敗しました（{base}）")
    return result.stdout


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", required=True, help="比べる元（ブランチ・コミット）。base...HEAD の差分を見る")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = findings(diff_against(args.root, args.base))
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
