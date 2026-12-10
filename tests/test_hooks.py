"""プラグインの hook 3 本と hooks.json の検証。

- pr-review-dispatch.sh: 作成した PR の head が claude/issue-<N> のときだけ、PR 作成直後にレビュー払い出しを促す。
- tdd-seam-policy.sh: claude/issue-<N> で mattpocock-skills:tdd を発動したときだけ、シームを記録して進む手順へ導く。
- deny-mattpocock-implement.sh: 対象リポの docs/agents/dev-workflow.md で有効にしたときだけ /implement を止める。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import HOOKS, PLUGIN

DISPATCH_HOOK = HOOKS / "impl" / "pr-review-dispatch.sh"
DENY_HOOK = HOOKS / "impl" / "deny-mattpocock-implement.sh"


def run_hook(hook: Path, payload: dict[str, object], *, env_path: str | None = None,
             stdin_override: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, **({"PATH": env_path} if env_path is not None else {})}
    return subprocess.run(["bash", str(hook)], input=stdin_override if stdin_override is not None else json.dumps(payload),
                          capture_output=True, text=True, check=False, env=env)


def run_dispatch(head: str | None, *, env_path: str | None = None, stdin_override: str | None = None,
                 tool_response: object | None = None) -> subprocess.CompletedProcess[str]:
    tool_input: dict[str, object] = {"owner": "o", "repo": "r", "title": "t", "base": "main"}
    if head is not None:
        tool_input["head"] = head
    payload: dict[str, object] = {"hook_event_name": "PostToolUse", "tool_name": "mcp__github__create_pull_request",
                                  "tool_input": tool_input}
    if tool_response is not None:
        payload["tool_response"] = tool_response
    return run_hook(DISPATCH_HOOK, payload, env_path=env_path, stdin_override=stdin_override)


class TestPrReviewDispatch:
    """判定は prompt ではなく、作成した PR の head ブランチ（claude/issue-<N>）で行う。"""

    def test_issue_branch_gets_the_dispatch_reminder(self) -> None:
        proc = run_dispatch("claude/issue-1429")
        assert proc.returncode == 0
        out = json.loads(proc.stdout)["hookSpecificOutput"]
        assert out["hookEventName"] == "PostToolUse"
        ctx = out["additionalContext"]
        assert "PR 作成後の自動レビュー払い出し" in ctx
        assert "create-ccw-session" in ctx
        assert "#1429" in ctx and "claude/issue-1429" in ctx
        assert "/code-review は回さない" in ctx

    def test_reminder_points_at_the_child_only_file(self) -> None:
        # #96: 子だけが読む手順は SKILL.md から分けてある。差し込み文はそのファイルの実在する絶対パスを指す。
        ctx = json.loads(run_dispatch("claude/issue-7").stdout)["hookSpecificOutput"]["additionalContext"]
        path = HOOKS.parent / "skills" / "create-ccw-session" / "child-review-dispatch.md"
        assert str(path) in ctx
        assert path.is_file()

    def test_reminder_pins_the_fixer_side_wording(self) -> None:
        # #32: 最初の返信の前に runbook の修正側の手順を読む。要点 3 つは本文にも書く。
        ctx = json.loads(run_dispatch("claude/issue-7").stdout)["hookSpecificOutput"]["additionalContext"]
        assert "最初のスレッド返信・push・ポークより前に" in ctx
        assert "修正側の手順" in ctx and "ラウンドの閉じ方" in ctx
        assert "[修正]" in ctx
        assert "resolve しない" in ctx
        assert "相手を引く" in ctx and "ポーク" in ctx and "自己チェックイン" in ctx and "購読" in ctx

    def test_reminder_hands_the_lookup_to_the_counterpart_script(self) -> None:
        # 判断 0008: 相手引きの規則はスクリプトの 1 か所だけ。hook はその呼び方と、結果ごとの動作だけを渡す。
        ctx = json.loads(run_dispatch("claude/issue-7").stdout)["hookSpecificOutput"]["additionalContext"]
        assert f"scripts/ci/session_closeout.sh --plugin-root {PLUGIN} counterpart --want reviewer --issue 7" in ctx
        assert "found なら" in ctx and "払い出さない" in ctx
        assert "none なら" in ctx and "create_session" in ctx
        assert "ambiguous" in ctx and "人へ渡す" in ctx
        assert "tags に issue-7 を含み" not in ctx  # 規則の写しは残さない

    def test_reminder_says_to_stop_and_tell_the_owner_when_create_session_is_blocked(self) -> None:
        # #125: auto モードの分類器が create_session を拒否（automode-blocked）したら、迂回せず止まり、オーナーへ伝えて待つ。
        ctx = json.loads(run_dispatch("claude/issue-7").stdout)["hookSpecificOutput"]["additionalContext"]
        assert "automode-blocked" in ctx
        assert "迂回せず" in ctx
        assert "mcp__claude-code-remote__create_session" in ctx
        assert "オーナーに伝えて待つ" in ctx

    def test_reminder_does_not_pin_a_list_sessions_limit(self) -> None:
        # #98: 件数の正本はスクリプト（runbook 手順 1）。hook が 100 件を指示すると、1 回約 2.6 万字が PR のたびに文脈へ入る。
        ctx = json.loads(run_dispatch("claude/issue-7").stdout)["hookSpecificOutput"]["additionalContext"]
        assert "limit=100" not in ctx
        assert "runbook" in ctx and "手順 1" in ctx

    def test_reminder_tells_to_run_the_call_lines_and_rerun_with_the_cursor(self) -> None:
        # #148: 結果・--since・払い出した子はスクリプトが記録と自分の get_session から読む。呼び手は call 行を呼んで rerun 行で再実行する。
        ctx = json.loads(run_dispatch("claude/issue-7").stdout)["hookSpecificOutput"]["additionalContext"]
        assert "counterpart --want reviewer --issue 7" in ctx
        assert "call 行" in ctx and "rerun 行" in ctx
        assert "--since <このセッションの created_at>" not in ctx

    def test_head_is_read_from_tool_response_when_tool_input_has_none(self) -> None:
        resp = {"head": {"ref": "claude/issue-88"}}
        proc = run_dispatch(None, tool_response=resp)
        assert "claude/issue-88" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_head_is_read_from_stringified_tool_response(self) -> None:
        resp = json.dumps({"head": {"ref": "claude/issue-89"}})
        proc = run_dispatch(None, tool_response=resp)
        assert "claude/issue-89" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_head_is_read_from_content_block_array(self) -> None:
        resp = [{"type": "text", "text": json.dumps({"head": {"ref": "claude/issue-90"}})}]
        proc = run_dispatch(None, tool_response=resp)
        assert "claude/issue-90" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_head_is_read_from_mcp_content_object(self) -> None:
        # MCP ツールの結果の典型形: {"content":[{"type":"text","text":"<PR の JSON>"}]}
        resp = {"content": [{"type": "text", "text": json.dumps({"head": {"ref": "claude/issue-91"}})}]}
        proc = run_dispatch(None, tool_response=resp)
        assert "claude/issue-91" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    @pytest.mark.parametrize(
        "head",
        [
            "claude/happy-fox-1a2b3c",
            "claude/issue-",
            "claude/issue-12-extra",
            "feature/claude/issue-12",
            "main",
            "",
        ],
    )
    def test_other_heads_get_nothing(self, head: str) -> None:
        proc = run_dispatch(head)
        assert (proc.returncode, proc.stdout.strip()) == (0, "")

    def test_no_head_anywhere_gets_nothing(self) -> None:
        proc = run_dispatch(None)
        assert (proc.returncode, proc.stdout.strip()) == (0, "")

    @pytest.mark.parametrize("stdin_override", ["", "not json", "[]"])
    def test_unreadable_input_is_fail_soft(self, stdin_override: str) -> None:
        proc = run_dispatch(None, stdin_override=stdin_override)
        assert (proc.returncode, proc.stdout.strip()) == (0, "")

    def test_no_head_anywhere_says_so_on_stderr(self) -> None:
        proc = run_dispatch(None, tool_response={"id": 1, "url": "u"})
        assert (proc.returncode, proc.stdout.strip()) == (0, "")
        assert "head" in proc.stderr

    def test_owner_prefixed_head_is_matched(self) -> None:
        proc = run_dispatch("hayato1980:claude/issue-90")
        assert "claude/issue-90" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_missing_jq_is_loud_not_silent(self, tmp_path: Path) -> None:
        # jq が無いのに黙って成功すると、この hook が防ぎたい「レビューが払い出されないまま止まる」が起きる。
        bindir = tmp_path / "bin"
        bindir.mkdir()
        for tool in ("bash", "cat", "dirname"):
            found = shutil.which(tool)
            assert found
            (bindir / tool).symlink_to(found)
        proc = run_dispatch("claude/issue-1", env_path=str(bindir))
        assert proc.returncode == 1
        assert "jq" in proc.stderr
        assert proc.stdout.strip() == ""


def run_dispatch_bash(command: str, *, tool_response: object | None = None,
                      cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    payload: dict[str, object] = {"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                  "tool_input": {"command": command}}
    if tool_response is not None:
        payload["tool_response"] = tool_response
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return run_hook(DISPATCH_HOOK, payload)


def dispatch_context(proc: subprocess.CompletedProcess[str]) -> str:
    assert proc.returncode == 0
    return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]


class TestPrReviewDispatchViaGhApi:
    """#74: GitHub MCP が使えない環境では PR を gh api で作る。Bash の PostToolUse でも同じ差し込みを出す。"""

    def test_gh_api_post_with_head_field_gets_the_dispatch_reminder(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f title=t -f head=claude/issue-74 -f base=main"
        ctx = dispatch_context(run_dispatch_bash(cmd))
        assert "PR 作成後の自動レビュー払い出し" in ctx
        assert "#74" in ctx and "claude/issue-74" in ctx


    @pytest.mark.parametrize(
        "cmd",
        [
            "gh api repos/o/r/pulls -F head=claude/issue-74 -f title=t",
            "gh api repos/o/r/pulls --field head=claude/issue-74",
            "gh api repos/o/r/pulls --raw-field head=claude/issue-74",
            "gh api repos/o/r/pulls --method POST -f head=claude/issue-74",
            "gh api -X POST repos/o/r/pulls -f 'head=claude/issue-74'",
            'gh api repos/o/r/pulls -f head="claude/issue-74" -f base=main',
            "gh api repos/o/r/pulls -f head=hayato1980:claude/issue-74",
            "cd /x && gh api repos/o/r/pulls -f head=claude/issue-74 --jq .html_url",
            "GH_TOKEN=x gh api repos/o/r/pulls -f head=claude/issue-74",
            "GH_TOKEN=x FOO=\"a\" gh api repos/o/r/pulls -f head=claude/issue-74",
            'gh api repos/o/r/pulls -f head=claude/issue-74 -f body="use -X GET"',
            "gh api repos/o/r/pulls -f body='see -X GET' -f head=claude/issue-74",
        ],
    )
    def test_gh_api_spellings_are_read(self, cmd: str) -> None:
        assert "claude/issue-74" in dispatch_context(run_dispatch_bash(cmd))

    def test_head_is_read_from_input_file(self, tmp_path: Path) -> None:
        (tmp_path / "pr.json").write_text(json.dumps({"title": "t", "head": "claude/issue-75", "base": "main"}))
        proc = run_dispatch_bash("gh api repos/o/r/pulls --input pr.json", cwd=tmp_path)
        assert "claude/issue-75" in dispatch_context(proc)

    def test_head_is_read_from_the_created_pr_output(self) -> None:
        # head をコマンドから読めなくても（heredoc・変数展開など）、出力の PR の head.ref で拾う。
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-76"}})
        proc = run_dispatch_bash("gh api repos/o/r/pulls -X POST --input - <<< \"$BODY\"",
                                 tool_response={"stdout": pr, "stderr": ""})
        assert "claude/issue-76" in dispatch_context(proc)

    def test_head_given_as_a_shell_variable_is_read_from_the_created_pr_output(self) -> None:
        # head="$BR" の $BR は変数の名前であってブランチ名ではない。コマンドからは読めない扱いにして応答へ落とす。
        pr = json.dumps({"number": 9, "head": {"ref": "claude/issue-5"}})
        cmd = 'BR=claude/issue-5; gh api repos/o/r/pulls -f title=t -f head="$BR" -f base=main'
        proc = run_dispatch_bash(cmd, tool_response={"stdout": pr, "stderr": ""})
        assert "claude/issue-5" in dispatch_context(proc)

    def test_head_is_read_from_a_heredoc_body_even_when_output_is_filtered(self) -> None:
        cmd = ('gh api -X POST repos/o/r/pulls --input - --jq .html_url <<EOF\n'
               '{"title":"t","head":"claude/issue-74","base":"main","body":"use -X GET"}\nEOF')
        proc = run_dispatch_bash(cmd, tool_response={"stdout": "https://github.com/o/r/pull/9"})
        assert "claude/issue-74" in dispatch_context(proc)

    @pytest.mark.parametrize(
        "cmd",
        [
            "echo hi && gh api repos/o/r/pulls --input pr.json",
            "git push x\ngh api repos/o/r/pulls --input pr.json",
            "git push x\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "gh api repos/o/r/pulls -q '.[].number'\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "jq . <<<foo\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\nmsg\nEOF\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\nmsg\nEOF\ngit push x\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\nmsg\nEOF\ngh api repos/o/r/pulls --input pr.json",
        ],
    )
    def test_gh_api_after_a_newline_or_an_earlier_heredoc_is_a_pr_creation(self, cmd: str, tmp_path: Path) -> None:
        # #116: 改行区切り・先行する heredoc の後ろでも PR 作成と見なす。
        (tmp_path / "pr.json").write_text(json.dumps({"head": "claude/issue-116"}))
        assert "claude/issue-116" in dispatch_context(run_dispatch_bash(cmd, cwd=tmp_path))

    @pytest.mark.parametrize(
        "cmd",
        [
            "git commit -F - <<'EOF'\nsee -f head=claude/issue-9\nEOF\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\n{\"head\": \"claude/issue-9\"}\nEOF\n"
            "gh api -X POST repos/o/r/pulls --input - <<EOF\n{\"head\": \"claude/issue-116\"}\nEOF",
        ],
    )
    def test_head_is_not_read_from_an_earlier_heredoc(self, cmd: str) -> None:
        ctx = dispatch_context(run_dispatch_bash(cmd))
        assert "claude/issue-116" in ctx and "claude/issue-9" not in ctx

    @pytest.mark.parametrize(
        "cmd",
        [
            "git push x\ngh api repos/o/r/pulls -X GET -f head=claude/issue-116",
            "git push x\ngh api repos/o/r/pulls/5",
            "git commit -F - <<'EOF'\nmsg\nEOF\ngh api repos/o/r/pulls",
            "git commit -F - <<'EOF'\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116\nEOF",
            "cat <<'EOF'\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116\nEOF\nls",
        ],
    )
    def test_newline_forms_that_are_not_a_pr_creation_get_nothing(self, cmd: str) -> None:
        proc = run_dispatch_bash(cmd)
        assert (proc.returncode, proc.stdout.strip()) == (0, "")

    @pytest.mark.parametrize(
        "cmd",
        [
            "ls -la",
            "git push -u origin claude/issue-74",
            "gh api repos/o/r/pulls/5",
            "gh api repos/o/r/pulls -X GET -f head=claude/issue-74",
            "gh api repos/o/r/pulls/5/comments -f body=x -f head=claude/issue-74",
            "gh api repos/o/r/issues -f head=claude/issue-74",
            "echo gh api repos/o/r/pulls -f head=claude/issue-74",
            "gh api repos/o/r/pulls -f head=claude/happy-fox-1a2b3c",
            "gh api repos/o/r/pulls -f head=claude/issue-74-retry",
        ],
    )
    def test_everything_else_gets_nothing_and_stays_quiet(self, cmd: str) -> None:
        proc = run_dispatch_bash(cmd)
        assert (proc.returncode, proc.stdout.strip(), proc.stderr.strip()) == (0, "", "")

    @pytest.mark.parametrize(
        "response",
        [
            {"stdout": json.dumps({"message": "Validation Failed", "errors": [], "status": "422"})},
            {"stdout": "", "stderr": "gh: Validation Failed (HTTP 422)"},
            {"stdout": json.dumps({"message": "Not Found", "status": "404"}), "stderr": "gh: Not Found (HTTP 404)"},
        ],
    )
    def test_a_failed_pr_creation_gets_nothing_even_when_head_is_in_the_command(self, response: object) -> None:
        proc = run_dispatch_bash("gh api repos/o/r/pulls -X POST -f head=claude/issue-74", tool_response=response)
        assert (proc.returncode, proc.stdout.strip(), proc.stderr.strip()) == (0, "", "")

    def test_a_pr_creation_without_readable_head_says_so_on_stderr(self) -> None:
        proc = run_dispatch_bash("gh api repos/o/r/pulls -X POST --input -", tool_response={"stdout": "{}"})
        assert (proc.returncode, proc.stdout.strip()) == (0, "")
        assert "head" in proc.stderr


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
        post = {entry["matcher"]: entry["hooks"][0]["command"] for entry in cfg["PostToolUse"]}
        assert submit == "${CLAUDE_PLUGIN_ROOT}/hooks/deny-mattpocock-implement.sh"
        assert post == {
            "mcp__github__create_pull_request": "${CLAUDE_PLUGIN_ROOT}/hooks/pr-review-dispatch.sh",
            "Bash": "${CLAUDE_PLUGIN_ROOT}/hooks/pr-review-dispatch.sh",
            "Skill": "${CLAUDE_PLUGIN_ROOT}/hooks/tdd-seam-policy.sh",
        }

    def test_registered_scripts_exist_and_are_executable(self) -> None:
        for name in ("deny-mattpocock-implement.sh", "pr-review-dispatch.sh", "tdd-seam-policy.sh", "update-plugins.sh"):
            assert os.access(HOOKS / name, os.X_OK), name
            assert os.access(HOOKS / "impl" / name, os.X_OK), name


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
        assert "払い出された tdd のシーム" in ctx

    def test_paths_in_the_policy_point_at_real_plugin_files(self, tmp_path: Path) -> None:
        # 修正側が読む先（child-tdd-seam.md・standards.md）は、プラグインの実ファイルの絶対パスで渡す。
        root = HOOKS.parent
        proc = run_seam("mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", "claude/issue-1"),
                        env_extra={"CLAUDE_PLUGIN_ROOT": str(root)})
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        for rel in ("skills/create-ccw-session/child-tdd-seam.md", "skills/create-ccw-session/child-review-dispatch.md",
                    "skills/review-dialogue/standards.md"):
            path = root / rel
            assert str(path) in ctx
            assert path.is_file()

    def test_leading_slash_in_skill_name_is_accepted(self, tmp_path: Path) -> None:
        proc = run_seam("/mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", "claude/issue-3"))
        assert "claude/issue-3" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]

    @pytest.mark.parametrize("skill", ["tdd", "other:tdd", None])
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
    """#74 の保険: hooks.json の新しい登録が効く前でも、既存の Skill 登録の本体から払い出しを思い出させる。"""

    @pytest.mark.parametrize("skill", ["mattpocock-skills:tdd", "mattpocock-skills:diagnosing-bugs", "mattpocock-skills:prototype"])
    def test_flows_on_an_issue_branch_are_reminded_of_the_review_dispatch(self, tmp_path: Path, skill: str) -> None:
        proc = run_seam(skill, cwd=make_repo(tmp_path / "r", "claude/issue-74"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "PR 作成後の自動レビュー払い出し" in ctx
        assert "claude/issue-74" in ctx

    @pytest.mark.parametrize(
        "skill",
        ["dev-workflow:review-dialogue", "dev-workflow:issue-inventory", "mattpocock-skills:code-review",
         "mattpocock-skills:grilling", "mattpocock-skills:pr"],
    )
    def test_flows_that_do_not_create_a_pr_get_nothing(self, tmp_path: Path, skill: str | None) -> None:
        proc = run_seam(skill, cwd=make_repo(tmp_path / "r", "claude/issue-74"))
        assert proc.returncode == 0 and proc.stdout == ""

    def test_other_flows_on_a_direct_branch_get_nothing(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:diagnosing-bugs", cwd=make_repo(tmp_path / "r", "claude/brave-otter-x1y2z3"))
        assert proc.returncode == 0 and proc.stdout == ""

    def test_tdd_keeps_the_seam_policy_and_also_gets_the_reminder(self, tmp_path: Path) -> None:
        proc = run_seam("mattpocock-skills:tdd", cwd=make_repo(tmp_path / "r", "claude/issue-74"))
        ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "払い出された tdd のシーム" in ctx and "PR 作成後の自動レビュー払い出し" in ctx
