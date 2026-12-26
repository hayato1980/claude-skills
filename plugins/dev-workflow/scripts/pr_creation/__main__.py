"""CLI: `python3 -m pr_creation hook --plugin-root <根>`（PostToolUse の JSON を標準入力から読み、差し込み文の JSON を標準出力へ）。
`python3 -m pr_creation skill --plugin-root <根> --fallback-cwd <dir>` は、Skill の PostToolUse の JSON を読み、PR を作る前の差し込み文の JSON を出す（判定は `skill` モジュール。`--fallback-cwd` は入力に cwd が無いときの作業ディレクトリ）。

終了コード: 0 = 判定した（出力なしも含む。入力が読めない・対象外）/ 1 = 例外（stderr に出す。黙って成功にしない）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from runbook_section import read_section
from session_closeout.body_check import missing_closing_keyword
from session_closeout.bundles import issue_of
from session_closeout.github import from_env
from session_closeout.port import GitHub

from . import skill as skill_flow

from .detect import PrCreation, detect
from .render import render

RULES_RUNBOOK = Path("skills", "review-dialogue", "runbook.md")  # プラグインの根からの相対
RULES_HEADING = "hook が差し込む最低限"
PROG = {"hook": "pr-review-dispatch", "skill": "tdd-seam-policy"}  # stderr の接頭辞は呼び出し側の hook 名に合わせる
# 判定できないときに手で読む先の案内。python3 が無いときに bash の hook も同じファイルを読む。
MANUAL = (Path(__file__).parent / "manual.md").read_text(encoding="utf-8").strip()  # レビュー dispatch
TDD_MANUAL = (Path(__file__).parent / "manual_tdd.md").read_text(encoding="utf-8").strip()  # tdd のシーム


def _read_file(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def _rules(plugin_root: Path, prog: str = PROG["hook"]) -> str | None:
    runbook = plugin_root / RULES_RUNBOOK
    try:
        section = read_section(runbook, RULES_HEADING).strip()
    except OSError:
        section = ""
    if not section:
        print(f"{prog}: runbook に「{RULES_HEADING}」の節が読めませんでした（{runbook}）。最低限の規則の代わりに、runbook を読む案内を差し込みます。", file=sys.stderr)
        return None
    return section


def _read_event() -> dict | None:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def _emit(context: str) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}, ensure_ascii=False))


def _closing_keyword_note(creation: PrCreation, issue: int, github: GitHub | None) -> str:
    """作った PR の本文に閉じるキーワードが無ければ知らせる文。あれば空。規則は `body-check` のもの。
    番号が読めないときは、`issue` の open の PR のうち番号が最大のものを読む。"""
    try:
        if not (creation.repo or creation.directory):
            raise ValueError("作った先のリポを読めない")
        repo = creation.repo or skill_flow.origin_repo(creation.directory)
        port = github or from_env(repo)
        number = creation.number or max(p.number for p in port.issue(issue).prs if p.state == "open")
        warnings = missing_closing_keyword(port.pull(number).body, creation.head, repo)
    except Exception as e:  # どの失敗でもレビュー dispatch の差し込みは止めない
        print(f"{PROG['hook']}: PR の本文を確かめられませんでした ({type(e).__name__}: {e})。", file=sys.stderr)
        return ""
    return "".join(f"PR #{number} の{warning}。" for warning in warnings)


def hook(plugin_root: Path, github: GitHub | None = None) -> int:
    event = _read_event()
    if event is None:
        return 0
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else os.getcwd()
    creation = detect(str(event.get("tool_name") or ""), event.get("tool_input"), event.get("tool_response"),
                      cwd=cwd, read_file=_read_file)
    if creation is None:
        return 0
    if creation.head is None:
        print(f"pr-review-dispatch: PostToolUse の入力から head ブランチを読めませんでした。{MANUAL}", file=sys.stderr)
        return 0
    issue = issue_of(creation.head)
    if issue is None:
        return 0
    note = _closing_keyword_note(creation, issue, github)
    _emit(note + render(issue, str(plugin_root), _rules(plugin_root), wip=creation.wip))
    return 0


def skill(plugin_root: Path, fallback_cwd: str, github: GitHub | None) -> int:
    event = _read_event()
    if event is None:
        return 0
    tool_input = event.get("tool_input")
    name = tool_input.get("skill") if isinstance(tool_input, dict) else None
    if not isinstance(name, str) or not name:
        return 0
    name = name.removeprefix("/")
    cwd = event.get("cwd")
    cwd = cwd if isinstance(cwd, str) and cwd else fallback_cwd
    issue = skill_flow.issue_on_branch(cwd)
    if issue is None or not skill_flow.opens_a_pr(name, cwd) or skill_flow.already_merged(issue, cwd, github, PROG["skill"]):
        return 0
    _emit(skill_flow.context(name, issue, str(plugin_root), _rules(plugin_root, PROG["skill"])))
    return 0


def main(argv: list[str] | None = None, github: GitHub | None = None) -> int:
    """`github` はテストの差し替えの口（PR の状態と本文を読む port）。本番は渡さず、対象のリポと環境の token から作る。"""
    parser = argparse.ArgumentParser(prog="pr_creation", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("hook", help="PostToolUse の JSON を読んで差し込み文を出す")
    p.add_argument("--plugin-root", required=True, type=Path)
    s = sub.add_parser("skill", help="Skill の PostToolUse の JSON を読んで、PR を作る前の差し込み文を出す")
    s.add_argument("--plugin-root", required=True, type=Path)
    s.add_argument("--fallback-cwd", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "skill":
            return skill(args.plugin_root, args.fallback_cwd, github)
        return hook(args.plugin_root, github)
    except Exception as e:
        seam = TDD_MANUAL if args.command == "skill" else ""
        print(f"{PROG[args.command]}: 判定に失敗しました ({type(e).__name__}: {e})。{seam}{MANUAL}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
