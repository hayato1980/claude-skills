"""Skill の発動（PostToolUse）で、`claude/issue-<N>` の子に何を差し込むか。

- 対象は PR を開くフロー（`FLOWS_THAT_OPEN_A_PR` と、対象リポの docs/agents/ccw-dispatch.md「## PR を開くフローに足す行」に
  挙がったスキル。見出しが無い・読めないときは固定の一覧だけ）。
- 現在のブランチが `claude/issue-<N>` のときだけ。prompt では判定しない。
- そのブランチの PR がマージ済み（open の PR が無い）なら差し込まない。確かめられないときは差し込む。
- `tdd` のシームの手順の本文は review-dialogue/child-tdd-seam.md の 1 か所にだけあり、ここには写さない。上流 tdd の本文と
  この差し込みのどちらが先に読まれるかは文書化されていないので、文面はどちらの順でも上流の合意手順を置き換えるように書く。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from agent_doc import ReadError, read_values
from session_closeout.bundles import issue_of, repo_from_remote_url
from session_closeout.github import from_env
from session_closeout.port import GitHub

from .render import render

TDD = "mattpocock-skills:tdd"
# dispatch された子が走らせ、PR を作るフロー。dev-workflow:* の器と code-review は含めない。
FLOWS_THAT_OPEN_A_PR = frozenset({
    TDD,
    "mattpocock-skills:diagnosing-bugs",
    "mattpocock-skills:research",
    "mattpocock-skills:prototype",
    "mattpocock-skills:wizard",
    "mattpocock-skills:domain-modeling",
    "mattpocock-skills:writing-for-agents",
})
EXTRA_FLOWS_DOC = Path("docs", "agents", "ccw-dispatch.md")  # 対象リポの根からの相対
EXTRA_FLOWS_HEADING = "PR を開くフローに足す行"


def _git(cwd: str, *args: str) -> str:
    """`git -C cwd ...` の出力。git が無い・失敗したときは空文字。"""
    try:
        proc = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def origin_repo(cwd: str) -> str:
    """`cwd` の origin の owner/repo。読めなければ `ValueError`。"""
    return repo_from_remote_url(_git(cwd, "remote", "get-url", "origin"))


def issue_on_branch(cwd: str) -> int | None:
    return issue_of(_git(cwd, "symbolic-ref", "--short", "-q", "HEAD"))


def opens_a_pr(skill: str, cwd: str) -> bool:
    if skill in FLOWS_THAT_OPEN_A_PR:
        return True
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return False
    try:
        return skill in read_values(Path(top) / EXTRA_FLOWS_DOC, EXTRA_FLOWS_HEADING)
    except (ReadError, OSError):
        return False


def already_merged(issue: int, cwd: str, github: GitHub | None, prog: str) -> bool:
    """ブランチの PR がマージ済みで、open の PR も無い。確かめられないときは False（stderr に理由を出す）。"""
    try:
        port = github or from_env(origin_repo(cwd))
        prs = port.issue(issue).prs
    except Exception as e:  # どの失敗でも差し込みを止めない
        print(f"{prog}: PR の状態を確かめられませんでした ({type(e).__name__}: {e})。差し込みます。", file=sys.stderr)
        return False
    return any(p.merged for p in prs) and not any(p.state == "open" for p in prs)


def context(skill: str, issue: int, plugin_root: str, rules: str | None) -> str:
    """差し込み文。`rules` は `render` に渡す runbook の節。"""
    parts = []
    if skill == TDD:
        docs = f"{plugin_root}/skills/review-dialogue"
        parts.append(
            f"あなたは claude/issue-{issue} で mattpocock-skills:tdd を実行する、dispatch された修正側である。会話にオーナーはいない。"
            "上流 tdd の「シームを書き出してユーザーと合意する」は、この指示で置き換える（上流の本文がこの後に読まれても同じ）。"
            "AskUserQuestion を出さない。返事を待たない。"
            f"最初のテストを書く前に {docs}/child-tdd-seam.md の「dispatch された tdd のシーム」を読み、その手順に従う。"
            f"Standards の基準文書 standards.md は {docs}/standards.md にある。"
        )
    parts.append("最初の push の前に、対象リポの docs/agents/review-dialogue.md の「## push 前に流すコマンド」を流す。")
    # 保険: PR 作成の hook（pr-review-dispatch）が拾えない・効いていないときのための念押し。重複しても、
    # 相手（レビュー側）の確認（counterpart）があるのでレビュー側は 2 本立たない。
    parts.append(render(issue, plugin_root, rules, pr_created=False))
    return " ".join(parts)
