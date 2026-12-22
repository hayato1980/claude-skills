"""CLI: `python3 -m pr_creation hook --plugin-root <根>`（PostToolUse の JSON を標準入力から読み、差し込み文の JSON を標準出力へ）。
`python3 -m pr_creation render --plugin-root <根> --issue <N>` は、PR を作る前（tdd-seam-policy が呼ぶ）の差し込み文を標準出力へ（`hook` と同じ `render()` と節を通す）。

終了コード: 0 = 判定した（出力なしも含む。入力が読めない・作成でない・head が claude/issue-<N> でない）/ 1 = 例外（stderr に出す。黙って成功にしない）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from runbook_section import read_section
from session_closeout.bundles import issue_of

from .detect import detect
from .render import render

RULES_RUNBOOK = Path("skills", "review-dialogue", "runbook.md")  # プラグインの根からの相対
RULES_HEADING = "hook が差し込む最低限"
PROG = {"hook": "pr-review-dispatch", "render": "tdd-seam-policy"}  # stderr の接頭辞は呼び出し側の hook 名に合わせる
MANUAL = "dev-workflow の skills/review-dialogue/child-review-dispatch.md「PR 作成後の自動レビュー dispatch」を手で実行してください。"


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


def hook(plugin_root: Path) -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    if not isinstance(event, dict):
        return 0
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else os.getcwd()
    creation = detect(str(event.get("tool_name") or ""), event.get("tool_input"), event.get("tool_response"),
                      cwd=cwd, read_file=_read_file)
    if creation is None:
        return 0
    if creation.head is None:
        print(f"pr-review-dispatch: PostToolUse の入力から head ブランチを読めませんでした。claude/issue-<N> の PR を作ったなら、{MANUAL}", file=sys.stderr)
        return 0
    issue = issue_of(creation.head)
    if issue is None:
        return 0
    context = render(issue, str(plugin_root), _rules(plugin_root), wip=creation.wip)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}, ensure_ascii=False))
    return 0


def render_before_pr(plugin_root: Path, issue: int) -> int:
    """PR を作る前（tdd など）の差し込み文。`hook` と同じ `render()` と節を通す。"""
    print(render(issue, str(plugin_root), _rules(plugin_root, PROG["render"]), pr_created=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pr_creation", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("hook", help="PostToolUse の JSON を読んで差し込み文を出す")
    p.add_argument("--plugin-root", required=True, type=Path)
    r = sub.add_parser("render", help="PR 作成前に差し込む dispatch の文を出す")
    r.add_argument("--plugin-root", required=True, type=Path)
    r.add_argument("--issue", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        if args.command == "render":
            return render_before_pr(args.plugin_root, args.issue)
        return hook(args.plugin_root)
    except Exception as e:
        if args.command == "render":
            print(f"{PROG['render']}: dispatch の文面を作れませんでした ({type(e).__name__}: {e})。{MANUAL}", file=sys.stderr)
        else:
            print(f"{PROG['hook']}: 判定に失敗しました ({type(e).__name__}: {e})。claude/issue-<N> の PR を作ったなら、{MANUAL}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
