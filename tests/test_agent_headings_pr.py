"""check_agent_headings.py --event: CI では、PR が触った文書の違反だけを落とし、ほかは警告にする。

利用側は検査を `@main` で呼ぶので、検査が厳しくなると、何も変えていない利用側の無関係な PR まで止まる。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from conftest import REPO_ROOT, make_doc
from fake_github import Request, Response, serve_routes
from gitrepo import git

SCRIPT = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "check_agent_headings.py"
COMPARE = "/repos/acme/widgets/compare/main...abc123"
PR_EVENT = {"pull_request": {"base": {"ref": "main"}, "head": {"sha": "abc123"}}}
SPEC = {"files": [{"path": "docs/agents/a.md", "headings": ["見出し甲"]}]}


@pytest.fixture(autouse=True)
def checkout(tmp_path: Path) -> None:
    """利用側の CI は、actions/checkout した git の作業ツリーで検査する。"""
    git(tmp_path, "init", "-q")


def changed(filename: str, status: str = "modified", previous: str | None = None) -> dict[str, str]:
    """`GET /repos/{repo}/compare/{base}...{head}` の `files` の 1 件。"""
    entry = {"filename": filename, "status": status}
    if previous:
        entry["previous_filename"] = previous
    return entry


@contextmanager
def github(*files: dict[str, str], response: Response | None = None) -> Iterator[tuple[str, list[Request]]]:
    with serve_routes({("GET", COMPARE): response or (200, {"files": list(files)})}) as served:
        yield served


def run(root: Path, api: str, event: object = PR_EVENT, *args: str, spec: object = SPEC) -> subprocess.CompletedProcess[str]:
    spec_path = root / "spec.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    event_path = root / "event.json"
    event_path.write_text(json.dumps(event), encoding="utf-8")
    env = {**os.environ, "GITHUB_API_URL": api, "GITHUB_REPOSITORY": "acme/widgets", "GITHUB_TOKEN": "t"}
    cmd = [sys.executable, str(SCRIPT), "--spec", str(spec_path), "--root", str(root), "--event", str(event_path), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)


def annotations(proc: subprocess.CompletedProcess[str], level: str) -> list[str]:
    return [line for line in proc.stdout.splitlines() if line.startswith(f"::{level}::")]


def test_a_violation_in_a_document_the_pr_touched_is_an_error(tmp_path: Path) -> None:
    make_doc(tmp_path, "a.md", "# t\n")
    with github(changed("docs/agents/a.md")) as (api, _):
        proc = run(tmp_path, api)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    [error] = annotations(proc, "error")
    assert "## 見出し甲" in error
    assert not annotations(proc, "warning")


def test_a_violation_in_an_untouched_document_is_a_warning_with_the_same_text(tmp_path: Path) -> None:
    make_doc(tmp_path, "a.md", "# t\n")
    with github(changed("docs/agents/a.md")) as (api, _):
        [error] = annotations(run(tmp_path, api), "error")
    with github(changed("src/app.py")) as (api, _):
        proc = run(tmp_path, api)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert annotations(proc, "warning") == [error.replace("::error::", "::warning::")]
    assert not annotations(proc, "error")


@pytest.mark.parametrize(
    "entry",
    [changed("docs/agents/a.md", "removed"), changed("docs/agents/b.md", "renamed", previous="docs/agents/a.md")],
    ids=["removed", "renamed"],
)
def test_a_document_the_pr_removed_or_renamed_away_is_an_error(tmp_path: Path, entry: dict[str, str]) -> None:
    with github(entry) as (api, _):
        proc = run(tmp_path, api)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    [error] = annotations(proc, "error")
    assert "docs/agents/a.md: ファイルがありません" in error


def test_a_run_that_is_not_a_pull_request_only_warns_and_reads_nothing(tmp_path: Path) -> None:
    make_doc(tmp_path, "a.md", "# t\n")
    with github() as (api, seen):
        proc = run(tmp_path, api, {"ref": "refs/heads/main", "commits": []})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "## 見出し甲" in annotations(proc, "warning")[0]
    assert not annotations(proc, "error") and not seen


@pytest.mark.parametrize(
    "response",
    [
        (403, {"message": "Resource not accessible by integration"}),
        (200, {"status": "ahead"}),
        (200, {"files": [changed(f"f{n}") for n in range(300)]}),
    ],
    ids=["forbidden", "no-files", "truncated-at-300"],
)
def test_when_the_changed_files_cannot_be_read_every_violation_is_an_error_and_says_so(tmp_path: Path, response: Response) -> None:
    make_doc(tmp_path, "a.md", "# t\n")
    with github(response=response) as (api, _):
        proc = run(tmp_path, api)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    unread, violation = annotations(proc, "error")
    assert "変更ファイルの一覧を読めなかった" in unread and "contents: read" in unread
    assert "## 見出し甲" in violation
    assert "Traceback" not in proc.stderr and not annotations(proc, "warning")


def test_only_the_touched_document_fails_and_an_ignored_one_stays_silent(tmp_path: Path) -> None:
    files = [{"path": f"docs/agents/{name}.md", "headings": ["見出し甲"]} for name in ("a", "b", "c")]
    for name in ("a", "b", "c"):
        make_doc(tmp_path, f"{name}.md", "# t\n")
    with github(changed("docs/agents/a.md"), changed("docs/agents/c.md")) as (api, _):
        proc = run(tmp_path, api, PR_EVENT, "--ignore-list", "docs/agents/c.md", spec={"files": files})
    assert proc.returncode == 1, proc.stdout + proc.stderr
    [error] = annotations(proc, "error")
    [warning] = annotations(proc, "warning")
    assert "docs/agents/a.md" in error and "docs/agents/b.md" in warning
    assert "docs/agents/c.md" not in proc.stdout


DISPATCH_SPEC = {"files": [{"path": "docs/agents/ccw-dispatch.md", "headings": ["モデル表に足す行"]}]}


@pytest.mark.parametrize(("touched", "level", "code"), [("docs/agents/ccw-dispatch.md", "error", 1), ("docs/agents/a.md", "warning", 0)])
def test_unused_dispatch_table_rows_follow_the_same_rule(tmp_path: Path, touched: str, level: str, code: int) -> None:
    make_doc(tmp_path, "ccw-dispatch.md", "## モデル表に足す行\n\n- `tdd haiku`\n")
    with github(changed(touched)) as (api, _):
        proc = run(tmp_path, api, spec=DISPATCH_SPEC)
    assert proc.returncode == code, proc.stdout + proc.stderr
    [found] = annotations(proc, level)
    assert "- `tdd haiku`" in found and "create-session-args.md" in found


ACTION = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "action.yml"


def test_the_action_step_hands_the_event_and_the_token_to_the_check(tmp_path: Path) -> None:
    """利用側が呼ぶのは composite action。文書が 1 つも無いリポの、何も触らない PR は警告だけで通る。"""
    step = yaml.safe_load(ACTION.read_text(encoding="utf-8"))["runs"]["steps"][0]
    expressions = {"github.action_path": str(ACTION.parent), "github.token": "step-token", "inputs.root": str(tmp_path), "inputs.ignore": ""}
    step_env = {name: re.sub(r"\$\{\{ *(\S+) *\}\}", lambda m: expressions[m.group(1)], value) for name, value in step["env"].items()}
    event = tmp_path / "event.json"
    event.write_text(json.dumps(PR_EVENT), encoding="utf-8")
    outer = {name: value for name, value in os.environ.items() if name not in ("GITHUB_TOKEN", "GH_TOKEN")}
    with github() as (api, seen):
        actions = {"GITHUB_EVENT_PATH": str(event), "GITHUB_REPOSITORY": "acme/widgets", "GITHUB_API_URL": api}
        proc = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], capture_output=True, text=True, check=False,
                              env={**outer, **actions, **step_env})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert annotations(proc, "warning") and not annotations(proc, "error")
    assert [request.authorization for request in seen] == ["Bearer step-token"]


@pytest.mark.parametrize(("touched", "level", "code"), [("sub/docs/agents/a.md", "error", 1), ("docs/agents/a.md", "warning", 0)])
def test_a_root_below_the_repository_root_matches_the_paths_under_it(tmp_path: Path, touched: str, level: str, code: int) -> None:
    """比較 API のパスはリポの根から、違反のパスは `root` から。"""
    make_doc(tmp_path / "sub", "a.md", "# t\n")
    with github(changed(touched)) as (api, _):
        proc = run(tmp_path / "sub", api)
    assert proc.returncode == code, proc.stdout + proc.stderr
    assert "docs/agents/a.md" in annotations(proc, level)[0]


def test_a_root_outside_any_checkout_cannot_be_matched_so_every_violation_is_an_error(tmp_path: Path) -> None:
    shutil.rmtree(tmp_path / ".git")
    make_doc(tmp_path, "a.md", "# t\n")
    with github(changed("src/app.py")) as (api, _):
        proc = run(tmp_path, api)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    unread, violation = annotations(proc, "error")
    assert ".git" in unread and "## 見出し甲" in violation


def test_a_row_with_invalid_utf8_is_still_reported_on_a_strict_stdout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    make_doc(tmp_path, "ccw-dispatch.md", "## モデル表に足す行\n\n")
    (tmp_path / "docs" / "agents" / "ccw-dispatch.md").write_bytes("## モデル表に足す行\n\n- `tdd ".encode() + b"\xff`\n")
    with github() as (api, _):
        proc = run(tmp_path, api, {"ref": "refs/heads/main"}, spec=DISPATCH_SPEC)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "- `tdd" in annotations(proc, "warning")[0]
