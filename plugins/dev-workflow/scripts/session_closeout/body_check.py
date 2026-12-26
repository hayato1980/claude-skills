"""`body-check`: PR 本文の識別子と数値が `git diff <base>...HEAD` と合っているか、head の issue を閉じるキーワードがあるかを確かめる（コードブロックの中は見ない）。

見るもの:
- 識別子: バッククォートで囲んだ語（`count`・`Env.run`・`docs/a.md`・`f()`）が、差分に語として出てくるか。差分に無くても、HEAD のファイル名か中身に在る語は、触っていないものの名指しとみなして警告しない。ただし、この PR のコミットが定義した名前（`def`・`class`・代入など）か触ったファイルで、最終の差分に残っていないものは警告する（改名前の旧名、戻した変更）。`A.b` と `クラス::テスト名` の形は各要素を別々に探す（`class A` と `def b` に分かれる）。`--base` の値そのものは見ない。
- 無変更: 「無変更」を含む行がバッククォートで（パスかベース名で）名指すファイルが、差分に無いか（移動・改名したファイルは、旧パスでも新パスでも名指せる）。
- ファイル数: 「N ファイル」が、変更ファイル数（改名は 1 件）と合うか。
- 文字数: 同じ行の変更ファイル（パスかベース名）の「N 文字」が、HEAD でのそのファイルの文字数と合うか。「N 文字から」の N は変更前の値なので見ない。
- テスト件数: 「テストを N 件追加」「N 件のテストを追加」が、差分で足した `def test_` の数と合うか。
- 閉じるキーワード: PR の head が `claude/issue-<N>` のとき、本文に `Closes #N`（`close`・`fix`・`resolve` とその活用形。大文字小文字は問わない。`owner/repo#N` も可）があるか。コードスパンの中は数えない。
数値は桁区切りのカンマを除いて読む。

警告は 1 行ずつ標準出力に出る。本文が正しくても出ることがある（リポに無い語や略したファイル名を書いた文、一部のファイルを指す「N ファイル」、直したファイルと「無変更」のファイルを同じ行に書いた文など）ので、警告ごとに文の意味を確かめ、食い違いなら本文を直す。閉じるキーワードの警告は、この PR で issue を閉じるなら本文に書き足す。作業が残っていて閉じないなら、その旨と理由が本文にあれば残してよい。
拾えないもの: 文の意味と差分の不一致（HEAD に在る名前を「直した」と書いたが触っていない、を含む）、上の形から外れる数値（「テスト 1000 件通過」「約 190KB」「4 か所」など）。
終了コード: 0 = 警告なし / 1 = 警告あり / 3 = 入力を読めない（差分・本文・ファイルの取得に失敗）。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable

from .bundles import issue_of
from .environment import git_in_repo
from .notes import CLOSING_KEYWORD_MISSING
from .port import GitHub

ReadFile = Callable[[str], str]  # HEAD でのファイルの中身
Has = Callable[[str], bool]  # 語がそこに出てくるか

EXIT_WARNINGS = 1
EXIT_INPUT = 3

CODE_SPAN = re.compile(r"`([^`\n]+)`")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
IDENTIFIER = re.compile(r"[A-Za-z_][\w.\-/]*(?:::[A-Za-z_][\w.\-/]*)*(?:\(\))?")  # `クラス::テスト名` も 1 語
PATH_LIKE = re.compile(r"/|\.(?:py|md|sh|json|ya?ml|toml|txt|words)$")
NUMBER = r"(\d[\d,]*)"
FILE_COUNT = re.compile(NUMBER + r" ファイル")
CHAR_COUNT = re.compile(NUMBER + r" 文字(?!から)")
ADDED_TESTS = re.compile(r"テスト(?:を)? ?" + NUMBER + r" 件(?:を)?追加|" + NUMBER + r" 件の?テスト(?:を)?追加")
CLOSING_KEYWORD = r"(?<![A-Za-z0-9_])(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?):?[ \t]+"  # GitHub が PR のマージで issue を閉じる語
DEFINITION = re.compile(  # 足した行のうち名前を定義する形: 1 = 定義の語に続く名前 / 2 = 代入の左辺とシェルの `名前() {`
    r"^\+[ \t]*(?:(?:(?:export|default|async|pub|local|readonly)[ \t]+)*(?:def|class|function|func|fn|const|let|var)[ \t]+([A-Za-z_][\w\-]*)"
    r"|(?:(?:export|local|readonly)[ \t]+)?([A-Za-z_]\w*)[ \t]*(?:\(\)[ \t]*\{|(?::[^=\n]+)?=(?!=)))",
    re.MULTILINE,
)
ADDED_TEST_DEF = re.compile(r"^\+[ \t]*(?:async )?def test_", re.MULTILINE)


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def _in(text: str, name: str) -> bool:
    """`name` が `text` に語として（前後が英数字・`_` でなく）出てくるか。末尾が `/` の名前は、後ろにファイル名が続いてよい。"""
    after = "" if name.endswith("/") else r"(?!\w)"
    return re.search(rf"(?<!\w){re.escape(name)}{after}", text) is not None


def _words(name: str) -> list[str]:
    """`name` を探すときの単位。`クラス::テスト名` は `::` で分ける。パスでない `Env.run` は、`class Env` と `def run` に分かれて現れるので要素ごと。"""
    elements = name.removesuffix("()").split("::")
    return [word for element in elements for word in ([element] if PATH_LIKE.search(element) else element.split(".")) if word]


def missing_identifiers(body: str, diff: str, base: str, made_on_the_way: str, in_head: Has) -> list[str]:
    """差分に無い名前のうち、PR の途中で作って残っていないものと、HEAD のどこにも無いもの。`made_on_the_way` は PR の各コミットが定義した名前と触ったファイル。"""

    def should_warn(name: str) -> bool:
        words = _words(name)
        missing = [word for word in words if not _in(diff, word)]
        return bool(missing) and (any(_in(made_on_the_way, word) for word in missing) or not all(map(in_head, words)))

    spans = dict.fromkeys(s for s in CODE_SPAN.findall(body) if IDENTIFIER.fullmatch(s) and s != base)
    return [f"本文の `{name}` が差分に無い" for name in spans if should_warn(name)]


def _named_files(line: str, changed: list[str]) -> set[str]:
    """`line` がバッククォートで（パスかベース名で）名指す変更ファイル。"""
    return {p for span in CODE_SPAN.findall(line) for p in changed if p == span or p.rsplit("/", 1)[-1] == span}


def unchanged_claims(body: str, touched: list[str]) -> list[str]:
    """「無変更」と書いた行が名指すファイルのうち、差分にあるもの。`touched` は改名を畳まない一覧（旧パスと新パス）。"""
    paths = dict.fromkeys(p for line in body.splitlines() if "無変更" in line for p in sorted(_named_files(line, touched)))
    return [f"本文の「無変更」の行が名指す `{p}` が差分にある" for p in paths]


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
        named = _named_files(line, changed)
        for m in CHAR_COUNT.finditer(line):
            if named and _number(m.group(1)) not in {length(p) for p in named}:
                actual = ", ".join(f"{p} は {length(p)} 文字" for p in sorted(named))
                out.append(f"本文の「{m.group(0)}」が実測（{actual}）と違う")
        for m in ADDED_TESTS.finditer(line):
            if _number(m.group(1) or m.group(2)) != added_tests:
                out.append(f"本文の「{m.group(0)}」が実測（足したテスト {added_tests} 件）と違う")
    return out


def missing_closing_keyword(body: str, head: str, repo: str) -> list[str]:
    """head が `claude/issue-<N>` なのに、本文に #N を閉じるキーワードが無いか。`body` は生の本文。コードブロックとコードスパンの中の記述では GitHub は閉じないので数えない。"""
    issue = issue_of(head)
    prose = CODE_SPAN.sub("\\0", FENCE.sub("", body))
    if issue is None or re.search(rf"{CLOSING_KEYWORD}(?:{re.escape(repo)})?#{issue}(?!\d)", prose, re.IGNORECASE):
        return []
    return [CLOSING_KEYWORD_MISSING.format(issue=issue, head=head)]


def check(body: str, diff: str, made_on_the_way: str, changed: list[str], touched: list[str], read_file: ReadFile, in_head: Has, base: str, head: str, repo: str) -> list[str]:
    prose = FENCE.sub("", body)
    return (
        missing_identifiers(prose, diff, base, made_on_the_way, in_head)
        + unchanged_claims(prose, touched)
        + numeric_mismatches(prose, diff, changed, read_file)
        + missing_closing_keyword(body, head, repo)  # hook（pr_creation）も同じ関数を呼ぶので、除外は関数の中で行う
    )


def _head_has() -> Has:
    """語が HEAD のファイル名か中身に出てくるか。"""
    paths = git_in_repo("ls-tree", "-r", "--name-only", "--full-tree", "HEAD")

    def has(word: str) -> bool:
        if _in(paths, word):
            return True
        lines = git_in_repo("grep", "-h", "-I", "-F", "-e", word, "HEAD", "--", ":/", ok_codes=(0, 1))  # 1 = 一致なし
        return _in(lines, word)

    return has


def _made_on_the_way(commits: str) -> str:
    """`commits` の各コミットが定義した名前と触ったファイル。説明文やコメントで触れただけの語は、PR が作った名前に数えない。"""

    def log(*args: str) -> str:
        return git_in_repo("log", "--no-merges", "--format=", "--no-color", "--no-ext-diff", "--no-renames", *args, commits)

    defined = (m.group(1) or m.group(2) for m in DEFINITION.finditer(log("-p")))
    return "\n".join([log("--name-only"), *defined])


def run(argv: list[str], make_github: Callable[[str], GitHub]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh body-check", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pr", type=int, required=True, help="PR 番号")
    ap.add_argument("--base", default="origin/main", help="差分の基準（既定 origin/main）。`<base>...HEAD` を取る")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    args = ap.parse_args(argv)
    try:
        from .environment import default_repo

        repo = args.repo or default_repo()
        github = make_github(repo)
        pull = github.pull(args.pr)
        span = f"{args.base}...HEAD"
        diff = git_in_repo("diff", "--no-color", "--no-ext-diff", "--no-renames", span)
        changed = git_in_repo("diff", "--name-only", "--no-ext-diff", span).splitlines()  # 改名は 1 件（GitHub の Files changed と同じ）
        touched = git_in_repo("diff", "--name-only", "--no-ext-diff", "--no-renames", span).splitlines()  # 改名は旧パスと新パスの 2 件
        warnings = check(
            body=pull.body,
            diff=diff,
            made_on_the_way=_made_on_the_way(f"{args.base}..HEAD"),
            changed=changed,
            touched=touched,
            read_file=lambda path: git_in_repo("show", f"HEAD:{path}"),
            in_head=_head_has(),
            base=args.base,
            head=pull.head,
            repo=repo,
        )
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return EXIT_INPUT
    for line in warnings:
        print(line)
    return EXIT_WARNINGS if warnings else 0
