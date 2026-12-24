"""recheck_waiting_prs.py: main が進んだとき、オーナーマージ待ちの PR を新しい main と合わせて検査し直す（#646）。

テストはスクリプトを実行し、終了コード・出力・偽の GitHub が受けたリクエストだけを見る（判断 0007）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from fake_github import Request, serve_routes
from gitrepo import commit, git, write

SCRIPT = REPO_ROOT / "scripts" / "ci" / "recheck_waiting_prs.py"
REPO = "acme/widgets"
API = f"/repos/{REPO}"
BASE_SHA = "b" * 40
RUN_URL = "https://github.com/acme/widgets/actions/runs/1"
# テストを流している環境（GitHub Actions を含む）の値を、スクリプトに渡さない。
ACTIONS_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_API_URL", "GITHUB_OUTPUT", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_STATE")


def clean_env(**extra: str) -> dict[str, str]:
    return {**{k: v for k, v in os.environ.items() if k not in ACTIONS_ENV}, **extra}


def run(*args: str, env: dict[str, str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False, env=env, cwd=cwd, timeout=60)


def pr(number: int, labels: tuple[str, ...] = ("needs-owner-merge",), draft: bool = False, base: str = "main", repo: str | None = REPO) -> dict[str, object]:
    """GET /pulls の 1 件。`repo` は head のリポ（消された fork は None）。"""
    return {
        "number": number,
        "draft": draft,
        "labels": [{"name": name} for name in labels],
        "base": {"ref": base},
        "head": {"sha": f"sha{number}", "repo": {"full_name": repo} if repo else None},
    }


def posted(seen: list[Request]) -> list[tuple[str, dict[str, str]]]:
    return [(r.path, json.loads(r.body)) for r in seen if r.method == "POST"]


def with_github(routes: dict, *args: str, tmp_path: Path) -> tuple[subprocess.CompletedProcess[str], list[Request], str]:
    """偽の GitHub に向けて流し、(結果, 受けたリクエスト, GITHUB_OUTPUT の中身) を返す。"""
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    with serve_routes(routes) as (url, seen):
        env = clean_env(GITHUB_API_URL=url, GITHUB_TOKEN="t", GITHUB_REPOSITORY=REPO, GITHUB_OUTPUT=str(output))
        proc = run(*args, env=env)
    return proc, seen, output.read_text(encoding="utf-8")


def list_prs(prs: list[dict[str, object]], tmp_path: Path) -> tuple[subprocess.CompletedProcess[str], list[Request], str]:
    routes = {("GET", f"{API}/pulls"): (200, prs)}
    for item in prs:
        routes[("POST", f"{API}/statuses/sha{item['number']}")] = (201, {})
        routes[("POST", f"{API}/issues/{item['number']}/comments")] = (201, {})
    return with_github(routes, "list", "--base-sha", BASE_SHA, "--run-url", RUN_URL, tmp_path=tmp_path)


def matrix(output: str) -> list[dict[str, object]]:
    [line] = output.splitlines()
    name, _, value = line.partition("=")
    assert name == "prs"
    return json.loads(value)


def test_only_ready_prs_to_main_that_wait_for_the_owner_get_a_pending_status(tmp_path: Path) -> None:
    prs = [pr(1), pr(2, draft=True), pr(3, labels=()), pr(4, base="other"), pr(5, labels=("x", "needs-owner-merge"))]
    proc, seen, output = list_prs(prs, tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert matrix(output) == [{"number": 1, "head": "sha1"}, {"number": 5, "head": "sha5"}]
    writes = posted(seen)
    assert [path for path, _ in writes] == [f"{API}/statuses/sha1", f"{API}/statuses/sha5"]
    for _, status in writes:
        assert status["state"] == "pending"
        assert status["context"] == "recheck-with-main"
        assert status["target_url"] == RUN_URL
        assert BASE_SHA[:7] in status["description"]


def test_nothing_waiting_gives_an_empty_matrix(tmp_path: Path) -> None:
    proc, seen, output = list_prs([], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert matrix(output) == []
    assert posted(seen) == []


@pytest.mark.parametrize("head_repo", ["someone/widgets", None])
def test_a_forks_code_is_not_run_and_the_pr_says_so(tmp_path: Path, head_repo: str | None) -> None:
    """main への push で動くジョブで fork のコードを走らせると、main の Actions のキャッシュに書ける。"""
    proc, seen, output = list_prs([pr(1, repo=head_repo)], tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert matrix(output) == []
    (status_path, status), (comment_path, comment) = posted(seen)
    assert status_path == f"{API}/statuses/sha1" and status["state"] == "error"
    assert comment_path == f"{API}/issues/1/comments" and "fork" in comment["body"] and BASE_SHA[:7] in comment["body"]


# 両方のブランチの変更が揃うと落ちる検査（#643 の形: 片方ずつは通り、合わせると落ちる）。
FAILS_ONLY_WHEN_BOTH = "[ ! -f from_main ] || [ ! -f from_pr ]\n"


def make_checkout(tmp_path: Path, check_all: str, main_files: dict[str, str], pr_files: dict[str, str]) -> tuple[Path, str]:
    """PR #7 が分かれた後に main が進んだ origin と、その main を checkout した作業ツリー。(作業ツリー, PR の head) を返す。"""
    origin = tmp_path / "origin"
    git(tmp_path, "init", "-q", "-b", "main", str(origin))
    write(origin, "scripts/ci/check_all.sh", check_all)
    commit(origin, "base")
    git(origin, "checkout", "-q", "-b", "topic")
    for rel, text in pr_files.items():
        write(origin, rel, text)
    commit(origin, "pr")
    head = git(origin, "rev-parse", "HEAD")
    git(origin, "update-ref", "refs/pull/7/head", head)
    git(origin, "checkout", "-q", "main")
    git(origin, "branch", "-q", "-D", "topic")  # PR の head は refs/pull/7/head からしか取れない
    for rel, text in main_files.items():
        write(origin, rel, text)
    commit(origin, "main advances")
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", "--no-local", str(origin), str(work))
    return work, head


def check(tmp_path: Path, work: Path, head: str) -> tuple[subprocess.CompletedProcess[str], str]:
    """(結果, GITHUB_OUTPUT の中身) を返す。git の作者は、CI と同じく設定に無い状態にする。"""
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    env = clean_env(GITHUB_OUTPUT=str(output), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    proc = run("check", "--root", str(work), "--pr", "7", "--head", head, env=env)
    return proc, output.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("main_files", "expected"),
    [({"unrelated": "x"}, "success"), ({"from_main": "x"}, "failure")],
)
def test_the_checks_run_on_the_pr_merged_with_the_new_main(tmp_path: Path, main_files: dict[str, str], expected: str) -> None:
    work, head = make_checkout(tmp_path, FAILS_ONLY_WHEN_BOTH, main_files, {"from_pr": "x"})
    proc, output = check(tmp_path, work, head)
    assert proc.returncode == 0, proc.stderr
    assert output == f"result={expected}\n"


def test_a_conflict_with_the_new_main_is_reported_without_running_the_checks(tmp_path: Path) -> None:
    work, head = make_checkout(tmp_path, "touch ran\n", {"shared": "main\n"}, {"shared": "pr\n"})
    proc, output = check(tmp_path, work, head)
    assert proc.returncode == 0, proc.stderr
    assert output == "result=conflict\n"
    assert not (work / "ran").exists()


def test_a_head_that_cannot_be_merged_for_another_reason_gives_no_result(tmp_path: Path) -> None:
    work, _ = make_checkout(tmp_path, "true\n", {"unrelated": "x"}, {"from_pr": "x"})
    proc, output = check(tmp_path, work, "0" * 40)
    assert proc.returncode != 0
    assert output == ""


def test_the_checks_cannot_write_the_jobs_result(tmp_path: Path) -> None:
    """検査は PR のコードを動かすので、結果を書くファイルを環境変数で渡さない。"""
    work, head = make_checkout(tmp_path, '[ -z "${GITHUB_OUTPUT:-}" ]\n', {"unrelated": "x"}, {"from_pr": "x"})
    proc, output = check(tmp_path, work, head)
    assert output == "result=success\n", proc.stdout + proc.stderr


def report(result: str, tmp_path: Path) -> list[tuple[str, dict[str, str]]]:
    routes = {("POST", f"{API}/statuses/sha7"): (201, {}), ("POST", f"{API}/issues/7/comments"): (201, {})}
    args = ("report", "--pr", "7", "--head", "sha7", "--result", result, "--base-sha", BASE_SHA, "--run-url", RUN_URL)
    proc, seen, _ = with_github(routes, *args, tmp_path=tmp_path)
    assert proc.returncode == 0, proc.stderr
    return posted(seen)


def test_a_pass_is_shown_on_the_status_only(tmp_path: Path) -> None:
    [(path, status)] = report("success", tmp_path)
    assert path == f"{API}/statuses/sha7"
    assert (status["state"], status["context"], status["target_url"]) == ("success", "recheck-with-main", RUN_URL)


# 空は、検査のジョブが結果を出さずに終わったとき。
@pytest.mark.parametrize(("result", "state", "word"), [("failure", "failure", "落ち"), ("conflict", "failure", "コンフリクト"), ("", "error", "完了できなかった")])
def test_anything_but_a_pass_is_shown_on_the_status_and_told_to_the_pr(tmp_path: Path, result: str, state: str, word: str) -> None:
    (_, status), (path, comment) = report(result, tmp_path)
    assert status["state"] == state and word in status["description"]
    assert path == f"{API}/issues/7/comments"
    for part in (word, BASE_SHA[:7], "sha7", RUN_URL):
        assert part in comment["body"]


def test_a_write_github_refuses_fails_the_job(tmp_path: Path) -> None:
    routes = {("POST", f"{API}/statuses/sha7"): (403, {"message": "no"})}
    args = ("report", "--pr", "7", "--head", "sha7", "--result", "success", "--base-sha", BASE_SHA, "--run-url", RUN_URL)
    proc, _, _ = with_github(routes, *args, tmp_path=tmp_path)
    assert proc.returncode == 3 and "status" in proc.stderr


def test_one_pr_github_refuses_does_not_keep_the_others_from_being_rechecked(tmp_path: Path) -> None:
    prs = [pr(1, repo="someone/widgets"), pr(2), pr(3)]
    routes = {
        ("GET", f"{API}/pulls"): (200, prs),
        ("POST", f"{API}/statuses/sha1"): (502, {"message": "boom"}),
        ("POST", f"{API}/statuses/sha2"): (502, {"message": "boom"}),
        ("POST", f"{API}/statuses/sha3"): (201, {}),
    }
    proc, seen, output = with_github(routes, "list", "--base-sha", BASE_SHA, "--run-url", RUN_URL, tmp_path=tmp_path)
    # pending を書けなかった PR も検査する（結果は report が書く）。run は赤で残す。
    assert matrix(output) == [{"number": 2, "head": "sha2"}, {"number": 3, "head": "sha3"}]
    assert f"{API}/statuses/sha3" in [path for path, _ in posted(seen)]
    assert proc.returncode == 3 and "sha1" in proc.stderr and "sha2" in proc.stderr


@pytest.mark.parametrize("result", ["failure", "conflict"])
def test_the_comment_says_to_go_back_to_draft_before_fixing(tmp_path: Path, result: str) -> None:
    """ready のまま push すると CI も検査し直しも走らず、status の無い head がそのままマージできる。"""
    _, (_, comment) = report(result, tmp_path)
    body = comment["body"]
    assert body.index("draft に戻してから") < body.index("main を取り込んで") < body.index("再度 ready")


@pytest.mark.parametrize("result", ["failure", ""])
def test_the_comment_says_how_to_rerun_after_a_passing_fault(tmp_path: Path, result: str) -> None:
    """検査のジョブは落ちた結果でも成功で終わるので、「失敗したジョブだけ」の Re-run では回し直せない。"""
    _, (_, comment) = report(result, tmp_path)
    assert "最新の main の run を Re-run all jobs" in comment["body"]
