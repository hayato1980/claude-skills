#!/usr/bin/env python3
"""利用側リポの CI が「draft の PR では回らない」構成になっているかを確かめる。

共有スキル（ready_wait_merge.sh・review-dialogue）は、対象リポの CI が次の形だと前提にしている:

- `pull_request` の `types` に `synchronize` を持たない（push では走らない。draft 中も ready 後も）。
- `ready_for_review` を持つ（draft → ready の遷移で走る。ready_wait_merge.sh はこの run を待つ）。
- `opened` で拾う場合に備え、各ジョブは draft の PR では動かない（ジョブの `if` で draft を除く。
  除いたジョブに `needs` でぶら下がるジョブは、依存先が skipped のときに偽になる式なら一緒に飛ぶ）。

ジョブの `if` は文字列として照合せず、GitHub の式の小さな評価器で「draft の PR のとき」の値を出して判定する
（`github.event_name` = そのイベント、`github.event.pull_request.draft` = true、それ以外の文脈は不明）。
偽と決まったときだけ draft を除いているとみなし、真または不明なら落とす（不明を通すと黙って draft で走る）。
依存先が draft で飛ぶときの状態関数は、success() = 偽、failure() = 偽、cancelled() = 偽、always() = 真
（依存先が skipped なら failure() のジョブも skipped になることは実走で確かめてある）。依存先が走るときは
success() / failure() は不明（依存先が落ちれば failure() のジョブも draft で走る）。状態関数を含まない式には
GitHub と同じく success() && を前に足して評価する。

検査するのは `.github/workflows/*.yml|*.yaml` のうち `pull_request` / `pull_request_target` で起動するものだけ。
意図して draft でも回すワークフローは `--ignore-list` で外す。

終了コード: 0 = 全部守っている / 1 = 守っていないワークフローがある / 3 = ワークフローを読めない（黙って通さない）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

import yaml

PR_EVENTS = ("pull_request", "pull_request_target")
# GitHub が types 省略時に使う既定値。synchronize を含むので、省略は違反になる。
DEFAULT_TYPES = ("opened", "synchronize", "reopened")
class WorkflowError(Exception):
    """ワークフローが読めない、または形が壊れている。"""


def load(path: Path) -> dict[Any, Any]:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise WorkflowError(f"{path}: 読めません ({exc!r})") from exc
    if not isinstance(doc, dict):
        raise WorkflowError(f"{path}: ワークフローの形ではありません")
    return doc


def pr_triggers(doc: dict[Any, Any]) -> dict[str, list[str]]:
    """PR 系イベントごとの types。PR 系で起動しないワークフローなら空。"""
    on = doc.get("on", doc.get(True))  # PyYAML は `on` を True に読む
    if isinstance(on, str):
        on = [on]
    if isinstance(on, list):
        return {event: list(DEFAULT_TYPES) for event in on if event in PR_EVENTS}
    if not isinstance(on, dict):
        return {}
    found: dict[str, list[str]] = {}
    for event in PR_EVENTS:
        if event not in on:
            continue
        config = on[event] or {}
        types = config.get("types") if isinstance(config, dict) else None
        if types is None:
            found[event] = list(DEFAULT_TYPES)
        else:
            found[event] = [types] if isinstance(types, str) else [str(t) for t in types]
    return found


class ExprError(Exception):
    """ジョブの `if` を式として読めない。"""


class _Unknown:
    def __repr__(self) -> str:
        return "UNKNOWN"


UNKNOWN: Any = _Unknown()
STATUS_FUNCTIONS = ("success", "failure", "cancelled", "always")
_TOKEN = re.compile(
    r"\s*(?:(?P<num>-?\d+(?:\.\d+)?)|(?P<str>'(?:[^']|'')*')|(?P<ident>[A-Za-z_][A-Za-z0-9_\-]*)"
    r"|(?P<op>==|!=|<=|>=|&&|\|\||[!<>()\[\].,*]))"
)


def _tokens(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match or match.end() == pos:
            raise ExprError(f"読めない文字: {text[pos:]!r}")
        kind = match.lastgroup or ""
        out.append((kind, match.group(kind)))
        pos = match.end()
    return out


def _truthy(value: Any) -> Any:
    if value is UNKNOWN:
        return UNKNOWN
    return value not in (False, None, 0, "") and value == value  # NaN は偽


def _number(value: Any) -> float:
    if value is None or value is False:
        return 0.0
    if value is True:
        return 1.0
    if isinstance(value, str):
        try:
            return float(value) if value.strip() else 0.0
        except ValueError:
            return float("nan")
    return float(value)


def _equal(left: Any, right: Any) -> Any:
    if left is UNKNOWN or right is UNKNOWN:
        return UNKNOWN
    if isinstance(left, str) and isinstance(right, str):
        return left.lower() == right.lower()
    if type(left) is type(right):
        return left == right
    return _number(left) == _number(right)


class _Evaluator:
    """GitHub Actions の式の、draft 判定に要る部分だけを評価する（不明な値は UNKNOWN のまま伝える）。"""

    def __init__(self, text: str, known: dict[str, Any], deps: str) -> None:
        self.tokens = _tokens(text)
        self.pos = 0
        self.known = known
        self.deps = deps  # "none"（needs 無し）/ "skipped"（依存先が draft で飛ぶ）/ "ran"（依存先が走る。結果は不明）

    def run(self) -> Any:
        value = self._or()
        if self.pos != len(self.tokens):
            raise ExprError(f"余分な字句: {self.tokens[self.pos][1]!r}")
        return value

    def _peek(self) -> str | None:
        return self.tokens[self.pos][1] if self.pos < len(self.tokens) else None

    def _take(self, expected: str | None = None) -> tuple[str, str]:
        if self.pos >= len(self.tokens):
            raise ExprError("式が途中で終わっています")
        token = self.tokens[self.pos]
        if expected is not None and token[1] != expected:
            raise ExprError(f"{expected!r} が要るところに {token[1]!r}")
        self.pos += 1
        return token

    def _or(self) -> Any:
        left = self._and()
        while self._peek() == "||":
            self._take()
            right = _truthy(self._and())
            left = _truthy(left)
            left = True if True in (left, right) else (UNKNOWN if UNKNOWN in (left, right) else False)
        return left

    def _and(self) -> Any:
        left = self._equality()
        while self._peek() == "&&":
            self._take()
            right = _truthy(self._equality())
            left = _truthy(left)
            left = False if False in (left, right) else (UNKNOWN if UNKNOWN in (left, right) else True)
        return left

    def _equality(self) -> Any:
        left = self._comparison()
        while self._peek() in ("==", "!="):
            op = self._take()[1]
            same = _equal(left, self._comparison())
            left = same if op == "==" or same is UNKNOWN else not same
        return left

    def _comparison(self) -> Any:
        left = self._unary()
        while self._peek() in ("<", ">", "<=", ">="):
            self._take()
            self._unary()
            left = UNKNOWN
        return left

    def _unary(self) -> Any:
        if self._peek() == "!":
            self._take()
            value = _truthy(self._unary())
            return UNKNOWN if value is UNKNOWN else not value
        return self._postfix()

    def _postfix(self) -> Any:
        kind, text = self._take()
        if text == "(":
            value = self._or()
            self._take(")")
            return value
        if kind == "num":
            return float(text)
        if kind == "str":
            return text[1:-1].replace("''", "'")
        if kind != "ident":
            raise ExprError(f"値が要るところに {text!r}")
        lowered = text.lower()
        if self._peek() == "(":
            self._take()
            while self._peek() != ")":
                self._or()
                if self._peek() == ",":
                    self._take()
            self._take(")")
            return self._call(lowered)
        if lowered in ("true", "false"):
            return lowered == "true"
        if lowered == "null":
            return None
        path: str | None = lowered
        while self._peek() in (".", "["):
            if self._take()[1] == ".":
                part = self._take()[1]
                path = f"{path}.{part.lower()}" if path is not None and part != "*" else None
            else:
                key = self._or()
                self._take("]")
                path = f"{path}.{key.lower()}" if path is not None and isinstance(key, str) else None
        return self.known.get(path, UNKNOWN) if path is not None else UNKNOWN

    def _call(self, name: str) -> Any:
        if name == "always":
            return True
        if name == "cancelled":
            return False  # 手で止めた run は対象外
        if name in ("success", "failure"):
            if self.deps == "skipped":
                return False
            if self.deps == "none":
                return name == "success"
        return UNKNOWN


def runs_on_draft(job: dict[str, Any], event: str, deps: str) -> Any:
    """draft の PR（イベント `event`）でこのジョブが走るか。True / False / UNKNOWN。"""
    raw = job.get("if")
    if isinstance(raw, bool):
        text = "true" if raw else "false"
    elif raw is None or str(raw).strip() == "":
        text = "true"
    else:
        text = str(raw).strip()
        if text.startswith("${{") and text.endswith("}}"):
            text = text[3:-2]
    evaluator = _Evaluator(text, {"github.event_name": event, "github.event.pull_request.draft": True}, deps)
    uses_status = any(kind == "ident" and value.lower() in STATUS_FUNCTIONS for kind, value in evaluator.tokens)
    value = _truthy(evaluator.run())
    if uses_status:
        return value
    # 状態関数が無ければ success() && が前に付く
    implicit = evaluator._call("success")
    return False if False in (implicit, value) else (UNKNOWN if UNKNOWN in (implicit, value) else True)


def unguarded_jobs(jobs: dict[str, Any], event: str) -> dict[str, str]:
    """draft の PR で走る（走りうる）ジョブと、その理由。"""
    skipped: dict[str, bool] = {}
    reasons: dict[str, str] = {}

    def is_skipped(name: str, seen: frozenset[str]) -> bool:
        if name in skipped:
            return skipped[name]
        job = jobs.get(name)
        if not isinstance(job, dict) or name in seen:
            return False
        needs = job.get("needs") or []
        needs = [needs] if isinstance(needs, str) else list(needs)
        deps = "none" if not needs else ("skipped" if any([is_skipped(n, seen | {name}) for n in needs]) else "ran")
        try:
            runs = runs_on_draft(job, event, deps)
        except ExprError as exc:
            runs = UNKNOWN
            reasons[name] = f"`if` を式として読めません（{exc}）"
        skipped[name] = runs is False
        if runs is UNKNOWN:
            reasons.setdefault(name, "`if` が draft の PR で偽になると決まりません")
        elif runs:
            reasons[name] = "draft の PR でも走ります"
        return skipped[name]

    for name in jobs:
        is_skipped(name, frozenset())
    return {name: reasons[name] for name in jobs if not skipped.get(name) and name in reasons}


def check_workflow(rel: str, doc: dict[Any, Any]) -> list[str]:
    triggers = pr_triggers(doc)
    if not triggers:
        return []
    problems: list[str] = []
    for event, types in triggers.items():
        if "synchronize" in types:
            problems.append(
                f"{rel}: `{event}` が push（synchronize）で走ります。`types` を明示し、synchronize を外してください"
                "（types を省略すると既定で synchronize が入ります）"
            )
        if "ready_for_review" not in types:
            problems.append(f"{rel}: `{event}` の `types` に ready_for_review がありません（draft → ready で CI が走りません）")
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict):
        return [*problems, f"{rel}: jobs がありません"]
    found: dict[str, str] = {}
    for event in triggers:
        for name, reason in unguarded_jobs(jobs, event).items():
            found.setdefault(name, f"{reason}（`{event}`）")
    for name, reason in found.items():
        problems.append(
            f"{rel}: ジョブ `{name}`: {reason}。"
            "`if: ${{ github.event_name != 'pull_request' || !github.event.pull_request.draft }}` のように draft を除いてください"
        )
    return problems


def workflow_files(root: Path) -> list[Path]:
    directory = root / ".github" / "workflows"
    return sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])


def check(root: Path, ignore: set[str]) -> list[str]:
    problems: list[str] = []
    for path in workflow_files(root):
        rel = path.relative_to(root).as_posix()
        if rel in ignore:
            continue
        problems.extend(check_workflow(rel, load(path)))
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument(
        "--ignore-list",
        default="",
        help="空白区切りの除外ワークフロー（リポ直下からの相対パス）。glob としては展開しない",
    )
    args = parser.parse_args(argv)
    try:
        problems = check(args.root, set(args.ignore_list.split()))
    except WorkflowError as exc:
        print(exc, file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(
            "共有スキル（ready_wait_merge.sh・review-dialogue）は、draft の PR では CI が回らず、"
            "draft → ready の遷移で走る構成を前提にしています。意図して外すワークフローは "
            "check-agent-headings の `draft-ci-ignore` に書いてください。",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
