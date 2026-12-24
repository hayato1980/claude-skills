#!/usr/bin/env python3
"""main が進んだとき、オーナーマージ待ちの PR を新しい main と合わせて検査し直す（このリポ自身の CI 用）。

対象は、base が main で、ラベル `needs-owner-merge` が付いた ready の open PR。結果は PR の head の commit status（`recheck-with-main`）に出す。

  list    対象の PR に pending を付け、matrix（`prs=[{"number": 7, "head": "<sha>"}]`）を GITHUB_OUTPUT に出す。
          fork の PR はコードを動かさないので matrix に載せず、status とコメントでそう知らせる。
          1 本への書き込みに失敗しても残りを続け、matrix を出してから終了コード 3 で終わる。
  check   --root の HEAD（新しい main）に PR の head を合わせて `scripts/ci/check_all.sh` を流し、`result=success|failure|conflict` を GITHUB_OUTPUT に出す。
          GitHub の API は呼ばない。合わせられない理由がコンフリクトでなければ、何も出さずに落ちる。
  report  `check` の結果を status に出し、success でなければ PR にコメントする。結果が空なら、検査を完了できなかったとする。

GitHub の読み書きには GH_TOKEN（または GITHUB_TOKEN）を、リポは GITHUB_REPOSITORY を使う。

終了コード: 0 = 済んだ / 3 = 入力が読めない・GitHub に届かない。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

# 向き先の制限（token を送る先）は、プラグインのものを使う。
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))
from session_closeout.github import RestGitHub, from_env

LABEL = "needs-owner-merge"
BASE_BRANCH = "main"
CONTEXT = "recheck-with-main"
CHECKS = "scripts/ci/check_all.sh"
# PR のコードを動かす検査には渡さない。渡すと、検査の側からジョブの結果や後のステップを書き換えられる。
RUNNER_FILES = ("GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STATE")
# 直すのは draft で。ready のまま push した head には、CI も検査し直しも走らず、赤い status も付かない。
FIX = "draft に戻してから main を取り込んで{}し、再度 ready にしてください（ready のまま push しても CI は走りません）。"
# 検査のジョブは落ちた結果でも成功で終わるので「Re-run all jobs」。古い run は、古い main での結果で上書きする。
RERUN = "一時的な失敗なら、`recheck-waiting-prs` の最新の main の run を Re-run all jobs してください。"
# 通らなかった結果ごとの (status の state, status の説明の後半, コメントの 1 文)。
NOT_PASSED = {
    "failure": ("failure", "合わせた検査が落ちた", f"合わせると検査が落ちます。マージしないでください。{FIX.format('修正')}{RERUN}"),
    "conflict": ("failure", "コンフリクトする", f"合わせるとコンフリクトします。{FIX.format('解消')}"),
    "": ("error", "合わせた検査を完了できなかった", f"合わせた検査を完了できなかったので、結果は分かりません。ログを確かめてください。{RERUN}"),
}


def waits_for_the_owner(pull: dict) -> bool:
    return not pull["draft"] and pull["base"]["ref"] == BASE_BRANCH and LABEL in {label["name"] for label in pull["labels"]}


def set_status(github: RestGitHub, head: str, state: str, description: str, run_url: str) -> None:
    github.post_status(head, {"state": state, "context": CONTEXT, "description": description, "target_url": run_url})


def set_output(name: str, value: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write(f"{name}={value}\n")


def comment(github: RestGitHub, number: int, head: str, base_sha: str, what: str, run_url: str) -> None:
    github.post_comment(
        number,
        f"⚠️ main（{base_sha[:7]}）が進みました。{what}\n\n"
        f"この PR の緑の CI は、今の main と合わせた結果ではありません。\n\n"
        f"- head: {head}\n- ログ: {run_url}",
    )


def list_waiting(github: RestGitHub, repo: str, base_sha: str, run_url: str) -> None:
    waiting, failures = [], []
    for pull in github.open_pulls():
        if not waits_for_the_owner(pull):
            continue
        number, head = pull["number"], pull["head"]["sha"]
        # fork のコードは動かさない。main への push で動くジョブは、main の Actions のキャッシュに書けるため。
        fork = (pull["head"]["repo"] or {}).get("full_name") != repo
        if not fork:
            waiting.append({"number": number, "head": head})
        try:
            if fork:
                set_status(github, head, "error", "fork の PR は、main と合わせた検査をしない", run_url)
                comment(github, number, head, base_sha, "fork の PR は合わせた検査をしないので、マージする前に手元で合わせて確かめてください。", run_url)
            else:
                set_status(github, head, "pending", f"main {base_sha[:7]} と合わせて検査中", run_url)
        except ValueError as e:
            failures.append(f"PR #{number}: {e}")
    set_output("prs", json.dumps(waiting))
    if failures:
        raise ValueError(" / ".join(failures))


def report(github: RestGitHub, number: int, head: str, result: str, base_sha: str, run_url: str) -> None:
    if result == "success":
        set_status(github, head, "success", f"main {base_sha[:7]} と合わせた検査が通った", run_url)
        return
    state, description, what = NOT_PASSED.get(result, NOT_PASSED[""])
    set_status(github, head, state, f"main {base_sha[:7]} と{description}", run_url)
    comment(github, number, head, base_sha, what, run_url)


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def must_git(root: Path, *args: str) -> str:
    result = git(root, *args)
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git {' '.join(args)} が失敗しました")
    return result.stdout


def merged_check(root: Path, number: int, head: str) -> str:
    must_git(root, "fetch", "--quiet", "origin", f"refs/pull/{number}/head")
    identity = ("-c", "user.name=recheck", "-c", "user.email=recheck@invalid")
    merge = git(root, *identity, "merge", "--no-ff", "--no-edit", "--quiet", head)
    if merge.returncode != 0:
        if must_git(root, "ls-files", "--unmerged"):
            return "conflict"
        raise OSError(merge.stderr.strip() or f"{head} を合わせられません")
    env = {name: value for name, value in os.environ.items() if name not in RUNNER_FILES}
    return "success" if subprocess.run(["bash", CHECKS], cwd=root, env=env, check=False).returncode == 0 else "failure"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("list", help="対象の PR に pending を付けて、matrix を出す")
    p.add_argument("--base-sha", required=True, help="合わせる main のコミット")
    p.add_argument("--run-url", required=True, help="この run の URL（status の target_url）")
    c = sub.add_parser("check", help="新しい main に PR を合わせて検査する")
    c.add_argument("--root", type=Path, required=True, help="新しい main を checkout した作業ツリー")
    c.add_argument("--pr", type=int, required=True)
    c.add_argument("--head", required=True, help="検査する PR の head のコミット")
    r = sub.add_parser("report", help="検査の結果を status とコメントに出す")
    r.add_argument("--pr", type=int, required=True)
    r.add_argument("--head", required=True, help="検査した PR の head のコミット")
    r.add_argument("--result", required=True, help="check の結果（空は、結果が出なかった）")
    r.add_argument("--base-sha", required=True, help="合わせた main のコミット")
    r.add_argument("--run-url", required=True, help="この run の URL（status の target_url）")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            set_output("result", merged_check(args.root, args.pr, args.head))
            return 0
        repo = os.environ["GITHUB_REPOSITORY"]
        if args.command == "report":
            report(from_env(repo), args.pr, args.head, args.result, args.base_sha, args.run_url)
        else:
            list_waiting(from_env(repo), repo, args.base_sha, args.run_url)
    except (ValueError, KeyError, TypeError, OSError) as e:
        print(f"読めません: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
