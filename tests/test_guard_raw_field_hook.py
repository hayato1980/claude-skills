"""hook `guard-ready-push`（PreToolUse、matcher `Bash`）の `gh api` の判定: `-f` / `--raw-field` に `@<パス>` を渡す呼び出しを、実行の前に止める。

hook 本体を stdin の PreToolUse 入力で起動し、終了コード（2 = 止める）・stdout・stderr で固定する。`git push` の判定は test_guard_ready_push_hook.py。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import HOOKS, SHELL_WRAPPINGS

HOOK = HOOKS / "impl" / "guard-ready-push.sh"
COMMENTS = "gh api repos/acme/widgets/issues/72/comments"


def run_hook(command: str, cwd: Path, *, bash: str = "bash",
             env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}
    return subprocess.run([bash, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, check=False,
                          env=env, timeout=60)


@pytest.mark.parametrize("flag", ["-f", "--raw-field"])
def test_a_raw_field_naming_a_file_is_blocked_with_the_field_flag_to_use(tmp_path: Path, flag: str) -> None:
    proc = run_hook(f"{COMMENTS} {flag} body=@note.md", tmp_path)
    assert (proc.returncode, proc.stdout) == (2, ""), proc.stderr
    assert "-F body=@note.md" in proc.stderr
    assert "--input" in proc.stderr  # `@` で始まる文字列そのものを送るときの道


@pytest.mark.parametrize(
    "args",
    ["--raw-field=body=@note.md", "-fbody=@note.md", "-f=body=@note.md", "-if body=@note.md", "-ifbody=@note.md",
     "-f 'body=@note.md'", '-f body="@note.md"', "-f body=@/tmp/note.md", "-f body=@-", '-f body="@$BODY_FILE"',
     "-f title=memo -f body=@note.md", "-F title=@note.md -f body=@note.md", "-q .html_url -f body=@note.md",
     # 1 語だけのメンションは、ファイルの指定と見分けずに止める
     "-f body=@octocat",
     # 置換の中の空白は、値の空白ではない
     'body=ok -f body=@"$(ls -t /tmp/*.md | head -1)"', "-f body=@$(cat $(ls | head -1))", '-f body="@`ls -t | head -1`"'],
)
def test_the_forms_of_a_raw_field_naming_a_file_are_blocked(tmp_path: Path, args: str) -> None:
    proc = run_hook(f"{COMMENTS} {args}", tmp_path)
    assert proc.returncode == 2, proc.stderr


@pytest.mark.parametrize(
    "args",
    ['-f body="@octocat 確認してください"', '-f body="@octocat\u3000確認してください"', '-f body="@octocat\n\n確認してください"',
     '-f body="確認してください @octocat"', "-f body=@", '-f body="$(cat note.md)"', '-f body="@octocat $(date)"',
     # 日本語は空白なしで文が続くので、全角の句読点がある値は本文
     '-f body="@octocat、確認してください"', '-f body="@octocatさん直しました。"', '-f body="@octocat！"', '-f body="@octocat？"'],
)
def test_a_raw_field_whose_value_is_text_passes(tmp_path: Path, args: str) -> None:
    proc = run_hook(f"{COMMENTS} {args}", tmp_path)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("args", ["-F body=@note.md", "--field body=@note.md", "--field=body=@note.md", "-Fbody=@note.md",
                                  "--input @note.md", "-q -f body=@note.md", "-H '-f body=@note.md'", "-f body=note@example.com"])
def test_an_option_that_reads_the_file_or_is_not_a_raw_field_passes(tmp_path: Path, args: str) -> None:
    proc = run_hook(f"{COMMENTS} {args}", tmp_path)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("wrapping", SHELL_WRAPPINGS)
def test_a_wrapped_call_is_blocked(tmp_path: Path, wrapping: str) -> None:
    proc = run_hook(wrapping.format(f"{COMMENTS} -f body=@note.md"), tmp_path)
    assert proc.returncode == 2, proc.stderr


@pytest.mark.parametrize(
    "command",
    [f"{COMMENTS} \\\n  -f body=@note.md", f"{COMMENTS} -F body=@a.md && {COMMENTS} -f body=@b.md",
     f"body=$({COMMENTS} -f body=@note.md --jq .id)", f"{COMMENTS} -f body=@note.md; echo 'oops"],
)
def test_a_call_inside_a_longer_command_is_blocked(tmp_path: Path, command: str) -> None:
    proc = run_hook(command, tmp_path)
    assert proc.returncode == 2, proc.stderr


@pytest.mark.parametrize(
    "command",
    ["curl -f body=@note.md https://api.example.com/gh", "gh issue create -f body=@note.md", "gh release upload -f api=@x",
     f"echo '{COMMENTS} -f body=@note.md'", f"cat <<'EOF' > memo.md\n{COMMENTS} -f body=@note.md\nEOF",
     f'git commit -m "docs: {COMMENTS} -f body=@note.md を止める"', f"# {COMMENTS} -f body=@note.md\ntrue"],
)
def test_a_command_other_than_gh_api_is_not_affected(tmp_path: Path, command: str) -> None:
    proc = run_hook(command, tmp_path)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("command", [f"echo 'oops && {COMMENTS} -f body=@note.md",
                                     f'x="$({COMMENTS} -f body=@note.md'])
def test_a_command_that_cannot_be_read_does_not_block_and_says_so(tmp_path: Path, command: str) -> None:
    proc = run_hook(command, tmp_path)
    assert (proc.returncode, proc.stdout) == (1, ""), proc.stderr  # exit 1 は止めない（non-blocking）
    assert "guard-ready-push: gh api の引数を確かめられませんでした" in proc.stderr


def test_without_python3_the_call_is_not_blocked_and_it_says_so(tmp_path: Path) -> None:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("bash", "cat", "dirname"):
        found = shutil.which(tool)
        assert found
        (bindir / tool).symlink_to(found)
    proc = run_hook(f"{COMMENTS} -f body=@note.md", tmp_path, bash=str(bindir / "bash"), env={"PATH": str(bindir)})
    assert (proc.returncode, proc.stdout) == (1, ""), proc.stderr
    assert "guard-ready-push: gh api の引数を確かめられませんでした (python3 が見つかりません)" in proc.stderr
