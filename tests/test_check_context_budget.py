"""check_context_budget.py: 文脈に載る文の合計サイズを、ベースブランチの予算と比べる（判断 0024）。

テストは一時 git リポに base と変更をコミットしてスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
GitHub は偽の REST（loopback）に差し替える。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import REPO_ROOT
from fake_github import Request, serve_routes
from gitrepo import commit, git, write

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_context_budget.py"
BUDGET_FILE = ".github/context-budget.json"
SKILL = "plugins/p/skills/s/SKILL.md"
HOOK = "plugins/p/hooks/impl/inject.sh"
RENDER = "plugins/p/scripts/pr_creation/render.py"
GITHUB_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_API_URL", "GITHUB_EVENT_PATH")


def budget_text(budget: int, tolerance: int) -> str:
    return json.dumps({"budget": budget, "tolerance": tolerance}) + "\n"


def make_repo(tmp_path: Path, budget: int | None = 100, tolerance: int = 10, skill_bytes: int = 100) -> Path:
    """base ブランチに、skill_bytes バイトの手順書と予算ファイルを持つリポ。budget=None なら予算ファイルを置かない。"""
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    write(path, SKILL, "a" * skill_bytes)
    if budget is not None:
        write(path, BUDGET_FILE, budget_text(budget, tolerance))
    commit(path, "base")
    git(path, "branch", "base")
    return path


def clean_env(**extra: str) -> dict[str, str]:
    return {**{k: v for k, v in os.environ.items() if k not in GITHUB_ENV}, **extra}


def check(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), "check", "--root", str(repo), "--base", "base", *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, env=env or clean_env())


def grow(repo: Path, total: int) -> None:
    write(repo, SKILL, "b" * total)
    commit(repo, "grow")


@pytest.mark.parametrize(("total", "code"), [(90, 0), (100, 0), (110, 0), (111, 1)])
def test_total_may_reach_the_base_budget_plus_the_tolerance(tmp_path: Path, total: int, code: int) -> None:
    repo = make_repo(tmp_path)
    grow(repo, total)
    proc = check(repo)
    assert proc.returncode == code, proc.stdout + proc.stderr
    assert str(total) in proc.stdout + proc.stderr


def test_raising_the_budget_file_in_the_pr_does_not_help(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    write(repo, BUDGET_FILE, budget_text(100000, 10))
    grow(repo, 111)
    proc = check(repo)
    assert proc.returncode == 1, proc.stdout
    assert BUDGET_FILE in proc.stderr


@pytest.mark.parametrize("new_text", [budget_text(101, 10), budget_text(99, 10), budget_text(100, 11), None])
def test_the_budget_file_cannot_be_updated_without_the_label(tmp_path: Path, new_text: str | None) -> None:
    repo = make_repo(tmp_path)
    if new_text is None:
        (repo / BUDGET_FILE).unlink()
    else:
        write(repo, BUDGET_FILE, new_text)
    commit(repo, "budget")
    proc = check(repo)
    assert proc.returncode == 1, proc.stdout
    assert BUDGET_FILE in proc.stderr and "budget-raise" in proc.stderr


def test_a_budget_file_update_that_arrived_on_the_base_is_not_the_prs(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "feature")
    write(repo, "README.md", "x\n")
    commit(repo, "feature")
    git(repo, "checkout", "-q", "base")
    write(repo, BUDGET_FILE, budget_text(500, 10))
    commit(repo, "raised on main")
    git(repo, "checkout", "-q", "feature")
    grow(repo, 400)
    proc = check(repo)
    assert proc.returncode == 0, proc.stderr


# --- 数え方と対象（判断 0021 の「対象」） ---


@pytest.mark.parametrize(
    ("rel", "text", "size"),
    [
        ("plugins/p/skills/s/runbook.md", "あいう\n", 10),
        (HOOK, "#!/bin/bash\n# 説明のコメント\ncd /tmp\n  msg=\"あい\"\n", len('msg="あい"'.encode())),
        (HOOK, "x=1 # 行末のコメント\n", 0),
        (HOOK, "msg=\"対象 #1\"\n", len('msg="対象 #1"'.encode())),
        (RENDER, '"""モジュールの説明。"""\n\n\ndef f():\n    """関数の説明。"""\n    # コメント\n    return "あい"  # 行末のコメント\n', len('return "あい"'.encode())),
        ("plugins/p/hooks/impl/inject.py", '# コメント\nprint("あい")\n', len('print("あい")'.encode())),
        (HOOK, "cat <<'EOF'\n## 手順\nissue #12 の話\nEOF\n", len("## 手順".encode()) + len("issue #12 の話".encode())),
        (HOOK, "cat <<-EOF >&2\n\t# 手順\n\tEOF\n# コメント\n", len("# 手順".encode())),
        (HOOK, "read -r a <<<\"$x\" # 行末のコメント\n# 次の行のコメント\n", 0),
        ("plugins/p/scripts/pr_creation/manual.md", "# 見出し\n", len("# 見出し\n".encode())),
        ("plugins/p/scripts/session_closeout/notes.py", '"""説明。"""\nX = "あい"\n', len('X = "あい"'.encode())),
        # 複数行の文字列の中の `#` は出力される文。文字列の外の `#` はコメント。
        (HOOK, 'msg="前置き\n## 手順\n詳細は #12 を見る\n" # コメント\n# コメント\n', len('msg="前置き## 手順詳細は #12 を見る'.encode())),
        (HOOK, "msg='前置き\n# あいう\n'\n# コメント\n", len("msg='前置き# あいう".encode())),
        (HOOK, "# don't のコメント\n# 次のコメント\n", 0),
        (HOOK, 'x="$(printf \'%s\' "a")" # コメント\nn=${#x} # コメント\n', 0),
        (HOOK, "echo \\\" # コメント\n# コメント\n", 0),
        (RENDER, 'X = """前置き\n## 手順\n詳細は #12 を見る\n"""  # コメント\n', len('X = """前置き## 手順詳細は #12 を見る'.encode())),
        ("README.md", "長い説明\n", 0),
        ("plugins/p/scripts/tool.py", 'x = "あい"\n', 0),
        ("plugins/p/skills/s/data.json", "あい\n", 0),
    ],
)
def test_counts_skill_documents_and_the_injected_text_of_hooks(tmp_path: Path, rel: str, text: str, size: int) -> None:
    repo = make_repo(tmp_path, budget=1000, skill_bytes=100)
    write(repo, rel, text)
    commit(repo, "add")
    proc = check(repo)
    assert proc.returncode == 0, proc.stderr
    assert f"合計 {100 + size} バイト" in proc.stdout


# --- ベースに予算ファイルが無いとき（導入する PR） ---


@pytest.mark.parametrize(("budget", "code"), [(100, 0), (89, 1)])
def test_without_a_base_budget_the_prs_own_file_is_used(tmp_path: Path, budget: int, code: int) -> None:
    repo = make_repo(tmp_path, budget=None)
    write(repo, BUDGET_FILE, budget_text(budget, 10))
    commit(repo, "introduce")
    proc = check(repo)
    assert proc.returncode == code, proc.stdout + proc.stderr


def test_no_budget_file_anywhere_is_an_error(tmp_path: Path) -> None:
    proc = check(make_repo(tmp_path, budget=None))
    assert proc.returncode == 3 and BUDGET_FILE in proc.stderr


@pytest.mark.parametrize("broken", ["{", "[]", '{"budget": "100", "tolerance": 1}', '{"budget": 100}', '{"budget": -1, "tolerance": 1}'])
def test_a_broken_base_budget_is_an_error(tmp_path: Path, broken: str) -> None:
    repo = make_repo(tmp_path, budget=None)
    write(repo, BUDGET_FILE, broken)
    commit(repo, "broken")
    git(repo, "branch", "-f", "base")
    proc = check(repo)
    assert proc.returncode == 3 and BUDGET_FILE in proc.stderr


def test_an_unknown_base_is_an_error(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    cmd = [sys.executable, str(SCRIPT), "check", "--root", str(repo), "--base", "no-such-ref"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, env=clean_env())
    assert proc.returncode == 3 and "no-such-ref" in proc.stderr


# --- ラベル `budget-raise`（偽の GitHub API を loopback で立てる） ---

PR = 7
OWNER = "acme"
API_PREFIX = f"/repos/{OWNER}/widgets"
LABELED_AT = "2026-01-01T00:10:00Z"
RECORDED_AT = "2026-01-01T00:10:20Z"
BOT = {"login": "github-actions[bot]", "type": "Bot"}


def labeled(actor: str = OWNER, event: str = "labeled", at: str = LABELED_AT, name: str = "budget-raise") -> dict[str, object]:
    return {"event": event, "created_at": at, "actor": {"login": actor}, "label": {"name": name}}


def comment(body: str, user: dict[str, str] = BOT, at: str = RECORDED_AT, updated: str | None = None) -> dict[str, object]:
    return {"body": body, "user": user, "created_at": at, "updated_at": updated or at}


def paged(items: list[dict[str, object]]):
    """クエリの page・per_page で切って返す route。"""

    def route(path: str) -> tuple[int, object]:
        query = parse_qs(urlsplit(path).query)
        per_page, page = int(query.get("per_page", ["30"])[0]), int(query.get("page", ["1"])[0])
        return 200, items[(page - 1) * per_page : page * per_page]

    return route


def pull_response(body: str | None, *labels: str) -> dict[str, object]:
    """`GET /pulls/{n}` の応答。"""
    return {"number": PR, "state": "open", "merged_at": None, "draft": True, "head": {"ref": "claude/x"}, "title": "t", "body": body,
            "labels": [{"name": name} for name in labels], "mergeable_state": "draft"}


POSTED = {("POST", f"{API_PREFIX}/issues/{PR}/comments"): (201, {"id": 1})}


def record(
    tmp_path: Path, body: str | None, at: str = LABELED_AT, routes: dict = POSTED
) -> tuple[subprocess.CompletedProcess[str], list[Request]]:
    """`budget-raise` を付けたときのイベントで `record` を走らせる。at はイベントの時点の PR の `updated_at`。"""
    event = tmp_path / "event.json"
    pull = {"number": PR, "body": body, "updated_at": at}
    event.write_text(json.dumps({"label": {"name": "budget-raise"}, "pull_request": pull}), encoding="utf-8")
    with serve_routes(routes) as (url, seen):
        env = clean_env(GITHUB_API_URL=url, GITHUB_TOKEN="t", GITHUB_REPOSITORY=f"{OWNER}/widgets", GITHUB_EVENT_PATH=str(event))
        proc = subprocess.run([sys.executable, str(SCRIPT), "record"], capture_output=True, text=True, check=False, env=env)
    return proc, seen


def record_of(tmp_path: Path, body: str | None, at: str = LABELED_AT) -> str:
    """その本文の PR にラベルを付けたときに投稿される控えのコメントの本文。"""
    proc, seen = record(tmp_path, body, at)
    assert proc.returncode == 0, proc.stderr
    assert len(seen) == 1
    return json.loads(seen[0].body)["body"]


def check_pr(
    repo: Path,
    body: str | None,
    events: list[dict[str, object]],
    comments: list[dict[str, object]],
    *,
    attached: bool = True,
) -> subprocess.CompletedProcess[str]:
    return check_pr_requests(repo, body, events, comments, attached=attached)[0]


def check_pr_requests(
    repo: Path,
    body: str | None,
    events: list[dict[str, object]],
    comments: list[dict[str, object]],
    *,
    attached: bool = True,
) -> tuple[subprocess.CompletedProcess[str], list[Request]]:
    pull = pull_response(body, *(["budget-raise"] if attached else []))
    routes = {
        ("GET", f"{API_PREFIX}/pulls/{PR}"): (200, pull),
        ("GET", f"{API_PREFIX}/issues/{PR}/events"): paged(events),
        ("GET", f"{API_PREFIX}/issues/{PR}/comments"): paged(comments),
    }
    with serve_routes(routes) as (url, seen):
        env = clean_env(GITHUB_API_URL=url, GITHUB_TOKEN="t", GITHUB_REPOSITORY=f"{OWNER}/widgets")
        return check(repo, "--pr", str(PR), env=env), seen


def raised_repo(tmp_path: Path, total: int = 130, budget: int = 120) -> Path:
    """base の予算 100（許容幅 10）から、PR が予算ファイルを budget に上げ、手順書を total バイトにしたリポ。"""
    repo = make_repo(tmp_path)
    write(repo, BUDGET_FILE, budget_text(budget, 10))
    grow(repo, total)
    return repo


RAISE_20 = "## 概要\r\n\r\nbudget-raise: +20\r\n"


@pytest.mark.parametrize(("total", "code"), [(130, 0), (131, 1)])
def test_the_owners_label_raises_the_budget_by_the_amount_in_the_body(tmp_path: Path, total: int, code: int) -> None:
    repo = raised_repo(tmp_path, total=total)
    proc = check_pr(repo, RAISE_20, [labeled()], [comment(record_of(tmp_path, RAISE_20))])
    assert proc.returncode == code, proc.stdout + proc.stderr


def test_the_pull_request_is_read_once(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    proc, seen = check_pr_requests(repo, RAISE_20, [labeled()], [comment(record_of(tmp_path, RAISE_20))])
    assert proc.returncode == 0, proc.stderr
    assert [r.path for r in seen].count(f"{API_PREFIX}/pulls/{PR}") == 1


@pytest.mark.parametrize("budget_in_pr", [100, 119, 121])
def test_the_pr_must_raise_the_budget_file_to_base_plus_amount(tmp_path: Path, budget_in_pr: int) -> None:
    repo = raised_repo(tmp_path, budget=budget_in_pr)
    proc = check_pr(repo, RAISE_20, [labeled()], [comment(record_of(tmp_path, RAISE_20))])
    assert proc.returncode == 1, proc.stdout
    assert BUDGET_FILE in proc.stderr and "120" in proc.stderr


def test_the_label_does_not_cover_a_change_of_the_tolerance(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    write(repo, BUDGET_FILE, budget_text(120, 1000))
    grow(repo, 130)
    proc = check_pr(repo, RAISE_20, [labeled()], [comment(record_of(tmp_path, RAISE_20))])
    assert proc.returncode == 1, proc.stdout


@pytest.mark.parametrize(
    ("events", "attached"),
    [
        ([], False),
        ([labeled(actor="someone")], True),
        ([labeled(), labeled(event="unlabeled", at="2026-01-01T00:11:00Z")], False),
        ([labeled(), labeled(event="unlabeled", at="2026-01-01T00:11:00Z"), labeled(actor="bot", at="2026-01-01T00:12:00Z")], True),
        ([labeled(name="bug")], True),
    ],
    ids=["no-label", "not-the-owner", "removed", "re-added-by-another", "another-label"],
)
def test_a_label_the_owner_did_not_put_is_no_label(tmp_path: Path, events: list[dict[str, object]], attached: bool) -> None:
    repo = raised_repo(tmp_path)
    proc = check_pr(repo, RAISE_20, events, [comment(record_of(tmp_path, RAISE_20))], attached=attached)
    assert proc.returncode == 1, proc.stdout
    assert BUDGET_FILE in proc.stderr and "超えています" in proc.stderr


def test_within_the_base_budget_an_invalid_label_changes_nothing(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    grow(repo, 110)
    assert check_pr(repo, RAISE_20, [labeled(actor="someone")], []).returncode == 0


def test_an_amount_changed_after_labeling_voids_the_label_until_it_is_restored(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    comments = [comment(record_of(tmp_path, RAISE_20))]
    changed = check_pr(repo, "budget-raise: +5000", [labeled()], comments)
    assert changed.returncode == 1 and "+5000" in changed.stderr and "+20" in changed.stderr
    assert check_pr(repo, RAISE_20, [labeled()], comments).returncode == 0


def test_relabeling_approves_the_new_amount(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    old = comment(record_of(tmp_path, "budget-raise: +5", "2026-01-01T00:00:40Z"), at="2026-01-01T00:01:00Z")
    events = [labeled(at="2026-01-01T00:00:40Z"), labeled(event="unlabeled", at="2026-01-01T00:05:00Z"), labeled()]
    proc = check_pr(repo, RAISE_20, events, [old, comment(record_of(tmp_path, RAISE_20))])
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    "body",
    ["", None, "budget-raise: 20", "budget-raise: -20", "budget-raise: +<バイト>", "上げる量は budget-raise: +20", "budget-raise: +20\nbudget-raise: +30"],
)
def test_without_exactly_one_amount_line_the_label_is_void(tmp_path: Path, body: str | None) -> None:
    repo = raised_repo(tmp_path)
    proc = check_pr(repo, body, [labeled()], [comment(record_of(tmp_path, body))])
    assert proc.returncode == 1 and "budget-raise: +" in proc.stderr, proc.stdout


@pytest.mark.parametrize(
    ("user", "at", "updated"),
    [
        ({"login": OWNER, "type": "User"}, RECORDED_AT, None),
        ({"login": "github-actions[bot]", "type": "User"}, RECORDED_AT, None),
        (BOT, "2026-01-01T00:09:00Z", None),
        (BOT, RECORDED_AT, "2026-01-01T00:30:00Z"),
    ],
    ids=["by-a-person", "not-a-bot", "older-than-the-label", "edited"],
)
def test_only_the_untouched_record_the_workflow_posted_for_this_labeling_is_read(
    tmp_path: Path, user: dict[str, str], at: str, updated: str | None
) -> None:
    repo = raised_repo(tmp_path)
    proc = check_pr(repo, RAISE_20, [labeled()], [comment(record_of(tmp_path, RAISE_20), user, at, updated)])
    assert proc.returncode == 1, proc.stdout
    assert "控え" in proc.stderr


def test_a_later_record_does_not_override_the_first_one_for_this_labeling(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    first = comment(record_of(tmp_path, "budget-raise: +5"))
    later = comment(record_of(tmp_path, RAISE_20), at="2026-01-01T00:20:00Z")
    assert check_pr(repo, RAISE_20, [labeled()], [first, later]).returncode == 1


@pytest.mark.parametrize(("body", "code"), [("budget-raise: +20", 0), ("budget-raise: +500", 1)])
def test_a_record_of_a_removed_labeling_that_arrives_late_is_not_read(tmp_path: Path, body: str, code: int) -> None:
    """外す前の付与（+500）の控えが、付け直し（+20）の後に投稿される順序。"""
    repo = raised_repo(tmp_path)
    events = [labeled(at="2026-01-01T00:00:00Z"), labeled(event="unlabeled", at="2026-01-01T00:05:00Z"), labeled()]
    stale = comment(record_of(tmp_path, "budget-raise: +500", "2026-01-01T00:00:00Z"), at="2026-01-01T00:10:05Z")
    current = comment(record_of(tmp_path, "budget-raise: +20"))
    proc = check_pr(repo, body, events, [stale, current])
    assert proc.returncode == code, proc.stdout + proc.stderr


def test_the_pr_timestamp_of_a_labeling_may_be_slightly_before_its_event(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    proc = check_pr(repo, RAISE_20, [labeled()], [comment(record_of(tmp_path, RAISE_20, "2026-01-01T00:09:59Z"))])
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("response", [{"message": "x"}, []])
def test_a_github_response_of_an_unexpected_shape_is_an_error(tmp_path: Path, response: object) -> None:
    repo = raised_repo(tmp_path)
    with serve_routes({("GET", f"{API_PREFIX}/pulls/{PR}"): (200, response)}) as (url, _):
        env = clean_env(GITHUB_API_URL=url, GITHUB_TOKEN="t", GITHUB_REPOSITORY=f"{OWNER}/widgets")
        proc = check(repo, "--pr", str(PR), env=env)
    assert proc.returncode == 3 and "Traceback" not in proc.stderr, proc.stderr


def test_events_and_comments_past_the_first_page_are_read(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    events = [labeled(name="bug") for _ in range(100)] + [labeled()]
    comments = [comment("x") for _ in range(100)] + [comment(record_of(tmp_path, RAISE_20))]
    proc = check_pr(repo, RAISE_20, events, comments)
    assert proc.returncode == 0, proc.stderr


def test_without_a_pr_number_an_over_budget_change_fails_and_says_how_to_check_the_label(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    proc = check(repo)
    assert proc.returncode == 1 and "CHECK_PR_NUMBER" in proc.stderr


def test_a_label_that_cannot_be_read_is_an_error_not_a_pass(tmp_path: Path) -> None:
    repo = raised_repo(tmp_path)
    with serve_routes({}) as (url, _):
        env = clean_env(GITHUB_API_URL=url, GITHUB_TOKEN="t", GITHUB_REPOSITORY=f"{OWNER}/widgets")
        assert check(repo, "--pr", str(PR), env=env).returncode == 3
    assert check(repo, "--pr", str(PR)).returncode == 3


def test_the_repository_is_read_from_origin_when_the_environment_does_not_name_it(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    git(repo, "remote", "add", "origin", f"https://github.com/{OWNER}/widgets.git")
    grow(repo, 200)
    pull = pull_response("")
    with serve_routes({("GET", f"{API_PREFIX}/pulls/{PR}"): (200, pull)}) as (url, seen):
        proc = check(repo, "--pr", str(PR), env=clean_env(GITHUB_API_URL=url, GH_TOKEN="t"))
    assert proc.returncode == 1, proc.stderr
    assert [r.path for r in seen] == [f"{API_PREFIX}/pulls/{PR}"]


# --- 控えを投稿する `record` ---


def test_the_body_is_not_expanded_and_not_copied_into_the_record(tmp_path: Path) -> None:
    body = record_of(tmp_path, "$(touch pwned) `id`\nbudget-raise: +20\n@someone")
    assert "+20" in body
    assert "pwned" not in body and "@someone" not in body


def test_record_fails_loudly_when_it_cannot_post(tmp_path: Path) -> None:
    proc, _ = record(tmp_path, RAISE_20, routes={})
    assert proc.returncode == 3 and proc.stderr
