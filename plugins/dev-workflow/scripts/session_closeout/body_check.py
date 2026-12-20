"""`body-check`: PR 本文に書いた識別子が、`git diff <base>...HEAD` に出てくるかを確かめる。

本文のバッククォートで囲んだ語のうち、識別子・パスの形（`_` `.` `/` を含む、または `()` で終わる）のものを、差分の文字列から探す。
差分に無いものを 1 行ずつ警告にする。コードブロック（```）の中は見ない。
終了コード: 0 = 食い違いなし / 1 = 警告あり（直すか、本文の言い方を確かめる）または入力を読めない。
拾えるのは識別子の食い違いまで。文の意味が差分と合わない食い違いは拾えない。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable

FetchBody = Callable[[int], str]

CODE_SPAN = re.compile(r"`([^`\n]+)`")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
IDENTIFIER = re.compile(r"[A-Za-z_][\w.\-/]*(?:\(\))?")
NOT_CHECKED = {"origin/main", "origin/HEAD"}  # 差分には現れないが、本文が普通に書く語


def _is_identifier(span: str) -> bool:
    return bool(IDENTIFIER.fullmatch(span)) and span not in NOT_CHECKED and (span.endswith("()") or any(c in span for c in "_./"))


def identifiers(body: str) -> list[str]:
    spans = CODE_SPAN.findall(FENCE.sub("", body))
    return list(dict.fromkeys(s for s in spans if _is_identifier(s)))


def missing_identifiers(body: str, diff: str) -> list[str]:
    return [f"本文の `{name}` が差分に無い" for name in identifiers(body) if name.removesuffix("()") not in diff]


CHANGED_FILE = re.compile(r"^diff --git a/.+ b/(.+)$", re.MULTILINE)
FILE_COUNT = re.compile(r"(\d+) ファイル")
CHAR_COUNT = re.compile(r"(\d+) 文字")
ADDED_TESTS = re.compile(r"(?:テスト[をは]? ?(\d+) 件|(\d+) 件の?テスト)")
ADDED_TEST_DEF = re.compile(r"^\+\s*(?:async )?def test_", re.MULTILINE)

ReadFile = Callable[[str], str]  # HEAD でのファイルの中身


def numeric_mismatches(body: str, diff: str, read_file: ReadFile) -> list[str]:
    """本文の数値のうち、実測と合わないもの。見る形は `N ファイル`（変更ファイル数）・`path … N 文字`（HEAD のそのファイルの文字数）・`テスト N 件`で「追加」の行（足した `def test_` の数）。"""
    out: list[str] = []
    changed = list(dict.fromkeys(CHANGED_FILE.findall(diff)))
    added_tests = len(ADDED_TEST_DEF.findall(diff))
    for line in FENCE.sub("", body).splitlines():
        for m in FILE_COUNT.finditer(line):
            if int(m.group(1)) != len(changed):
                out.append(f"本文の「{m.group(0)}」が実測（変更 {len(changed)} ファイル）と違う")
        paths = [p for p in CODE_SPAN.findall(line) if p in changed]
        for m in CHAR_COUNT.finditer(line):
            actual = {len(read_file(p)) for p in paths}
            if paths and int(m.group(1)) not in actual:
                out.append(f"本文の「{m.group(0)}」が実測（{', '.join(f'{p} は {len(read_file(p))} 文字' for p in paths)}）と違う")
        for m in ADDED_TESTS.finditer(line):
            if "追加" in line and int(m.group(1) or m.group(2)) != added_tests:
                out.append(f"本文の「{m.group(0)}」が実測（足したテスト {added_tests} 件）と違う")
    return out


def check(body: str, diff: str, read_file: ReadFile) -> list[str]:
    return missing_identifiers(body, diff) + numeric_mismatches(body, diff, read_file)


def _git_diff(base: str) -> str:
    root = os.environ.get("SESSION_CLOSEOUT_REPO_ROOT")
    cmd = ["git", *(["-C", root] if root else []), "diff", "--no-color", "--no-ext-diff", "--no-renames", f"{base}...HEAD"]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        raise ValueError(f"git diff {base}...HEAD が失敗: {result.stderr.strip()}")
    return result.stdout


def _head_file(path: str) -> str:
    root = os.environ.get("SESSION_CLOSEOUT_REPO_ROOT")
    result = subprocess.run(["git", *(["-C", root] if root else []), "show", f"HEAD:{path}"], capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        raise ValueError(f"HEAD の {path} を読めない: {result.stderr.strip()}")
    return result.stdout


def run(argv: list[str], make_fetch: Callable[[str], FetchBody]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh body-check", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pr", type=int, required=True, help="PR 番号")
    ap.add_argument("--base", default="origin/main", help="差分の基準（既定 origin/main）。`<base>...HEAD` を取る")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    args = ap.parse_args(argv)
    try:
        from .environment import default_repo

        body = make_fetch(args.repo or default_repo())(args.pr)
        warnings = check(body, _git_diff(args.base), _head_file)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    for line in warnings:
        print(line)
    return 1 if warnings else 0
