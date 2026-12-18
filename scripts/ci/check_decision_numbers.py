#!/usr/bin/env python3
"""docs/decisions/ の判断の番号が重複していないか、README.md の索引と過不足がないか、
（--pr 付きなら）この PR が足した番号を開いている別の PR も足していないかを確かめる。

並行する PR が同じ番号を取ると、ファイル名が違うので git は衝突を報せない。それをここで落とす。
このリポ自身の CI 用。

--pr を渡すと（その PR の番号）、開いている別の PR が足した判断の番号とも重複を見る（自分の PR は除く）。
GitHub API は GITHUB_API_URL（既定 https://api.github.com）・GITHUB_REPOSITORY・GITHUB_TOKEN で向ける。
開いている PR を読めないときは、今の main だけの検査に戻り、その旨を標準出力に出す（落とさない）。

終了コード: 0 = 問題なし / 1 = 番号の重複、または索引との過不足 / 3 = docs/decisions/ が読めない。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

NUMBERED = re.compile(r"^(\d{4})-.+\.md$")
ADDED_DECISION = re.compile(r"^docs/decisions/(\d{4})-[^/]+\.md$")
INDEX_LINK = re.compile(r"\]\(\./(\d{4}-[^)\s]+\.md)\)")


def api_get(base: str, token: str, path: str) -> list[dict]:
    req = urllib.request.Request(f"{base}{path}", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def paged(base: str, token: str, path: str) -> list[dict]:
    items: list[dict] = []
    for page in range(1, 51):
        batch = api_get(base, token, f"{path}?per_page=100&page={page}")
        items.extend(batch)
        if len(batch) < 100:
            break
    return items


def added_decisions(base: str, token: str, repo: str, pr: int) -> list[tuple[str, str]]:
    """PR が足した判断ファイルを [(番号, ファイル名)] で返す。"""
    files = paged(base, token, f"/repos/{repo}/pulls/{pr}/files")
    return [(m.group(1), f["filename"].rsplit("/", 1)[1]) for f in files if f["status"] == "added" and (m := ADDED_DECISION.match(f["filename"]))]


def open_pr_collisions(own_pr: int) -> list[str]:
    """この PR が足した番号を、開いている別の PR も足していれば、その説明を返す。読めなければ OSError・ValueError・KeyError。

    比べる側は「この PR が足した判断」だけ。main にある番号と他の PR がぶつかっても、判断を足していないこの PR は落とさない。
    """
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", "")
    if not repo or not token:
        raise OSError("GITHUB_REPOSITORY か GITHUB_TOKEN がありません")
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    mine = dict(added_decisions(base, token, repo, own_pr))
    if not mine:
        return []
    problems = []
    for pr in paged(base, token, f"/repos/{repo}/pulls"):
        number = pr["number"]
        if number == own_pr:
            continue
        for num, fname in added_decisions(base, token, repo, number):
            if num in mine:
                problems.append(f"判断の番号 {num} を開いている PR #{number} も足しています: {fname}（この PR: {mine[num]}）")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--pr", type=int, help="この PR の番号。渡すと開いている別の PR とも番号を比べる")
    args = parser.parse_args()
    decisions = args.root / "docs" / "decisions"
    readme = decisions / "README.md"
    try:
        names = sorted(p.name for p in decisions.iterdir() if NUMBERED.match(p.name))
        index_rows = INDEX_LINK.findall(readme.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めません: {e}", file=sys.stderr)
        return 3

    indexed = set(index_rows)
    problems = []
    by_number: dict[str, list[str]] = defaultdict(list)
    for name in names:
        by_number[NUMBERED.match(name).group(1)].append(name)
    for number, files in by_number.items():
        if len(files) > 1:
            problems.append(f"判断の番号 {number} が重複しています: {', '.join(files)}")
    for name in names:
        if name not in indexed:
            problems.append(f"索引（docs/decisions/README.md）に載っていません: {name}")
    for name, count in sorted(Counter(index_rows).items()):
        if count > 1:
            problems.append(f"索引に重複して載っています: {name}")
    for name in sorted(indexed - set(names)):
        problems.append(f"索引にあるがファイルがありません: {name}")

    if args.pr is not None:
        try:
            problems.extend(open_pr_collisions(args.pr))
        except (OSError, ValueError, KeyError) as e:
            print(f"開いている PR を読めないので、main だけで判定します: {e}")

    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
