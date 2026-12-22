#!/usr/bin/env python3
"""文脈に載る文の合計サイズを、ベースブランチの予算と比べる（判断 0024）。

予算ファイル `.github/context-budget.json`（`{"budget": <バイト>, "tolerance": <バイト>}`）は --base の版を読む。
合計が `budget + tolerance` を超えたら落とす。PR が予算ファイルを変えても、比べる値は変わらない。
ベースに予算ファイルが無いとき（導入する PR）は、作業ツリーの予算ファイルで比べる。

予算を上げる（`check`）: 次の全部を満たすラベル `budget-raise` だけが有効。ほかは付いていないものとして扱う。
  - PR に付いていて、最後に付けた者（PR のイベント）がリポのオーナー。
  - PR 本文に `budget-raise: +<バイト>` の行がちょうど 1 本ある。
  - その量が、ラベルを付けた時点の控えと同じ。控えは、その付与の後に `github-actions[bot]` が最初に投稿し、編集されていないコメント。
有効なら `budget + 量` を予算とみなし、PR の予算ファイルもその値（tolerance はベースのまま）であることを求める。
無効なら、合計が予算内でも予算ファイルの変更を落とす。

控えを残す（`record`）: `pull_request_target` の `labeled` で呼び、イベント（GITHUB_EVENT_PATH）の PR 本文の量をコメントにする。

GitHub の読み書きには GH_TOKEN（または GITHUB_TOKEN）を使う。リポは GITHUB_REPOSITORY、無ければ origin から取る。

数え方:
  - 対象は判断 0021 の「対象」（instruction_scope.py）。
  - 手順書は全バイト。
  - スクリプトは、コメントと docstring を除いた行のうち非 ASCII を含むものの、行頭の空白を除いたバイト（差し込み文の近似）。

終了コード: 0 = 予算内（`record` は投稿した） / 1 = 超過、または予算ファイルが認められる値でない / 3 = 入力が読めない・壊れている・GitHub に届かない。
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from instruction_scope import scope_of

# 向き先の制限（token を送る先）と origin の読み方は、プラグインのものを使う。
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))
from session_closeout.bundles import repo_from_remote_url  # noqa: E402
from session_closeout.github import api_from_env, token_from_env  # noqa: E402

BUDGET_FILE = ".github/context-budget.json"
LABEL = "budget-raise"
INLINE_COMMENT = re.compile(r"\s#")
AMOUNT_LINE = re.compile(r"budget-raise:[ \t]*\+([0-9]+)[ \t]*")
AMOUNT_FORM = f"{LABEL}: +<バイト>"
RECORD_MARK = re.compile(r"<!-- context-budget-record: ([0-9]+|none) -->")
RECORD_AUTHOR = "github-actions[bot]"


class InputError(Exception):
    """比べるのに要る入力が読めない。"""


@dataclass(frozen=True)
class Budget:
    budget: int
    tolerance: int


# --- 数える ---


def _without_comment(line: str) -> str:
    """行のコメントを落とす。`#` の前の引用符が閉じていれば、そこからがコメント。"""
    if line.lstrip().startswith("#"):
        return ""
    for match in INLINE_COMMENT.finditer(line):
        head = line[: match.start()]
        if head.count('"') % 2 == 0 and head.count("'") % 2 == 0:
            return head
    return line


def _docstring_lines(text: str) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node) is not None:
            first = node.body[0]
            lines.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return lines


def size_of(rel: str, data: bytes) -> int:
    """対象ファイル 1 つが予算に数えるバイト数。対象外は 0。"""
    scope = scope_of(rel)
    if scope is None:
        return 0
    if not scope.is_script:
        return len(data)
    text = data.decode("utf-8")
    skipped = _docstring_lines(text) if rel.endswith(".py") else set()
    total = 0
    for number, line in enumerate(text.split("\n"), 1):
        code = _without_comment(line).strip()
        if number not in skipped and not code.isascii():
            total += len(code.encode())
    return total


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


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=False)


def _resolve(root: Path, *args: str) -> str:
    result = _git(root, *args)
    if result.returncode != 0:
        raise InputError(result.stderr.strip() or f"git {' '.join(args)} が失敗しました")
    return result.stdout.strip()


def file_at(root: Path, ref: str) -> str | None:
    """ref の予算ファイルの中身。無ければ None。"""
    if not _resolve(root, "ls-tree", "--name-only", ref, "--", BUDGET_FILE):
        return None
    return _resolve(root, "show", f"{ref}:{BUDGET_FILE}")


def working_file(root: Path) -> str | None:
    try:
        return (root / BUDGET_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"{BUDGET_FILE}: {e}") from e


# --- GitHub ---


class GitHub:
    """この検査が使う REST の読み書き。失敗は InputError。"""

    def __init__(self, root: Path) -> None:
        try:
            self.api, self.token = api_from_env(), token_from_env()
            self.repo = os.environ.get("GITHUB_REPOSITORY") or repo_from_remote_url(_resolve(root, "remote", "get-url", "origin"))
        except ValueError as e:
            raise InputError(str(e)) from e

    def _request(self, path: str, data: dict[str, Any] | None = None) -> Any:
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json", "Content-Type": "application/json"}
        body = None if data is None else json.dumps(data).encode()
        url = f"{self.api}/repos/{self.repo}{path}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=30) as resp:
                return json.load(resp)
        except (OSError, ValueError) as e:
            raise InputError(f"GitHub の {path}: {type(e).__name__}: {e}") from e

    def pull(self, number: int) -> dict[str, Any]:
        return self._request(f"/pulls/{number}")

    def all(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, 100):
            batch = self._request(f"{path}?per_page=100&page={page}")
            items.extend(batch)
            if len(batch) < 100:
                return items
        raise InputError(f"GitHub の {path}: ページが多すぎます")

    def comment(self, number: int, body: str) -> None:
        self._request(f"/issues/{number}/comments", {"body": body})


# --- ラベル ---


@dataclass(frozen=True)
class Raise:
    """予算を上げる量。ラベルが有効でなければ amount は None で、reason に理由。"""

    amount: int | None
    reason: str = ""


def amount_in(body: str | None) -> int | None:
    """PR 本文の `budget-raise: +<バイト>` の量。その形の行がちょうど 1 本でなければ None。"""
    found = [m.group(1) for line in (body or "").splitlines() if (m := AMOUNT_LINE.fullmatch(line))]
    return int(found[0]) if len(found) == 1 else None


def record_body(amount: int | None) -> str:
    shown = f"+{amount}" if amount is not None else f"無し（PR 本文に `{AMOUNT_FORM}` の行がちょうど 1 本ではありません）"
    return f"`{LABEL}` を付けた時点の量: {shown}\n\n<!-- context-budget-record: {amount if amount is not None else 'none'} -->"


def label_raise(github: GitHub, number: int) -> Raise:
    pull = github.pull(number)
    if not any(label["name"] == LABEL for label in pull["labels"]):
        return Raise(None, f"PR にラベル `{LABEL}` がありません")
    events = [
        e for e in github.all(f"/issues/{number}/events") if e["event"] in ("labeled", "unlabeled") and e["label"]["name"] == LABEL
    ]
    if not events or events[-1]["event"] != "labeled":
        return Raise(None, f"ラベル `{LABEL}` を付けたイベントがありません")
    owner = github.repo.split("/")[0]
    actor = (events[-1]["actor"] or {}).get("login", "")
    if actor.lower() != owner.lower():
        return Raise(None, f"ラベルを付けた {actor} はオーナー（{owner}）ではありません")
    current = amount_in(pull["body"])
    if current is None:
        return Raise(None, f"PR 本文に `{AMOUNT_FORM}` の行がちょうど 1 本ありません")
    recorded = _recorded(github, number, events[-1]["created_at"])
    if isinstance(recorded, Raise):
        return recorded
    if recorded != str(current):
        return Raise(None, f"ラベルを付けた時点の量（{'+' + recorded if recorded != 'none' else '無し'}）と今の量（+{current}）が違います。元の量に戻すか、オーナーがラベルを付け直します")
    return Raise(current)


def _recorded(github: GitHub, number: int, labeled_at: str) -> str | Raise:
    """ラベルを付けた時点の控えの量（数字か none）。読めるものが無ければ、その理由。"""
    for comment in github.all(f"/issues/{number}/comments"):
        user = comment["user"] or {}
        mark = RECORD_MARK.search(comment["body"] or "")
        # 日時は同じ形の UTC の文字列なので、文字列の大小で比べられる。
        if mark and user.get("login") == RECORD_AUTHOR and user.get("type") == "Bot" and comment["created_at"] >= labeled_at:
            if comment["updated_at"] != comment["created_at"]:
                return Raise(None, "ラベルを付けた時点の量の控えが編集されています。オーナーがラベルを付け直します")
            return mark.group(1)
    return Raise(None, "ラベルを付けた時点の量の控えがありません。ワークフロー record-budget-raise の実行を確かめ、無ければオーナーがラベルを付け直します")


# --- 判定 ---


def check(root: Path, base: str, pr: int | None) -> int:
    _resolve(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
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
        changed = _changed(file_at(root, _resolve(root, "merge-base", base, "HEAD")), head_text)
        if changed or size > limit.budget + limit.tolerance:
            if pr is None:
                raised = Raise(None, "PR の番号が無いのでラベルを確かめていません。PR があれば CHECK_PR_NUMBER で渡して流し直します")
            else:
                raised = label_raise(GitHub(root), pr)
            if raised.amount is None:
                problems.append(f"ラベル `{LABEL}` は無効です: {raised.reason}")
                if changed:
                    problems.append(f"{BUDGET_FILE} を変えられるのは、ラベル `{LABEL}` が有効な PR だけです")
            else:
                limit = Budget(limit.budget + raised.amount, limit.tolerance)
                if head_text is None or parse_budget(head_text, "作業ツリー") != limit:
                    problems.append(f"{BUDGET_FILE} を budget {limit.budget}・tolerance {limit.tolerance} にします（ベースの予算 + {raised.amount}）")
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
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        number, body = event["pull_request"]["number"], event["pull_request"]["body"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise InputError(f"GITHUB_EVENT_PATH: {type(e).__name__}: {e}") from e
    GitHub(root).comment(number, record_body(amount_in(body)))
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
