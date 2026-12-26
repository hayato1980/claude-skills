"""プラグインの hook 3 本と hooks.json の検証。

- pr-review-dispatch.sh: 作成した PR の head が claude/issue-<N> のときだけ、PR 作成直後にレビュー dispatch を促し、本文に閉じるキーワードが無ければ知らせる。
- tdd-seam-policy.sh: claude/issue-<N> で mattpocock-skills:tdd を発動したときだけ、シームを記録して進む手順へ導く。
- deny-mattpocock-implement.sh: 対象リポの docs/agents/dev-workflow.md で有効にしたときだけ /implement を止める。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conftest import HOOKS, PLUGIN, registered_command
from fake_github import serve_routes
from gitrepo import git
from relays import HOOK_NAMES

from pr_creation import render
from pr_creation.__main__ import MANUAL, TDD_MANUAL
from runbook_section import read_section

DISPATCH_HOOK = HOOKS / "impl" / "pr-review-dispatch.sh"
DENY_HOOK = HOOKS / "impl" / "deny-mattpocock-implement.sh"


def run_hook(hook: Path, payload: dict[str, object], *, env_path: str | None = None,
             stdin_override: str | None = None, cwd: Path | None = None,
             extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **({"PATH": env_path} if env_path is not None else {}), **(extra_env or {})}
    return subprocess.run(["bash", str(hook)], input=stdin_override if stdin_override is not None else json.dumps(payload),
                          capture_output=True, text=True, check=False, env=env, cwd=cwd)


# 作成した PR の本文は GitHub から読む。指定しないテストは、何も待ち受けていない loopback に向けて実物に触れない。
NO_GITHUB = {"GITHUB_API_URL": "http://127.0.0.1:9", "GH_TOKEN": "t", "no_proxy": "127.0.0.1"}


def pr_routes(body: str | None, *, issue: int, repo: str = "o/r") -> dict[tuple[str, str], tuple[int, object]]:
    """head が claude/issue-<issue> の open の PR #12（本文は `body`）を返す偽 GitHub の経路。"""
    summary = {"number": 12, "state": "open", "merged_at": None, "draft": True}
    full = {**summary, "head": {"ref": f"claude/issue-{issue}"}, "title": "t", "body": body, "labels": [], "mergeable_state": "unknown"}
    return {("GET", f"/repos/{repo}/issues/{issue}"): (200, {"state": "open"}),
            ("GET", f"/repos/{repo}/pulls"): (200, [summary]),
            ("GET", f"/repos/{repo}/pulls/12"): (200, full)}


def run_dispatch_raw(stdin: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    kwargs["extra_env"] = {**NO_GITHUB, **kwargs.get("extra_env", {})}
    return run_hook(DISPATCH_HOOK, {}, stdin_override=stdin, **kwargs)


def run_dispatch(payload: dict[str, object], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return run_dispatch_raw(json.dumps(payload, separators=(",", ":")), **kwargs)


def dispatch_context(proc: subprocess.CompletedProcess[str]) -> str:
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse"
    return out["additionalContext"]


def mcp_payload(head: str | None, tool_response: object | None = None) -> dict[str, object]:
    tool_input: dict[str, object] = {"owner": "o", "repo": "r", "title": "t", "base": "main"}
    if head is not None:
        tool_input["head"] = head
    payload: dict[str, object] = {"hook_event_name": "PostToolUse", "tool_name": "mcp__github__create_pull_request",
                                  "tool_input": tool_input}
    if tool_response is not None:
        payload["tool_response"] = tool_response
    return payload


def bash_payload(command: str, tool_response: object | None = None) -> dict[str, object]:
    payload: dict[str, object] = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    if tool_response is not None:
        payload["tool_response"] = tool_response
    return payload


class TestPrReviewDispatchHook:
    """配線だけを subprocess で確かめる。判定の表は tests/test_pr_creation.py（純粋関数）が持つ。"""

    def test_mcp_creation_of_an_issue_branch_gets_the_dispatch_reminder(self) -> None:
        ctx = dispatch_context(run_dispatch(mcp_payload("claude/issue-1429")))
        assert "PR 作成後の自動レビュー dispatch" in ctx
        assert "#1429" in ctx and "claude/issue-1429" in ctx
        path = HOOKS.parent / "skills" / "review-dialogue" / "child-review-dispatch.md"
        assert str(path) in ctx and path.is_file()
        assert f"scripts/ci/session_closeout.sh --plugin-root {PLUGIN} counterpart --want reviewer --issue 1429" in ctx
        assert "`/code-review` は回さない" in ctx

    def test_the_minimum_rules_come_from_the_runbook_section(self) -> None:
        # 規則の文は runbook の節が正本。節を読めていれば、その本文（役割マーカー・resolve しない・3 手）が差し込まれる。
        with serve_routes(pr_routes("Closes #7", issue=7)) as (api, _):
            proc = run_dispatch(mcp_payload("claude/issue-7"), extra_env={"GITHUB_API_URL": api})
        ctx = dispatch_context(proc)
        assert "[修正]" in ctx and "resolve しない" in ctx
        assert "相手を引く" in ctx and "ポーク" in ctx and "自己チェックイン" in ctx
        assert proc.stderr == ""

    def test_gh_api_creation_gets_the_dispatch_reminder(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f title=t -f head=claude/issue-74 -f base=main"
        ctx = dispatch_context(run_dispatch(bash_payload(cmd)))
        assert "#74" in ctx and "claude/issue-74" in ctx

    def test_a_creation_captured_in_a_variable_gets_the_dispatch_reminder(self) -> None:
        cmd = 'url="$(gh api repos/o/r/pulls -X POST -f title=t -f head=claude/issue-672 --jq .html_url)"'
        ctx = dispatch_context(run_dispatch(bash_payload(cmd, {"stdout": "", "stderr": ""})))
        assert "#672" in ctx and "claude/issue-672" in ctx

    @pytest.mark.parametrize("command", ["ls -la", "git push -u origin claude/issue-74", "gh api repos/o/r/pulls/5"])
    def test_a_bash_input_without_a_creation_is_dropped_quietly(self, command: str) -> None:
        # `pulls` を含まない入力は python を起動せずに捨てる。含むが作成でないものは python が捨てる。
        proc = run_dispatch(bash_payload(command))
        assert (proc.returncode, proc.stdout.strip(), proc.stderr.strip()) == (0, "", "")

    @pytest.mark.parametrize("head", ["claude/happy-fox-1a2b3c", "claude/issue-12-extra", "main"])
    def test_other_heads_get_nothing(self, head: str) -> None:
        proc = run_dispatch(mcp_payload(head))
        assert (proc.returncode, proc.stdout.strip(), proc.stderr.strip()) == (0, "", "")

    @pytest.mark.parametrize("stdin", ["", "not json", "[]"])
    def test_unreadable_input_is_fail_soft(self, stdin: str) -> None:
        proc = run_dispatch_raw(stdin)
        assert (proc.returncode, proc.stdout.strip()) == (0, "")

    def test_a_creation_without_a_readable_head_says_so_on_stderr(self) -> None:
        proc = run_dispatch(mcp_payload(None, {"id": 1, "url": "u"}))
        assert (proc.returncode, proc.stdout.strip()) == (0, "")
        assert "head" in proc.stderr

    def test_missing_python3_is_loud_not_silent(self, tmp_path: Path) -> None:
        # python3 が無いのに黙って成功すると、この hook が防ぎたい「レビューが dispatch されないまま止まる」が起きる。
        bindir = tmp_path / "bin"
        bindir.mkdir()
        for tool in ("bash", "cat", "dirname"):
            found = shutil.which(tool)
            assert found
            (bindir / tool).symlink_to(found)
        proc = run_dispatch(mcp_payload("claude/issue-1"), env_path=str(bindir))
        assert proc.returncode == 1
        assert "python3" in proc.stderr and MANUAL in proc.stderr
        assert proc.stdout.strip() == ""

    def test_a_module_of_the_same_name_in_the_cwd_is_not_picked_up(self, tmp_path: Path) -> None:
        (tmp_path / "pr_creation").mkdir()
        (tmp_path / "pr_creation" / "__init__.py").write_text("raise SystemExit('hijacked')\n")
        (tmp_path / "pr_creation.py").write_text("raise SystemExit('hijacked')\n")
        proc = run_dispatch(mcp_payload("claude/issue-5"), cwd=tmp_path, extra_env={"PYTHONPATH": ""})
        assert "claude/issue-5" in dispatch_context(proc)


def rendered_after_creation(issue: int) -> str:
    """キーワードの知らせが無いときの、PR 作成後の差し込み文の全体。"""
    return render(issue, str(PLUGIN), read_section(PLUGIN / "skills" / "review-dialogue" / "runbook.md", "hook が差し込む最低限").strip())


class TestPrReviewDispatchHookClosingKeyword:
    """作成した PR の本文に issue を閉じるキーワードが無ければ、作成直後の差し込みで知らせる（規則は body-check のもの）。"""

    def test_a_body_without_the_keyword_is_reported_before_the_dispatch_reminder(self) -> None:
        with serve_routes(pr_routes("直した。", issue=5)) as (api, _):
            ctx = dispatch_context(run_dispatch(mcp_payload("claude/issue-5"), extra_env={"GITHUB_API_URL": api}))
        assert "PR #12 の本文に #5 を閉じるキーワードが無い" in ctx and "`Closes #5`" in ctx
        assert ctx.index("閉じるキーワードが無い") < ctx.index("PR 作成後の自動レビュー dispatch")

    def test_a_gh_api_creation_is_read_from_the_repo_of_the_endpoint(self, tmp_path: Path) -> None:
        # 作業ディレクトリの origin と違うリポに作っても、作った先の PR を読む。
        repo = make_repo(tmp_path / "r", "claude/issue-5")
        git(repo, "remote", "add", "origin", "https://github.com/acme/other")
        cmd = "gh api repos/acme/widgets/pulls -f title=t -f head=claude/issue-5 -f base=main --jq .html_url"
        with serve_routes(pr_routes("直した。", issue=5, repo="acme/widgets")) as (api, _):
            proc = run_dispatch(bash_payload(cmd), cwd=repo, extra_env={"GITHUB_API_URL": api})
        assert "PR #12 の本文に #5 を閉じるキーワードが無い" in dispatch_context(proc)

    def test_a_placeholder_endpoint_is_read_from_the_origin_of_the_cwd(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path / "r", "claude/issue-5")
        git(repo, "remote", "add", "origin", "https://github.com/acme/widgets")
        cmd = "gh api 'repos/{owner}/{repo}/pulls' -f title=t -f head=claude/issue-5 -f base=main"
        payload = {**bash_payload(cmd), "cwd": str(repo)}
        with serve_routes(pr_routes("直した。", issue=5, repo="acme/widgets")) as (api, _):
            proc = run_dispatch(payload, extra_env={"GITHUB_API_URL": api})
        assert "PR #12 の本文に #5 を閉じるキーワードが無い" in dispatch_context(proc)

    def test_a_cd_before_a_placeholder_endpoint_reads_the_origin_of_that_directory(self, tmp_path: Path) -> None:
        here, there = make_repo(tmp_path / "here", "claude/issue-5"), make_repo(tmp_path / "there", "claude/issue-5")
        git(here, "remote", "add", "origin", "https://github.com/acme/other")
        git(there, "remote", "add", "origin", "https://github.com/acme/widgets")
        cmd = f"cd {there} && gh api 'repos/{{owner}}/{{repo}}/pulls' -f title=t -f head=claude/issue-5 -f base=main"
        with serve_routes(pr_routes("直した。", issue=5, repo="acme/widgets")) as (api, _):
            proc = run_dispatch({**bash_payload(cmd), "cwd": str(here)}, extra_env={"GITHUB_API_URL": api})
        assert "PR #12 の本文に #5 を閉じるキーワードが無い" in dispatch_context(proc)

    def test_an_unknown_directory_is_not_guessed(self, tmp_path: Path) -> None:
        here = make_repo(tmp_path / "here", "claude/issue-5")
        git(here, "remote", "add", "origin", "https://github.com/acme/widgets")
        cmd = "cd \"$DIR\" && gh api 'repos/{owner}/{repo}/pulls' -f title=t -f head=claude/issue-5 -f base=main"
        with serve_routes(pr_routes("直した。", issue=5, repo="acme/widgets")) as (api, seen):
            proc = run_dispatch({**bash_payload(cmd), "cwd": str(here)}, extra_env={"GITHUB_API_URL": api})
        assert "閉じるキーワード" not in dispatch_context(proc) and seen == []
        assert "作った先のリポを読めない" in proc.stderr

    def test_the_pr_named_by_the_response_is_read_without_the_list(self) -> None:
        # 一覧にまだ載っていない・ほかの open の PR がある、のどちらでも、作った PR を読む。
        routes = pr_routes("直した。", issue=5)
        only_the_pr = {key: value for key, value in routes.items() if key[1].endswith("/pulls/12")}
        cmd = "gh api repos/o/r/pulls -f title=t -f head=claude/issue-5 -f base=main --jq .html_url"
        with serve_routes(only_the_pr) as (api, seen):
            proc = run_dispatch(bash_payload(cmd, {"stdout": "https://github.com/o/r/pull/12\n"}), extra_env={"GITHUB_API_URL": api})
        assert "PR #12 の本文に #5 を閉じるキーワードが無い" in dispatch_context(proc)
        assert [r.path for r in seen] == ["/repos/o/r/pulls/12"]

    def test_without_a_number_in_the_response_the_newest_open_pr_is_read(self) -> None:
        listed = [{"number": n, "state": state, "merged_at": None, "draft": True} for n, state in ((11, "open"), (13, "closed"), (12, "open"))]
        routes = {**pr_routes("直した。", issue=5), ("GET", "/repos/o/r/pulls"): (200, listed)}
        with serve_routes(routes) as (api, _):
            proc = run_dispatch(mcp_payload("claude/issue-5"), extra_env={"GITHUB_API_URL": api})
        assert "PR #12 の本文に" in dispatch_context(proc)

    @pytest.mark.parametrize("body", ["Closes #5", "直した。\n\nfixes o/r#5"])
    def test_a_body_with_the_keyword_adds_nothing(self, body: str) -> None:
        with serve_routes(pr_routes(body, issue=5)) as (api, _):
            proc = run_dispatch(mcp_payload("claude/issue-5"), extra_env={"GITHUB_API_URL": api})
        assert dispatch_context(proc) == rendered_after_creation(5) and proc.stderr == ""

    @pytest.mark.parametrize("body", [None, "```\nCloses #5\n```", "`Closes #5`", "Closes #55"])
    def test_a_keyword_github_would_not_act_on_is_reported(self, body: str | None) -> None:
        with serve_routes(pr_routes(body, issue=5)) as (api, _):
            proc = run_dispatch(mcp_payload("claude/issue-5"), extra_env={"GITHUB_API_URL": api})
        assert "閉じるキーワードが無い" in dispatch_context(proc)

    def test_another_head_does_not_read_github(self) -> None:
        with serve_routes(pr_routes("x", issue=5)) as (api, seen):
            proc = run_dispatch(mcp_payload("claude/happy-fox-1a2b3c"), extra_env={"GITHUB_API_URL": api})
        assert (proc.stdout, seen) == ("", [])

    @pytest.mark.parametrize(
        "routes",
        [
            pytest.param({}, id="api-error"),
            pytest.param({**pr_routes("x", issue=5), ("GET", "/repos/o/r/pulls"): (200, [])}, id="no-open-pr"),
            pytest.param({**pr_routes("x", issue=5), ("GET", "/repos/o/r/pulls/12"): (200, {})}, id="unexpected-shape"),
        ],
    )
    def test_the_dispatch_reminder_survives_a_body_that_cannot_be_read(self, routes: dict) -> None:
        with serve_routes(routes) as (api, _):
            proc = run_dispatch(mcp_payload("claude/issue-5"), extra_env={"GITHUB_API_URL": api})
        ctx = dispatch_context(proc)
        assert "PR 作成後の自動レビュー dispatch" in ctx and "閉じるキーワード" not in ctx
        assert "pr-review-dispatch: PR の本文を確かめられませんでした" in proc.stderr


def write_dev_workflow(project: Path, body: str | None) -> None:
    (project / "docs" / "agents").mkdir(parents=True, exist_ok=True)
    if body is not None:
        (project / "docs" / "agents" / "dev-workflow.md").write_text(body, encoding="utf-8")


def run_deny(project: Path, prompt: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    payload = {"hook_event_name": "UserPromptSubmit", "prompt": prompt}
    return subprocess.run(["bash", str(DENY_HOOK)], input=json.dumps(payload), capture_output=True, text=True, check=False, env=env)


ENABLED = "# dev-workflow\n\n## /implement\n\n止める: はい\n"
DISABLED = "# dev-workflow\n\n## /implement\n\n止める: いいえ\n"


class TestDenyImplement:
    @pytest.mark.parametrize("prompt", ["/mattpocock-skills:implement", "/implement", "  /Implement 引数", "/implement\n続き"])
    def test_blocks_when_enabled(self, tmp_path: Path, prompt: str) -> None:
        write_dev_workflow(tmp_path, ENABLED)
        proc = run_deny(tmp_path, prompt)
        assert proc.returncode == 2
        assert "/tdd" in proc.stderr or "tdd" in proc.stderr

    @pytest.mark.parametrize("body", [DISABLED, None, "## /implement\n\n止める: たぶん\n", "## 別の節\n止める: はい\n"])
    def test_passes_when_not_enabled(self, tmp_path: Path, body: str | None) -> None:
        # 設定が無い・読めない・曖昧なときは止めない（このリポの設定が無いのに他リポ流儀を押し付けない）。
        write_dev_workflow(tmp_path, body)
        assert run_deny(tmp_path, "/implement").returncode == 0

    def test_a_line_in_a_code_fence_is_example_code_not_config(self, tmp_path: Path) -> None:
        write_dev_workflow(tmp_path, "## /implement\n\n```\n止める: はい\n```\n")
        assert run_deny(tmp_path, "/implement").returncode == 0
        write_dev_workflow(tmp_path, "## /implement\n\n```\n止める: いいえ\n```\n止める: はい\n")
        assert run_deny(tmp_path, "/implement").returncode == 2

    def test_a_key_value_line_without_a_space_after_the_colon_does_not_block(self, tmp_path: Path) -> None:
        write_dev_workflow(tmp_path, "## /implement\n\n止める:はい\n")
        assert run_deny(tmp_path, "/implement").returncode == 0

    def test_without_python3_the_hook_does_not_block(self, tmp_path: Path) -> None:
        """読み取りが動かないときは「設定が無いとき」と同じ側（止めない）に倒す。"""
        write_dev_workflow(tmp_path, ENABLED)
        bindir = tmp_path / "nopy"
        bindir.mkdir()
        for tool in ("bash", "env", "dirname", "cat", "jq", "grep"):
            if found := shutil.which(tool):
                (bindir / tool).symlink_to(found)
        env = {"PATH": str(bindir), "CLAUDE_PROJECT_DIR": str(tmp_path)}
        payload = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "/implement"})
        proc = subprocess.run([str(bindir / "bash"), str(DENY_HOOK)], input=payload, capture_output=True, text=True, check=False, env=env)
        assert proc.returncode == 0

    @pytest.mark.parametrize(
        "prompt",
        ["/mattpocock-skills:implement-spec", "なぜ /implement は禁止？", "/tdd #1", "普通の依頼"],
    )
    def test_never_blocks_other_prompts(self, tmp_path: Path, prompt: str) -> None:
        write_dev_workflow(tmp_path, ENABLED)
        assert run_deny(tmp_path, prompt).returncode == 0

    def test_empty_or_broken_input_is_fail_soft(self, tmp_path: Path) -> None:
        write_dev_workflow(tmp_path, ENABLED)
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}
        for raw in ("", "{not json"):
            proc = subprocess.run(["bash", str(DENY_HOOK)], input=raw, capture_output=True, text=True, check=False, env=env)
            assert proc.returncode == 0


class TestHooksJson:
    def test_registers_all_hooks_via_plugin_root(self) -> None:
        cfg = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
        submit = cfg["UserPromptSubmit"][0]["hooks"][0]["command"]
        pre = {entry["matcher"]: entry["hooks"][0]["command"] for entry in cfg["PreToolUse"]}
        post = {entry["matcher"]: entry["hooks"][0]["command"] for entry in cfg["PostToolUse"]}
        assert submit == registered_command("deny-mattpocock-implement")
        assert pre == {"Bash": registered_command("guard-ready-push")}
        assert post == {
            "mcp__github__create_pull_request": registered_command("pr-review-dispatch"),
            "Bash": registered_command("pr-review-dispatch"),
            "mcp__claude-code-remote__list_sessions": registered_command("trim-list-sessions"),
            "mcp__claude-code-remote__list_events": registered_command("trim-list-events"),
            "mcp__claude-code-remote__list_triggers": registered_command("trim-list-triggers"),
            "mcp__claude-code-remote__create_session": registered_command("record-dispatch"),
            "Skill": registered_command("tdd-seam-policy"),
        }

    def test_every_command_starts_from_a_plugin_root_with_a_space(self, tmp_path: Path) -> None:
        # #618: 登録した command をシェルに評価させる。hook の代わりに、起動された自分のパスを出す stub を置く。
        root = tmp_path / "with space" / "plugin"
        (root / "hooks").mkdir(parents=True)
        for name in HOOK_NAMES:
            stub = root / "hooks" / f"{name}.sh"
            stub.write_text('#!/usr/bin/env bash\necho "$0"\n')
            stub.chmod(0o755)
        cfg = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
        commands = [h["command"] for entries in cfg.values() for entry in entries for h in entry["hooks"]]
        assert commands
        started = set()
        for command in commands:
            proc = subprocess.run(["bash", "-c", command], capture_output=True, text=True, check=False,
                                  env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(root)})
            assert proc.returncode == 0, f"{command}: {proc.stderr}"
            started.add(proc.stdout.strip())
        assert started == {str(root / "hooks" / f"{name}.sh") for name in HOOK_NAMES}

    def test_registered_scripts_exist_and_are_executable(self) -> None:
        for name in HOOK_NAMES:
            assert os.access(HOOKS / f"{name}.sh", os.X_OK), name
            assert os.access(HOOKS / "impl" / f"{name}.sh", os.X_OK), name


SEAM_HOOK = HOOKS / "impl" / "tdd-seam-policy.sh"


def make_repo(path: Path, branch: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    return path


def run_seam(skill: str | None, *, cwd: Path | None, env_extra: dict[str, str] | None = None,
             stdin_override: str | None = None) -> subprocess.CompletedProcess[str]:
    payload: dict[str, object] = {"hook_event_name": "PostToolUse", "tool_name": "Skill",
                                  "tool_input": {} if skill is None else {"skill": skill, "args": "#5"}}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    env.update(env_extra or {})
    return subprocess.run(["bash", str(SEAM_HOOK)], input=stdin_override if stdin_override is not None else json.dumps(payload),
                          capture_output=True, text=True, check=False, env=env)


class TestTddSeamPolicy:
    """判断 0009: 対象ブランチで tdd を発動したときだけ、シームを記録して進む手順へ導く。"""

    def test_tdd_on_issue_branch_gets_the_seam_policy(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", "claude/issue-54"))
        assert proc.returncode == 0
        out = json.loads(proc.stdout)["hookSpecificOutput"]
        assert out["hookEventName"] == "PostToolUse"
        ctx = out["additionalContext"]
        assert "AskUserQuestion を出さない" in ctx and "返事を待たない" in ctx
        assert "claude/issue-54" in ctx
        assert "dispatch された tdd のシーム" in ctx

    def test_paths_in_the_policy_point_at_real_plugin_files(self, tmp_path: Path) -> None:
        # 修正側が読む先（child-tdd-seam.md・standards.md）は、プラグインの実ファイルの絶対パスで渡す。
        root = HOOKS.parent
        proc = run_seam("mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", "claude/issue-1"),
                        env_extra={"CLAUDE_PLUGIN_ROOT": str(root)})
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        for rel in ("skills/review-dialogue/child-tdd-seam.md", "skills/review-dialogue/child-review-dispatch.md",
                    "skills/review-dialogue/standards.md"):
            path = root / rel
            assert str(path) in ctx
            assert path.is_file()

    def test_leading_slash_in_skill_name_is_accepted(self, tmp_path: Path) -> None:
        proc = run_seam("/mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", "claude/issue-3"))
        assert "claude/issue-3" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    # PR を作らないスキル・名前の違うスキル・スキル名の無い入力
    @pytest.mark.parametrize(
        "skill",
        ["tdd", "other:tdd", None, "dev-workflow:review-dialogue", "dev-workflow:issue-inventory", "mattpocock-skills:code-review",
         "mattpocock-skills:grilling", "mattpocock-skills:pr"],
    )
    def test_other_skills_get_nothing(self, tmp_path: Path, skill: str | None) -> None:
        proc = run_seam(skill, cwd=make_repo(tmp_path / "r", "claude/issue-3"))
        assert proc.returncode == 0 and proc.stdout == ""

    @pytest.mark.parametrize("branch", ["main", "claude/brave-otter-x1y2z3", "claude/issue-3-retry"])
    def test_direct_work_branches_get_nothing(self, tmp_path: Path, branch: str) -> None:
        # 直接作業ではオーナーが会話にいるので、上流 tdd のとおり合意する。
        proc = run_seam("mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", branch))
        assert proc.returncode == 0 and proc.stdout == ""

    def test_branch_falls_back_to_project_dir_without_cwd(self, tmp_path: Path) -> None:
        repo = make_repo(tmp_path / "r", "claude/issue-9")
        proc = run_seam("mattpocock-skills:tdd", cwd=None, env_extra={"CLAUDE_PROJECT_DIR": str(repo)})
        assert "claude/issue-9" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_outside_a_git_repo_gets_nothing(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:tdd", cwd=tmp_path)
        assert proc.returncode == 0 and proc.stdout == ""

    @pytest.mark.parametrize("stdin_override", ["", "{not json"])
    def test_unreadable_input_is_fail_soft(self, tmp_path: Path, stdin_override: str) -> None:
        proc = run_seam(None, cwd=tmp_path, stdin_override=stdin_override)
        assert proc.returncode == 0 and proc.stdout == ""

    def test_missing_jq_is_loud_not_silent(self, tmp_path: Path) -> None:
        bindir = tmp_path / "bin"
        bindir.mkdir()
        for tool in ("bash", "cat", "git"):
            found = shutil.which(tool)
            assert found
            (bindir / tool).symlink_to(found)
        proc = run_seam("mattpocock-skills:tdd", cwd=tmp_path, env_extra={"PATH": str(bindir)})
        assert proc.returncode == 1
        assert "jq" in proc.stderr


class TestTddSeamPolicyReviewDispatchReminder:
    """#74 の保険: hooks.json の新しい登録が効く前でも、既存の Skill 登録の本体から dispatch を思い出させる。"""

    @pytest.mark.parametrize(
        "skill",
        ["mattpocock-skills:tdd", "mattpocock-skills:diagnosing-bugs", "mattpocock-skills:prototype",
         "mattpocock-skills:writing-for-agents"],
    )
    def test_flows_on_an_issue_branch_are_reminded_of_the_review_dispatch(self, tmp_path: Path, skill: str) -> None:
        proc = run_seam(skill, cwd=make_repo(tmp_path / "r", "claude/issue-74"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "PR 作成後の自動レビュー dispatch" in ctx
        assert "claude/issue-74" in ctx

    def test_other_flows_on_a_direct_branch_get_nothing(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:diagnosing-bugs", cwd=make_repo(tmp_path / "r", "claude/brave-otter-x1y2z3"))
        assert proc.returncode == 0 and proc.stdout == ""

    def test_writing_for_agents_gets_the_reminder_without_the_seam_steps(self, tmp_path: Path) -> None:
        # #312: 文書を直すフローもレビュー dispatch と push 前コマンドは受けるが、tdd 専用のシームの手順は受けない。
        proc = run_seam("mattpocock-skills:writing-for-agents", cwd=make_repo(tmp_path / "r", "claude/issue-312"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "PR 作成後の自動レビュー dispatch" in ctx and "push 前に流すコマンド" in ctx
        assert "dispatch された tdd のシーム" not in ctx


class TestTddSeamPolicyRepoSpecificFlows:
    """#235: 対象リポの docs/agents/ccw-dispatch.md「PR を開くフローに足す行」のスキルも PR を開くフローとして扱う。"""

    PUSH_LINE = "docs/agents/review-dialogue.md"

    @staticmethod
    def _repo_with_flows(path: Path, lines: str | None) -> Path:
        repo = make_repo(path, "claude/issue-235")
        if lines is not None:
            doc = repo / "docs" / "agents" / "ccw-dispatch.md"
            doc.parent.mkdir(parents=True)
            doc.write_text("# x\n\n## PR を開くフローに足す行\n\n" + lines + "\n\n## source_url\n\n- `x`\n")
        return repo

    def test_listed_repo_flow_gets_the_reminder_without_the_seam_steps(self, tmp_path: Path) -> None:
        repo = self._repo_with_flows(tmp_path / "r", "- `dl-ab-cycle`\n- `other-flow`")
        proc = run_seam("dl-ab-cycle", cwd=repo)
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "PR 作成後の自動レビュー dispatch" in ctx
        assert "dispatch された tdd のシーム" not in ctx
        assert "push 前に流すコマンド" in ctx and self.PUSH_LINE in ctx

    @pytest.mark.parametrize("skill", ["unlisted-flow", "dev-workflow:review-dialogue", "mattpocock-skills:code-review"])
    def test_unlisted_flows_and_reviewer_flows_get_nothing(self, tmp_path: Path, skill: str) -> None:
        repo = self._repo_with_flows(tmp_path / "r", "- `dl-ab-cycle`")
        proc = run_seam(skill, cwd=repo)
        assert proc.returncode == 0 and proc.stdout == ""

    def test_without_the_heading_only_the_builtin_flows_count(self, tmp_path: Path) -> None:
        repo = self._repo_with_flows(tmp_path / "r", None)
        assert run_seam("dl-ab-cycle", cwd=repo).stdout == ""
        assert "dispatch" in run_seam("mattpocock-skills:prototype", cwd=repo).stdout

    @pytest.mark.parametrize("skill", ["mattpocock-skills:tdd", "mattpocock-skills:diagnosing-bugs"])
    def test_builtin_flows_also_get_the_push_command_line(self, tmp_path: Path, skill: str) -> None:
        proc = run_seam(skill, cwd=make_repo(tmp_path / "r", "claude/issue-235"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "最初の push の前に" in ctx and "push 前に流すコマンド" in ctx and self.PUSH_LINE in ctx


class TestTddSeamPolicyOnAMergedBranch:
    """ブランチの PR がマージ済みなら、振り返りで参照に呼んだスキルには何も差し込まない。"""

    @pytest.mark.parametrize("merged_at, injected", [("2026-01-01T00:00:00Z", False), (None, True)])
    def test_the_pr_state_is_read_from_the_origin_repo(self, tmp_path: Path, merged_at: str | None, injected: bool) -> None:
        repo = make_repo(tmp_path / "r", "claude/issue-570")
        git(repo, "remote", "add", "origin", "https://github.com/acme/widgets")
        pull = {"number": 1, "state": "closed", "merged_at": merged_at, "draft": False}
        routes = {("GET", "/repos/acme/widgets/issues/570"): (200, {"state": "closed"}),
                  ("GET", "/repos/acme/widgets/pulls"): (200, [pull])}
        with serve_routes(routes) as (api, seen):
            proc = run_seam("mattpocock-skills:writing-for-agents", cwd=repo,
                            env_extra={"GITHUB_API_URL": api, "GH_TOKEN": "t", "no_proxy": "127.0.0.1"})
        assert (proc.returncode, bool(proc.stdout)) == (0, injected)
        assert any("head=acme%3Aclaude%2Fissue-570" in r.path for r in seen)


RUNBOOK = PLUGIN / "skills" / "review-dialogue" / "runbook.md"


def rendered_reminder(issue: int) -> str:
    """tdd-seam-policy が差し込むはずの dispatch 文（正本は pr_creation の render）。"""
    return render(issue, str(PLUGIN), read_section(RUNBOOK, "hook が差し込む最低限").strip(), pr_created=False)


class TestTddSeamPolicyReusesTheDispatchRendering:
    """#161: dispatch の差し込み文は pr_creation の render が正本。tdd 側はそれをそのまま 1 回だけ差し込む。"""

    def test_reminder_is_the_rendering_embedded_once_with_the_runbook_rules(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:diagnosing-bugs", cwd=make_repo(tmp_path / "r", "claude/issue-74"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        expected = rendered_reminder(74)
        rules = read_section(RUNBOOK, "hook が差し込む最低限").strip()
        assert rules and rules in expected
        assert expected in ctx
        # 旧文面が shell 側に足し直されると、同じ句が 2 回出る
        assert ctx.count("PR 作成後の自動レビュー dispatch") == expected.count("PR 作成後の自動レビュー dispatch")
        assert ctx.count("対象 issue: #74") == expected.count("対象 issue: #74")

    def test_no_gh_api_direct_call_note_is_injected(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:diagnosing-bugs", cwd=make_repo(tmp_path / "r", "claude/issue-74"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "PR は bash の gh api" not in ctx

    def test_without_python3_it_is_loud_and_only_points_at_the_procedure(self, tmp_path: Path) -> None:
        bindir = tmp_path / "bin"
        bindir.mkdir()
        for tool in ("bash", "cat", "git", "jq", "dirname"):
            found = shutil.which(tool)
            assert found
            (bindir / tool).symlink_to(found)
        proc = run_seam("mattpocock-skills:diagnosing-bugs", cwd=make_repo(tmp_path / "r", "claude/issue-74"),
                        env_extra={"PATH": str(bindir)})
        assert (proc.returncode, proc.stdout) == (1, "")
        assert "tdd-seam-policy: python3" in proc.stderr
        assert TDD_MANUAL in proc.stderr and MANUAL in proc.stderr
