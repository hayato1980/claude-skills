"""`body-check`: PR 本文の識別子と数値が、`git diff <base>...HEAD` と合っているかを確かめる（コードブロックの中は見ない）。

見るもの:
- 識別子: バッククォートで囲んだ語（`count`・`Env.run`・`docs/a.md`・`f()`）が、差分に語として出てくるか。`A.b` の形は各要素を別々に探す（差分では `class A` と `def b` に分かれる）。`--base` の値そのものは見ない。
- ファイル数: 「N ファイル」が、変更ファイル数（改名は 1 件）と合うか。
- 文字数: 同じ行の変更ファイル（パスかベース名）の「N 文字」が、HEAD でのそのファイルの文字数と合うか。「N 文字から」の N は変更前の値なので見ない。
- テスト件数: 「テストを N 件追加」「N 件のテストを追加」が、差分で足した `def test_` の数と合うか。
数値は桁区切りのカンマを除いて読む。

警告は 1 行ずつ標準出力に出る。差分に無いのが本当の文（「`x.py` は無変更」など）にも出るので、警告ごとに文の意味を確かめ、食い違いなら本文を直す。
拾えないもの: 文の意味と差分の不一致、上の形から外れる数値（「テスト 1000 件通過」「約 190KB」「4 か所」など）。
終了コード: 0 = 警告なし / 1 = 警告あり / 3 = 入力を読めない（差分・本文・ファイルの取得に失敗）。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable

from .environment import git_in_repo
from .port import GitHub

ReadFile = Callable[[str], str]  # HEAD でのファイルの中身

EXIT_WARNINGS = 1
EXIT_INPUT = 3

CODE_SPAN = re.compile(r"`([^`\n]+)`")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
IDENTIFIER = re.compile(r"[A-Za-z_][\w.\-/]*(?:\(\))?")
PATH_LIKE = re.compile(r"/|\.(?:py|md|sh|json|ya?ml|toml|txt|words)$")
NUMBER = r"(\d[\d,]*)"
FILE_COUNT = re.compile(NUMBER + r" ファイル")
CHAR_COUNT = re.compile(NUMBER + r" 文字(?!から)")
ADDED_TESTS = re.compile(r"テスト(?:を)? ?" + NUMBER + r" 件(?:を)?追加|" + NUMBER + r" 件の?テスト(?:を)?追加")
ADDED_TEST_DEF = re.compile(r"^\+\s*(?:async )?def test_", re.MULTILINE)


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _in(text: str, name: str) -> bool:
    """`name` が `text` に語として（前後が英数字・`_` でなく）出てくるか。"""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


def _in_diff(name: str, diff: str) -> bool:
    name = name.removesuffix("()")
    if PATH_LIKE.search(name):
        return _in(diff, name)
    return all(_in(diff, part) for part in name.split(".") if part)  # `Env.run` は差分では `class Env` と `def run` に分かれる


def missing_identifiers(body: str, diff: str, base: str) -> list[str]:
    spans = dict.fromkeys(s for s in CODE_SPAN.findall(body) if IDENTIFIER.fullmatch(s) and s != base)
    return [f"本文の `{name}` が差分に無い" for name in spans if not _in_diff(name, diff)]


def numeric_mismatches(body: str, diff: str, changed: list[str], read_file: ReadFile) -> list[str]:
    """本文の数値のうち、実測と合わないもの（見る形は module の docstring）。`changed` は変更ファイルの一覧（GitHub と同じ数え方）。"""
    out: list[str] = []
    added_tests = len(ADDED_TEST_DEF.findall(diff))
    chars: dict[str, int] = {}  # 1 ファイルを 1 回だけ読む

    def length(path: str) -> int:
        if path not in chars:
            chars[path] = len(read_file(path))
        return chars[path]

    for line in body.splitlines():
        for m in FILE_COUNT.finditer(line):
            if _number(m.group(1)) != len(changed):
                out.append(f"本文の「{m.group(0)}」が実測（変更 {len(changed)} ファイル）と違う")
        named = {p for span in CODE_SPAN.findall(line) for p in changed if p == span or p.rsplit("/", 1)[-1] == span}
        for m in CHAR_COUNT.finditer(line):
            if named and _number(m.group(1)) not in {length(p) for p in named}:
                actual = ", ".join(f"{p} は {length(p)} 文字" for p in sorted(named))
                out.append(f"本文の「{m.group(0)}」が実測（{actual}）と違う")
        for m in ADDED_TESTS.finditer(line):
            if _number(m.group(1) or m.group(2)) != added_tests:
                out.append(f"本文の「{m.group(0)}」が実測（足したテスト {added_tests} 件）と違う")
    return out


def check(body: str, diff: str, changed: list[str], read_file: ReadFile, base: str) -> list[str]:
    body = FENCE.sub("", body)  # どこまでを本文として見るかは、ここ 1 か所で決める
    return missing_identifiers(body, diff, base) + numeric_mismatches(body, diff, changed, read_file)


def run(argv: list[str], make_github: Callable[[str], GitHub]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh body-check", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pr", type=int, required=True, help="PR 番号")
    ap.add_argument("--base", default="origin/main", help="差分の基準（既定 origin/main）。`<base>...HEAD` を取る")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    args = ap.parse_args(argv)
    try:
        from .environment import default_repo

        body = make_github(args.repo or default_repo()).pull_body(args.pr)
        span = f"{args.base}...HEAD"
        diff = git_in_repo("diff", "--no-color", "--no-ext-diff", "--no-renames", span)
        changed = git_in_repo("diff", "--name-only", "--no-ext-diff", span).splitlines()  # 改名は 1 件（GitHub の Files changed と同じ）
        warnings = check(body, diff, changed, lambda path: git_in_repo("show", f"HEAD:{path}"), args.base)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    for line in warnings:
        print(line)
    return EXIT_WARNINGS if warnings else 0
