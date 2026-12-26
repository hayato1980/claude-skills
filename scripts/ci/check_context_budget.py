#!/usr/bin/env python3
"""文脈に載る文の合計サイズを、ベースブランチの予算と比べる（判断 0024）。

予算ファイル `.github/context-budget.json`（`{"budget": <バイト>, "tolerance": <バイト>}`）は --base の版を読む。
合計が `budget + tolerance` を超えたら落とす。PR が予算ファイルを変えても、比べる値は変わらない。
ベースに予算ファイルが無いとき（導入する PR）は、作業ツリーの予算ファイルで比べる。

予算を上げる（`check`）: 次の全部を満たすラベル `budget-raise` だけが有効。ほかは付いていないものとして扱う。
  - PR に付いていて、最後に付けた者（PR のイベント）がリポのオーナー。
  - PR 本文に `budget-raise: +<バイト>` の行がちょうど 1 本ある。
  - その量が、ラベルを付けた時点の控えと同じ。控えは `github-actions[bot]` のコメントで、付与の時点の PR の `updated_at` を持つ。
    最後の付与の控え（コメントの投稿が付与以降で、持つ時刻が付与の STAMP_SLACK より前でないもの）のうち最初の 1 件を読み、編集されていれば無効。
有効なら `budget + 量` を予算とみなし、PR の予算ファイルもその値（tolerance はベースのまま）であることを求める。
無効なら、合計が予算内でも予算ファイルの変更を落とす。

控えを残す（`record`）: `pull_request_target` の `labeled` で呼び、イベント（GITHUB_EVENT_PATH）の PR 本文の量と `updated_at` をコメントにする。

GitHub の読み書きには GH_TOKEN（または GITHUB_TOKEN）を使う。リポは GITHUB_REPOSITORY、無ければ origin から取る。

数え方:
  - 対象は判断 0021 の「対象」（instruction_scope.py）。
  - 手順書は全バイト。
  - スクリプトは、コメントと docstring を除いた行のうち非 ASCII を含むものの、行頭の空白を除いたバイト（差し込み文の近似）。
    文字列とシェルのヒアドキュメントの中は出力する文なので、そこの `#` はコメントにしない。

終了コード: 0 = 予算内（`record` は投稿した） / 1 = 超過、または予算ファイルが認められる値でない / 3 = 入力が読めない・壊れている・GitHub に届かない。
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from instruction_scope import scope_of

# 向き先の制限（token を送る先）と origin の読み方は、プラグインのものを使う。
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))
from session_closeout.bundles import repo_from_remote_url
from session_closeout.github import RestGitHub, from_env

BUDGET_FILE = ".github/context-budget.json"
LABEL = "budget-raise"
AMOUNT_LINE = re.compile(r"budget-raise:[ \t]*\+([0-9]+)[ \t]*")
AMOUNT_FORM = f"{LABEL}: +<バイト>"
RECORD_MARK = re.compile(r"<!-- context-budget-record: (\{.*?\}) -->")
RECORD_AUTHOR = "github-actions[bot]"
# 付与のイベントの時刻と、その時点の PR の `updated_at` は秒単位でずれる。付け直しはこれより間が空く。
STAMP_SLACK = timedelta(seconds=10)
HEREDOC = re.compile(r"(?<!<)<<(-?)(?!<)\s*\\?([\"']?)([A-Za-z_]\w*)\2")


class InputError(Exception):
    """比べるのに要る入力が読めない。"""


@dataclass(frozen=True)
class Budget:
    budget: int
    tolerance: int


# --- 数える ---


def _docstring_lines(text: str) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node) is not None:
            first = node.body[0]
            lines.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return lines


def _shell_lines(text: str) -> Iterator[str]:
    """各行のコメントを落とした列。引用符とヒアドキュメントの中の `#` は残す。"""
    nest: list[str] = []  # 閉じていない `'`・`$'`・`"`・`(`（`$(` を含む）。行をまたぐ
    pending: list[tuple[str, bool]] = []  # 閉じていないヒアドキュメントの (区切りの語, `<<-` か)
    for line in text.split("\n"):
        if pending:
            word, strips_tabs = pending[0]
            if (line.lstrip("\t") if strips_tabs else line) == word:
                pending.pop(0)
            else:
                yield line
            continue
        end, i = len(line), 0
        while i < len(line):
            char, top = line[i], nest[-1] if nest else ""
            if top == "'":
                if char == "'":
                    nest.pop()
            elif char == "\\":
                i += 1
            elif top == "$'":
                if char == "'":
                    nest.pop()
            elif line.startswith("$(", i):
                nest.append("(")
                i += 1
            elif top == '"':
                if char == '"':
                    nest.pop()
            elif char == "#" and (i == 0 or line[i - 1] in " \t;&|()"):
                end = i
                break
            elif line.startswith("$'", i):
                nest.append("$'")
                i += 1
            elif char in ("'", '"', "("):
                nest.append(char)
            elif char == ")" and top == "(":
                nest.pop()
            elif heredoc := HEREDOC.match(line, i):
                pending.append((heredoc.group(3), heredoc.group(1) == "-"))
                i = heredoc.end() - 1
            i += 1
        yield line[:end]


def _python_lines(text: str) -> Iterator[str]:
    """コメントと docstring を落とした行の列。文字列の中の `#` は残す。"""
    skipped = _docstring_lines(text)  # 構文が壊れていれば、ここで SyntaxError
    lines = text.split("\n")
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            row, column = token.start
            lines[row - 1] = lines[row - 1][:column]
    return (line for number, line in enumerate(lines, 1) if number not in skipped)


def size_of(rel: str, data: bytes) -> int:
    """対象ファイル 1 つが予算に数えるバイト数。対象外は 0。"""
    scope = scope_of(rel)
    if scope is None:
        return 0
    if not scope.is_script:
        return len(data)
    text = data.decode("utf-8")
    lines = _python_lines(text) if rel.endswith(".py") else _shell_lines(text)
    return sum(len(code.encode()) for line in lines if not (code := line.strip()).isascii())


def total_size(root: Path) -> int:
    total = 0
    for path in sorted(root.glob("plugins/**/*")):
        rel = path.relative_to(root).as_posix()
        if scope_of(rel) and path.is_file():
            try:
                total += size_of(rel, path.read_bytes())
            except (OSError, UnicodeDecodeError, SyntaxError) as e:
                raise InputError(f"{rel}: {e}") from e
    return total


# --- 予算ファイル ---


def parse_budget(text: str, where: str) -> Budget:
    try:
        doc = json.loads(text)
        values = (doc["budget"], doc["tolerance"])
    except (ValueError, KeyError, TypeError) as e:
        raise InputError(f"{where}: {BUDGET_FILE} が読めません（{type(e).__name__}: {e}）") from e
    if not all(type(v) is int and v >= 0 for v in values):
        raise InputError(f"{where}: {BUDGET_FILE} の budget と tolerance は 0 以上の整数です")
    return Budget(*values)


def _git(root: Path, *args: str) -> str:
    """git を走らせて標準出力を返す。失敗は InputError。"""
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=False)
    if result.returncode != 0:
        raise InputError(result.stderr.strip() or f"git {' '.join(args)} が失敗しました")
    return result.stdout.strip()


def file_at(root: Path, ref: str) -> str | None:
    """ref の予算ファイルの中身。無ければ None。"""
    if not _git(root, "ls-tree", "--name-only", ref, "--", BUDGET_FILE):
        return None
    return _git(root, "show", f"{ref}:{BUDGET_FILE}")


def working_file(root: Path) -> str | None:
    try:
        return (root / BUDGET_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"{BUDGET_FILE}: {e}") from e


# --- ラベルと控え ---


class Void(Exception):
    """ラベルが有効でない。引数は理由。"""


@dataclass(frozen=True)
class Record:
    """ラベルを付けた時点の控え。amount は本文に量の行が無ければ None。"""

    at: datetime
    amount: int | None


def amount_in(body: str | None) -> int | None:
    """PR 本文の `budget-raise: +<バイト>` の量。その形の行がちょうど 1 本でなければ None。"""
    found = [m.group(1) for line in (body or "").splitlines() if (m := AMOUNT_LINE.fullmatch(line))]
    return int(found[0]) if len(found) == 1 else None


def _shown(amount: int | None) -> str:
    return f"+{amount}" if amount is not None else "無し"


def record_body(at: str, amount: int | None) -> str:
    note = "" if amount is not None else f"（PR 本文に `{AMOUNT_FORM}` の行がちょうど 1 本ではありません）"
    return f"`{LABEL}` を付けた時点の量: {_shown(amount)}{note}\n\n<!-- context-budget-record: {json.dumps({'at': at, 'raise': amount})} -->"


def read_record(body: str | None) -> Record | None:
    """コメントの本文の控え。控えでなければ None。"""
    mark = RECORD_MARK.search(body or "")
    if not mark:
        return None
    try:
        doc = json.loads(mark.group(1))
        return Record(datetime.fromisoformat(doc["at"]), doc["raise"])
    except (ValueError, KeyError, TypeError):
        return None


def github_for(root: Path) -> tuple[RestGitHub, str]:
    """対象のリポに束縛した GitHub と、そのオーナー。"""
    try:
        repo = os.environ.get("GITHUB_REPOSITORY") or repo_from_remote_url(_git(root, "remote", "get-url", "origin"))
        return from_env(repo), repo.split("/")[0]
    except ValueError as e:
        raise InputError(str(e)) from e


def approved_amount(github: RestGitHub, owner: str, number: int) -> int:
    """有効なラベルが承認した量。有効でなければ Void。"""
    pull = github.pull(number)
    if LABEL not in pull.labels:
        raise Void(f"PR にラベル `{LABEL}` がありません")
    events = [e for e in github.issue_events(number) if e["event"] in ("labeled", "unlabeled") and e["label"]["name"] == LABEL]
    if not events or events[-1]["event"] != "labeled":
        raise Void(f"ラベル `{LABEL}` を付けたイベントがありません")
    actor = (events[-1]["actor"] or {}).get("login", "")
    if actor.lower() != owner.lower():
        raise Void(f"ラベルを付けた {actor} はオーナー（{owner}）ではありません")
    current = amount_in(pull.body)
    if current is None:
        raise Void(f"PR 本文に `{AMOUNT_FORM}` の行がちょうど 1 本ありません")
    recorded = _record_of(github, number, datetime.fromisoformat(events[-1]["created_at"])).amount
    if recorded != current:
        raise Void(f"ラベルを付けた時点の量（{_shown(recorded)}）と今の量（+{current}）が違います。元の量に戻すか、オーナーがラベルを付け直します")
    return current


def _record_of(github: RestGitHub, number: int, labeled_at: datetime) -> Record:
    """labeled_at の付与の控え。読めるものが無ければ Void。"""
    for comment in github.issue_comments(number):
        user = comment["user"] or {}
        if user.get("login") != RECORD_AUTHOR or user.get("type") != "Bot" or datetime.fromisoformat(comment["created_at"]) < labeled_at:
            continue
        record = read_record(comment["body"])
        if record is None or record.at < labeled_at - STAMP_SLACK:  # 外す前の付与の控えが遅れて届いた
            continue
        if comment["updated_at"] != comment["created_at"]:
            raise Void("ラベルを付けた時点の量の控えが編集されています。オーナーがラベルを付け直します")
        return record
    raise Void("ラベルを付けた時点の量の控えがありません。ワークフロー record-budget-raise の実行を確かめ、無ければオーナーがラベルを付け直します")


def label_raise(root: Path, number: int | None) -> int:
    """この PR のラベルが承認した量。有効でなければ Void。"""
    if number is None:
        raise Void("PR の番号が無いのでラベルを確かめていません。PR があれば CHECK_PR_NUMBER で渡して流し直します")
    github, owner = github_for(root)
    try:
        return approved_amount(github, owner, number)
    except (ValueError, KeyError, TypeError) as e:
        raise InputError(f"GitHub の PR #{number}: {type(e).__name__}: {e}") from e


# --- 判定 ---


def check(root: Path, base: str, pr: int | None) -> int:
    _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    size = total_size(root)
    head_text = working_file(root)
    base_text = file_at(root, base)
    problems: list[str] = []
    if base_text is None:
        if head_text is None:
            raise InputError(f"{BUDGET_FILE} が、{base} にも作業ツリーにもありません")
        limit = parse_budget(head_text, "作業ツリー")
        print(f"{base} に {BUDGET_FILE} が無いので、作業ツリーの予算と比べます")
    else:
        limit = parse_budget(base_text, base)
        changed = _changed(file_at(root, _git(root, "merge-base", base, "HEAD")), head_text)
        if changed or size > limit.budget + limit.tolerance:
            try:
                amount = label_raise(root, pr)
            except Void as e:
                problems.append(f"ラベル `{LABEL}` は無効です: {e}")
                if changed:
                    problems.append(f"{BUDGET_FILE} を変えられるのは、ラベル `{LABEL}` が有効な PR だけです")
            else:
                limit = Budget(limit.budget + amount, limit.tolerance)
                if head_text is None or parse_budget(head_text, "作業ツリー") != limit:
                    problems.append(f"{BUDGET_FILE} を budget {limit.budget}・tolerance {limit.tolerance} にします（ベースの予算 + {amount}）")
    allowed = limit.budget + limit.tolerance
    print(f"合計 {size} バイト / 予算 {limit.budget} + 許容幅 {limit.tolerance} = {allowed}")
    if size > allowed:
        problems.append(f"合計 {size} バイトが上限 {allowed} を {size - allowed} バイト超えています")
        problems.append(
            f"対象の文を減らします。予算を上げるなら PR 本文に `{AMOUNT_FORM}` の行を書き、オーナーにラベル `{LABEL}` を頼みます。"
            "このラベルを付けるのはオーナー本人だけで、セッションは付けません"
        )
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


def _changed(before: str | None, after: str | None) -> bool:
    return (before or "").strip() != (after or "").strip()


def record(root: Path) -> int:
    try:
        pull = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))["pull_request"]
        number, body, at = pull["number"], pull["body"], pull["updated_at"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise InputError(f"GITHUB_EVENT_PATH: {type(e).__name__}: {e}") from e
    github, _ = github_for(root)
    try:
        github.post_comment(number, record_body(at, amount_in(body)))
    except ValueError as e:
        raise InputError(str(e)) from e
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="合計サイズを予算と比べる")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--base", required=True, help="予算ファイルを読むベース（ブランチ・コミット）")
    p.add_argument("--pr", type=int, help="この PR の番号。ラベルを確かめるのに要る")
    r = sub.add_parser("record", help="ラベルを付けた時点の量を PR のコメントに控える")
    r.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            return record(args.root)
        return check(args.root, args.base, args.pr)
    except InputError as e:
        print(f"読めません: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
