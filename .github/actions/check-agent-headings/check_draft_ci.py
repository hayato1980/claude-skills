#!/usr/bin/env python3
"""利用側リポの CI が「draft の PR では回らない」構成になっているかを確かめる。

共有スキル（ready_wait_merge.sh・review-dialogue）は、対象リポの CI が次の形だと前提にしている:

- `pull_request` の `types` に `synchronize` を持たない（push では走らない。draft 中も ready 後も）。
- `ready_for_review` を持つ（draft → ready の遷移で走る。ready_wait_merge.sh はこの run を待つ）。
- `opened` で拾う場合に備え、各ジョブは draft の PR では動かない（ジョブの `if` で draft を除く。
  除いたジョブに `needs` でぶら下がるジョブは、`always()` / `cancelled()` を使わなければ一緒に飛ぶ）。

検査するのは `.github/workflows/*.yml|*.yaml` のうち `pull_request` / `pull_request_target` で起動するものだけ。
意図して draft でも回すワークフローは `--ignore-list` で外す。

終了コード: 0 = 全部守っている / 1 = 守っていないワークフローがある / 3 = ワークフローを読めない（黙って通さない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

PR_EVENTS = ("pull_request", "pull_request_target")
# GitHub が types 省略時に使う既定値。synchronize を含むので、省略は違反になる。
DEFAULT_TYPES = ("opened", "synchronize", "reopened")
# ジョブの if がこのどれかを含めば draft を除いているとみなす（空白は詰めてから照合する）。
DRAFT_GUARDS = (
    "!github.event.pull_request.draft",
    "github.event.pull_request.draft==false",
    "false==github.event.pull_request.draft",
)
# 依存先が skipped でもジョブを走らせてしまう状態関数。
RUNS_AFTER_SKIP = ("always()", "cancelled()")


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


def condition(job: dict[str, Any]) -> str:
    return "".join(str(job.get("if", "")).split())


def has_draft_guard(job: dict[str, Any]) -> bool:
    cond = condition(job)
    return any(guard in cond for guard in DRAFT_GUARDS)


def unguarded_jobs(jobs: dict[str, Any]) -> list[str]:
    guarded: dict[str, bool] = {}

    def is_guarded(name: str, seen: frozenset[str]) -> bool:
        if name in guarded:
            return guarded[name]
        job = jobs.get(name)
        if not isinstance(job, dict) or name in seen:
            return False
        if has_draft_guard(job):
            result = True
        else:
            needs = job.get("needs") or []
            needs = [needs] if isinstance(needs, str) else list(needs)
            cond = condition(job)
            skips_with_needs = not any(fn in cond for fn in RUNS_AFTER_SKIP)
            result = skips_with_needs and any(is_guarded(n, seen | {name}) for n in needs)
        guarded[name] = result
        return result

    return [name for name in jobs if not is_guarded(name, frozenset())]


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
    for name in unguarded_jobs(jobs):
        problems.append(
            f"{rel}: ジョブ `{name}` が draft の PR でも走ります。"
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
