#!/usr/bin/env python3
"""docs/decisions/ の判断を変えた差分に、冒頭の引用ブロックと索引の追記があるかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。
`base...HEAD` の差分（merge-base と HEAD のコミット済みの中身）で見る。
  - 形 A: 既にある判断の本文（冒頭の引用ブロックより後）が変わったのに、冒頭の引用ブロックか、索引（docs/decisions/README.md）の行のどちらかが変わっていない。

  - 形 B: 冒頭の引用ブロックに別の判断へのリンクを足したのに、相手の冒頭の引用ブロックから戻るリンクが無い。前からある片側だけのリンクは見ない。

終了コード: 0 = 該当なし / 1 = 追記の漏れあり / 3 = 入力が読めない（--root が無い・--base が引けない）。
"""

from __future__ import annotations

import argparse
import posixpath
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from doc_links import LINK, link_path

DECISIONS = "docs/decisions"
INDEX = f"{DECISIONS}/README.md"
DECISION_FILE = re.compile(rf"^{DECISIONS}/(\d{{4}})-[^/]+\.md$")
INDEX_ROW = re.compile(r"^\|\s*\[(\d{4})\]\(")
LINK_URL = re.compile(r"(\]\()[^)\s]*")
DECLARATION = "Decision-Note-Not-Needed"
DECLARED = re.compile(rf"^{DECLARATION}:[ \t]*(\d{{4}})[ \t]+\S", re.MULTILINE)


@dataclass(frozen=True)
class Decision:
    path: str
    quote: list[str]
    body: list[str]


def git(root: Path, *args: str) -> str:
    """`git -C root args...` の標準出力。失敗したら OSError。"""
    result = subprocess.run(["git", "-C", str(root), "-c", "core.quotePath=false", *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {args[0]} が失敗しました")
    return result.stdout


def meaning(lines: list[str]) -> list[str]:
    """中身を比べる形にする。リンク先の URL と空行（引用ブロックの中の `>` だけの行を含む）は、中身に数えない。"""
    return [LINK_URL.sub(r"\1", line) for line in lines if line.strip() not in ("", ">")]


def split(path: str, text: str) -> Decision:
    """題の行より後を、冒頭の引用ブロックと本文に分ける。引用ブロックの中の空行は引用ブロックに含める。"""
    rest = text.split("\n")[1:]
    end = next((i for i, line in enumerate(rest) if line.strip() and not line.startswith(">")), len(rest))
    return Decision(path, rest[:end], meaning(rest[end:]))


def linked(decision: Decision) -> set[str]:
    """冒頭の引用ブロックがリンクしている判断の番号。"""
    found = set()
    for target, _anchor in LINK.findall("\n".join(decision.quote)):
        path = link_path(Path(), Path(decision.path), target, decode_relative=True) if target else None
        if path and (match := DECISION_FILE.match(posixpath.normpath(path.as_posix()))):
            found.add(match.group(1))
    return found


def snapshot(root: Path, rev: str) -> tuple[dict[str, Decision], dict[str, list[str]]]:
    """`rev` の (番号 -> 判断, 番号 -> 索引の行)。"""
    decisions = {}
    paths = git(root, "ls-tree", "--name-only", rev, f"{DECISIONS}/").splitlines()
    for path in paths:
        if match := DECISION_FILE.match(path):
            decisions[match.group(1)] = split(path, git(root, "show", f"{rev}:{path}"))
    rows = {}
    if INDEX in paths:
        for line in git(root, "show", f"{rev}:{INDEX}").split("\n"):
            if match := INDEX_ROW.match(line):
                rows[match.group(1)] = meaning([line])
    return decisions, rows


def declared(root: Path, base: str) -> set[str]:
    """`base..HEAD` のコミットメッセージが、追記が要らないと理由つきで宣言した番号。"""
    return set(DECLARED.findall(git(root, "log", "--format=%B", f"{base}..HEAD")))


def problems(root: Path, base: str) -> list[str]:
    old, old_rows = snapshot(root, git(root, "merge-base", base, "HEAD").strip())
    new, new_rows = snapshot(root, "HEAD")
    skipped = declared(root, base)
    found = []
    for number, decision in sorted(new.items()):
        before = old.get(number)
        if before is None or decision.body == before.body or number in skipped:
            continue
        missing = []
        if meaning(decision.quote) == meaning(before.quote):
            missing.append("冒頭の引用ブロック")
        if new_rows.get(number) == old_rows.get(number):
            missing.append(f"索引の行（{INDEX}）")
        if missing:
            found.append(
                f"{decision.path}: 判断 {number} の本文が変わったのに、{'と'.join(missing)}が変わっていません。"
                f"足すか、中身を変えない差分なら、コミットメッセージに `{DECLARATION}: {number} <理由>` の 1 行を書く")
    for number, decision in sorted(new.items()):
        before = old.get(number)
        added = linked(decision) - (linked(before) if before else set()) - {number}
        for other in sorted(added):
            if other in new and number not in linked(new[other]):
                found.append(f"{new[other].path}: 判断 {number} の冒頭の引用ブロックが判断 {other} へのリンクを足したのに、{other} の冒頭の引用ブロックに {number} へのリンクがありません")
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", required=True, help="比べる元（ブランチ・コミット）。base...HEAD の差分を見る")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        found = problems(args.root, args.base)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
