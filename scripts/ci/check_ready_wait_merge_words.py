#!/usr/bin/env python3
"""ready_wait_merge.sh の結果の語彙が、正本・スクリプト・runbook 7-2c で一致しているか調べる。

このリポ自身の CI 用（利用側リポへは配らない）。テキストを走査すること自体が目的なので、テストではなく CI のステップに置く（判断 0007）。

正本（--words）の各行は `<語> <終了コード> <do|judge> <次にやること>`。次を調べる:
  - 全語が `do` か `judge` と、空でない次にやること（第 3・4 列）を持つ。
  - スクリプトが出す語（`die <語>` と `RESULT="<語>"`）がすべて正本にあり、正本の語はすべてスクリプトが出す。
  - runbook 7-2c の「語彙:」行が、正本と同じ語を同じ終了コードの組で挙げている。
  - runbook 7-2c の表の第 1 列にある語らしいもの（バッククォートで囲んだ小文字とハイフンだけの語）は、すべて正本にあり、`judge` の語である。
    表は `judge` の語の判断の基準だけを持つ（`do` の手順は正本の第 4 列だけが持つ）。全語の行が並ぶことは求めない。

終了コード: 0=一致 / 1=不一致 / 3=読めない。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from runbook_section import read_section

SECTION_HEADING = "7-2c. 結果が merged 以外のとき —— 結果の対応表"
WORD = re.compile(r"^[a-z]+(?:-[a-z]+)*$")
SCRIPT_WORDS = re.compile(r'(?:\bdie\s+|\bRESULT=")([a-z]+(?:-[a-z]+)*)')
TICKED = re.compile(r"`([^`]+)`")


def read_words(path: Path) -> tuple[dict[str, int], set[str], list[str]]:
    """正本の語と終了コード、`judge` の語、第 3・4 列の不備（`<語>: ...`）を返す。"""
    words: dict[str, int] = {}
    judge_words: set[str] = set()
    problems: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        word, code, *rest = line.split(maxsplit=3)
        words[word] = int(code)
        if len(rest) < 2 or rest[0] not in {"do", "judge"} or not rest[1].strip():
            problems.append(f"{path}: {word}: 第 3 列は do / judge、第 4 列は空でない次にやること")
        elif rest[0] == "judge":
            judge_words.add(word)
    return words, judge_words, problems


def vocabulary_line(body: str) -> dict[str, int]:
    line = next((x for x in body.splitlines() if x.startswith("語彙:")), None)
    if line is None:
        raise ValueError("7-2c に「語彙:」で始まる行が無い")
    found: dict[str, int] = {}
    parts = re.split(r"（終了コード\s*(\d+)）", line.split("。時間は")[0])
    # parts: [語の並び, コード, 語の並び, コード, ...末尾]
    for chunk, code in zip(parts[0::2], parts[1::2]):
        for word in TICKED.findall(chunk):
            found[word] = int(code)
    return found


def table_first_column_words(body: str) -> set[str]:
    words: set[str] = set()
    for line in body.splitlines():
        if not line.startswith("|") or set(line) <= set("|- "):
            continue
        first = line.split("|")[1]
        words.update(w for w in TICKED.findall(first) if WORD.match(w))
    return words


def check(words_file: Path, script: Path, runbook: Path) -> list[str]:
    canonical, judge_words, problems = read_words(words_file)

    emitted = set(SCRIPT_WORDS.findall(script.read_text(encoding="utf-8")))
    for w in sorted(emitted - canonical.keys()):
        problems.append(f"{script}: 正本に無い語を出している: {w}")
    for w in sorted(canonical.keys() - emitted):
        problems.append(f"{script}: 正本の語を出していない: {w}")

    body = read_section(runbook, SECTION_HEADING)
    if not body.strip():
        raise ValueError(f"runbook に見出し「{SECTION_HEADING}」が無い")
    listed = vocabulary_line(body)
    for w in sorted(canonical.keys() - listed.keys()):
        problems.append(f"{runbook}: 語彙行に無い語: {w}")
    for w in sorted(listed.keys() - canonical.keys()):
        problems.append(f"{runbook}: 語彙行にあって正本に無い語: {w}")
    for w in sorted(canonical.keys() & listed.keys()):
        if canonical[w] != listed[w]:
            problems.append(f"{runbook}: 語彙行の終了コードが正本と違う: {w}（正本 {canonical[w]}、語彙行 {listed[w]}）")

    in_table = table_first_column_words(body)
    for w in sorted(in_table - canonical.keys()):
        problems.append(f"{runbook}: 表の第 1 列にあって正本に無い語: {w}")
    for w in sorted((in_table & canonical.keys()) - judge_words):
        problems.append(f"{runbook}: 表の第 1 列に judge でない語がある（do の手順は正本だけが持つ）: {w}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--words", required=True, type=Path)
    parser.add_argument("--script", required=True, type=Path)
    parser.add_argument("--runbook", required=True, type=Path)
    args = parser.parse_args()
    try:
        problems = check(args.words, args.script, args.runbook)
    except (OSError, UnicodeDecodeError, ValueError, StopIteration) as e:
        print(f"読めない: {e!r}", file=sys.stderr)
        return 3
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
