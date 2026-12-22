"""`pr_creation skill`（PostToolUse の Skill の入口）。stdin の JSON と一時 git リポ、偽の GitHub port で、何を差し込むかを確かめる。"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from conftest import PLUGIN
from gitrepo import git
from pr_creation import render
from pr_creation.__main__ import main
from runbook_section import read_section
from session_closeout.judge import IssueState, PullRequest
from stub_github import StubGitHub

MERGED = PullRequest(number=1, state="closed", merged=True, draft=False)
OPEN = PullRequest(number=2, state="open", merged=False, draft=True)
CLOSED = PullRequest(number=3, state="closed", merged=False, draft=False)
FLOW = "mattpocock-skills:writing-for-agents"
RULES = read_section(PLUGIN / "skills" / "review-dialogue" / "runbook.md", "hook が差し込む最低限").strip()


def branch_repo(path: Path, branch: str = "claude/issue-570") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", branch)
    git(path, "remote", "add", "origin", "https://github.com/acme/widgets")
    return path


def github_with(*prs: PullRequest) -> StubGitHub:
    return StubGitHub(issue=lambda _n: IssueState(state="open", prs=list(prs)))


def run_skill(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], repo: Path, skill: str,
              github: StubGitHub | None, plugin_root: Path = PLUGIN) -> tuple[int, str, str]:
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": skill}, "cwd": str(repo)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    code = main(["skill", "--plugin-root", str(plugin_root), "--fallback-cwd", str(repo)], github=github)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def context_of(out: str) -> str:
    return json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_a_merged_branch_gets_nothing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    got = run_skill(monkeypatch, capsys, branch_repo(tmp_path / "r"), "mattpocock-skills:writing-for-agents", github_with(MERGED))
    assert got == (0, "", "")


def unreadable(_number: int) -> IssueState:
    raise ValueError("#570 の issue / PR を取れない")


@pytest.mark.parametrize(
    "github",
    [github_with(), github_with(OPEN), github_with(CLOSED), github_with(MERGED, OPEN), StubGitHub(issue=unreadable)],
    ids=["no-pr", "open", "closed-unmerged", "merged-then-open", "unreadable"],
)
def test_an_unmerged_or_unknown_branch_gets_the_reminder(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                         tmp_path: Path, github: StubGitHub) -> None:
    code, out, _ = run_skill(monkeypatch, capsys, branch_repo(tmp_path / "r"), FLOW, github)
    assert code == 0
    assert context_of(out).endswith(render(570, str(PLUGIN), RULES, pr_created=False))


def test_without_a_token_the_reminder_stays_and_the_reason_goes_to_stderr(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    code, out, err = run_skill(monkeypatch, capsys, branch_repo(tmp_path / "r"), FLOW, None)
    assert code == 0 and "claude/issue-570" in context_of(out)
    assert err.startswith("tdd-seam-policy:") and "PR の状態を確かめられません" in err


@pytest.mark.parametrize("branch, skill", [("main", FLOW), ("claude/issue-570", "mattpocock-skills:code-review")])
def test_github_is_not_asked_when_nothing_would_be_injected(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                            tmp_path: Path, branch: str, skill: str) -> None:
    asked: list[int] = []
    github = StubGitHub(issue=lambda n: asked.append(n) or IssueState(state="open", prs=[]))
    got = run_skill(monkeypatch, capsys, branch_repo(tmp_path / "r", branch), skill, github)
    assert (got, asked) == ((0, "", ""), [])


def test_missing_runbook_section_warns_under_the_callers_name(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                              tmp_path: Path) -> None:
    code, out, err = run_skill(monkeypatch, capsys, branch_repo(tmp_path / "r"), FLOW, github_with(), plugin_root=tmp_path / "no")
    assert code == 0 and "claude/issue-570" in context_of(out)
    assert err.startswith("tdd-seam-policy:") and "pr-review-dispatch" not in err


def test_an_exception_is_loud_under_the_callers_name(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                                                     tmp_path: Path) -> None:
    import pr_creation.skill

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(pr_creation.skill, "context", boom)
    code, out, err = run_skill(monkeypatch, capsys, branch_repo(tmp_path / "r"), FLOW, github_with())
    assert (code, out) == (1, "") and "boom" in err
    assert err.startswith("tdd-seam-policy:")
    # jq・python3 が無いときの bash の案内と同じく、シームの手順も知らせる。
    assert "child-tdd-seam.md" in err and "child-review-dispatch.md" in err
