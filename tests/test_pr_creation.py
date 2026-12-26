"""pr_creation の純粋関数（detect / issue_of / render）。subprocess を使わず、PostToolUse の入力に当たる引数だけで確かめる。"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

import pytest

from pathlib import Path

from conftest import PLUGIN, SHELL_WRAPPINGS

from pr_creation import PrCreation, detect, issue_of, render
from session_closeout.judge import IssueState, PullSummary
from stub_github import StubGitHub, pull_of

CWD = "/work"


def bash(command: str, response: object | None = None, *, files: dict[str, str] | None = None) -> PrCreation | None:
    files = files or {}
    return detect("Bash", {"command": command}, response, cwd=CWD, read_file=lambda p: files.get(p))


def mcp(head: str | None, response: object | None = None) -> PrCreation | None:
    tool_input: dict[str, Any] = {"owner": "o", "repo": "r", "title": "t", "base": "main"}
    if head is not None:
        tool_input["head"] = head
    return detect("mcp__github__create_pull_request", tool_input, response, cwd=CWD, read_file=lambda p: None)


def head_of(result: PrCreation | None) -> str | None:
    assert result is not None
    return result.head


class TestMcpCreate:
    def test_head_comes_from_the_tool_input(self) -> None:
        assert mcp("claude/issue-1429") == PrCreation(head="claude/issue-1429", repo="o/r")

    @pytest.mark.parametrize(
        "response",
        [
            {"head": {"ref": "claude/issue-88"}},
            json.dumps({"head": {"ref": "claude/issue-88"}}),
            [{"type": "text", "text": json.dumps({"head": {"ref": "claude/issue-88"}})}],
            {"content": [{"type": "text", "text": json.dumps({"head": {"ref": "claude/issue-88"}})}]},
        ],
    )
    def test_head_comes_from_the_response_when_the_input_has_none(self, response: object) -> None:
        assert head_of(mcp(None, response)) == "claude/issue-88"

    @pytest.mark.parametrize("response", [None, {"id": 1, "url": "u"}, "not json", []])
    def test_a_creation_without_a_readable_head_is_still_a_creation(self, response: object) -> None:
        assert mcp(None, response) == PrCreation(head=None, repo="o/r")

    def test_other_tools_are_not_creations(self) -> None:
        assert detect("Read", {"file_path": "x"}, None, cwd=CWD, read_file=lambda p: None) is None


class TestGhApiSpellings:
    @pytest.mark.parametrize(
        "cmd",
        [
            "gh api repos/o/r/pulls -X POST -f title=t -f head=claude/issue-74 -f base=main",
            "gh api repos/o/r/pulls -F head=claude/issue-74 -f title=t",
            "gh api repos/o/r/pulls --field head=claude/issue-74",
            "gh api repos/o/r/pulls --raw-field head=claude/issue-74",
            "gh api repos/o/r/pulls --method POST -f head=claude/issue-74",
            "gh api repos/o/r/pulls --method=post -f head=claude/issue-74",
            "gh api -X POST repos/o/r/pulls -f 'head=claude/issue-74'",
            'gh api repos/o/r/pulls -f head="claude/issue-74" -f base=main',
            "cd /x && gh api repos/o/r/pulls -f head=claude/issue-74 --jq .html_url",
            "GH_TOKEN=x gh api repos/o/r/pulls -f head=claude/issue-74",
            "GH_TOKEN=x FOO=\"a\" gh api repos/o/r/pulls -f head=claude/issue-74",
            'gh api repos/o/r/pulls -f head=claude/issue-74 -f body="use -X GET"',
            "gh api repos/o/r/pulls -f body='see -X GET' -f head=claude/issue-74",
            "(gh api repos/o/r/pulls -f head=claude/issue-74)",
            "gh api repos/o/r/pulls -f head=claude/issue-74 2>&1 | tail -1",
            "gh api repos/o/r/pulls -fhead=claude/issue-74 -ftitle=x",
            "gh api repos/o/r/pulls -Fhead=claude/issue-74",
            "gh api repos/o/r/pulls -XPOST -if head=claude/issue-74",
        ],
    )
    def test_the_head_is_read(self, cmd: str) -> None:
        assert head_of(bash(cmd)) == "claude/issue-74"

    def test_the_title_is_read_from_a_field_with_an_attached_value(self) -> None:
        result = bash("gh api repos/o/r/pulls -fhead=claude/issue-74 '-ftitle=[WIP] x'")
        assert result == PrCreation(head="claude/issue-74", wip=True, repo="o/r")

    def test_an_owner_prefix_is_kept_for_issue_of_to_strip(self) -> None:
        assert head_of(bash("gh api repos/o/r/pulls -f head=hayato1980:claude/issue-74")) == "hayato1980:claude/issue-74"

    def test_a_line_continuation_joins_the_lines(self) -> None:
        cmd = "gh api repos/o/r/pulls \\\n  -X POST \\\n  -f head=claude/issue-3"
        assert head_of(bash(cmd)) == "claude/issue-3"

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
            "gh api repos/o/r/pulls",
            "gh api repos/o/r/pulls -q '.[].number'",
            "gh api repos/o/r/pulls -f body='x' -X GET",
            "gh api repos/o/r/pulls -XGET -fhead=claude/issue-74",
        ],
    )
    def test_everything_else_is_not_a_creation(self, cmd: str) -> None:
        assert bash(cmd) is None

    def test_a_flag_in_a_quoted_value_does_not_make_a_get_a_creation(self) -> None:
        assert bash('gh api repos/o/r/pulls --jq "-f x"') is None


class TestCommandStructure:
    @pytest.mark.parametrize(
        "cmd",
        [
            "git push x\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "gh api repos/o/r/pulls -q '.[].number'\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "jq . <<<foo\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\nmsg\nEOF\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\nmsg\nEOF\ngit push x\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<-EOF\n\tmsg\n\tEOF\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<\"EOF\"\nmsg\nEOF\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
        ],
    )
    def test_a_creation_after_a_newline_or_an_earlier_heredoc(self, cmd: str) -> None:
        assert head_of(bash(cmd)) == "claude/issue-116"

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
    def test_a_gh_api_inside_a_heredoc_body_or_a_get_is_not_a_creation(self, cmd: str) -> None:
        assert bash(cmd) is None

    def test_a_get_followed_by_a_creation_on_a_later_line_is_a_creation(self) -> None:
        cmd = "gh api repos/o/r/pulls\ngh api repos/o/r/pulls -X POST -f head=claude/issue-5"
        assert head_of(bash(cmd)) == "claude/issue-5"

    def test_an_unclosed_quote_is_not_a_creation_by_the_command_alone(self) -> None:
        assert bash("gh api repos/o/r/pulls -X POST -f title='oops -f head=claude/issue-9") is None

    def test_an_unclosed_quote_falls_back_to_the_response(self) -> None:
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-76"}})
        cmd = "gh api repos/o/r/pulls -X POST -f title='oops"
        assert head_of(bash(cmd, {"stdout": pr, "stderr": ""})) == "claude/issue-76"


class TestWrappedCall:
    @pytest.mark.parametrize("wrapping", SHELL_WRAPPINGS)
    def test_a_wrapped_creation_is_detected(self, wrapping: str) -> None:
        cmd = wrapping.format("gh api repos/o/r/pulls -X POST -f head=claude/issue-672 --jq .html_url")
        assert head_of(bash(cmd, {"stdout": "https://github.com/o/r/pull/9"})) == "claude/issue-672"

    def test_a_call_written_in_a_heredoc_body_inside_a_substitution_is_not_a_creation(self) -> None:
        cmd = """git commit -m "$(cat <<'EOF'\ngh api repos/o/r/pulls -f head=claude/issue-9\nEOF\n)\""""
        assert bash(cmd) is None

    def test_a_heredoc_piped_into_the_call_gives_the_head(self) -> None:
        cmd = """cat <<'EOF' | gh api repos/o/r/pulls --input -\n{"head": "claude/issue-672"}\nEOF"""
        assert head_of(bash(cmd)) == "claude/issue-672"

    @pytest.mark.parametrize(
        "rest",
        [
            '[ "$existing" = 0 ] && curl -sS -X POST https://api.github.com/repos/o/r/pulls -d @b.json',
            "python3 - <<'PY'\nsubprocess.run(['gh', 'api', 'repos/o/r/pulls', '--input', 'b.json'])\nPY",
        ],
        ids=["curl", "python"],
    )
    def test_a_check_before_a_creation_the_command_line_cannot_be_read_from_does_not_hide_it(self, rest: str) -> None:
        cmd = 'existing="$(gh api "repos/o/r/pulls?head=o:claude/issue-5&state=open" --jq length)"\n' + rest
        pr = json.dumps({"number": 9, "html_url": "u", "head": {"ref": "claude/issue-5"}})
        assert bash(cmd, {"stdout": pr}) == PrCreation(head="claude/issue-5", repo="o/r", number=9)

    @pytest.mark.parametrize("delimiter", ["PR-BODY", "'PR-BODY'", '"PR BODY"', "\\PR.1"])
    def test_a_heredoc_delimiter_with_punctuation_is_read(self, delimiter: str) -> None:
        closing = delimiter.strip("'\"\\")
        mention = f"cat > note.md <<{delimiter}\ngh api repos/o/r/pulls -f head=claude/issue-5\n{closing}"
        assert bash(mention) is None
        create = f'gh api repos/o/r/pulls --input - <<{delimiter}\n{{"head": "claude/issue-5"}}\n{closing}'
        assert head_of(bash(create)) == "claude/issue-5"

    def test_a_heredoc_piped_with_stderr_into_the_call_gives_the_head(self) -> None:
        cmd = """cat <<EOF |& gh api repos/o/r/pulls --input -\n{"head": "claude/issue-5"}\nEOF"""
        assert head_of(bash(cmd)) == "claude/issue-5"

    def test_a_parenthesis_inside_a_parameter_expansion_does_not_open_a_subshell(self) -> None:
        cmd = "t=$(echo ${title%%(*}); gh api repos/o/r/pulls -f head=claude/issue-5"
        assert head_of(bash(cmd)) == "claude/issue-5"


class TestInputFileDirectory:
    FILES = {"/work/pr.json": json.dumps({"head": "claude/issue-1"}), "/work/sub/pr.json": json.dumps({"head": "claude/issue-2"})}

    @pytest.mark.parametrize(
        "cmd, head",
        [
            ("cd sub && gh api repos/o/r/pulls --input pr.json", "claude/issue-2"),
            ("(cd sub); gh api repos/o/r/pulls --input pr.json", "claude/issue-1"),
            ('x="$(cd sub && pwd)"; gh api repos/o/r/pulls --input pr.json', "claude/issue-1"),
            ("cd sub | cat; gh api repos/o/r/pulls --input pr.json", "claude/issue-1"),
            ("true | cd sub; gh api repos/o/r/pulls --input pr.json", "claude/issue-1"),
            ("cd sub & gh api repos/o/r/pulls --input pr.json", "claude/issue-1"),
        ],
    )
    def test_a_relative_input_file_is_read_from_the_directory_the_call_runs_in(self, cmd: str, head: str) -> None:
        assert head_of(bash(cmd, files=self.FILES)) == head

    def test_an_unknown_directory_leaves_the_head_to_the_response(self) -> None:
        cmd = 'cd "$DIR" && gh api repos/o/r/pulls --input pr.json'
        assert bash(cmd, files=self.FILES) == PrCreation(head=None, repo="o/r")
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-76"}})
        assert head_of(bash(cmd, {"stdout": pr}, files=self.FILES)) == "claude/issue-76"


class TestHeadSources:
    def test_head_is_read_from_the_input_file_relative_to_cwd(self) -> None:
        files = {"/work/pr.json": json.dumps({"title": "t", "head": "claude/issue-75"})}
        assert head_of(bash("gh api repos/o/r/pulls --input pr.json", files=files)) == "claude/issue-75"

    def test_head_is_read_from_an_absolute_input_file(self) -> None:
        files = {"/x/pr.json": json.dumps({"head": "claude/issue-75"})}
        assert head_of(bash("gh api repos/o/r/pulls --input=/x/pr.json", files=files)) == "claude/issue-75"

    def test_an_unreadable_input_file_falls_back_to_the_response(self) -> None:
        assert bash("gh api repos/o/r/pulls --input missing.json") == PrCreation(head=None, repo="o/r")

    @pytest.mark.parametrize(
        "cmd",
        [
            "gh api repos/o/r/pulls -X POST --input - <<< \"$BODY\"",
            'BR=claude/issue-5; gh api repos/o/r/pulls -f title=t -f head="$BR" -f base=main',
            "gh api repos/o/r/pulls -f head=`git branch --show-current`",
            "gh api repos/o/r/pulls -f head=${BR}",
        ],
    )
    def test_a_head_the_command_cannot_give_is_read_from_the_created_pr(self, cmd: str) -> None:
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-76"}})
        assert head_of(bash(cmd, {"stdout": pr, "stderr": ""})) == "claude/issue-76"

    @pytest.mark.parametrize("head", ["$BR", "${BR}", "`git branch --show-current`", "claude/issue-$N"])
    def test_a_variable_head_in_a_heredoc_body_is_unreadable(self, head: str) -> None:
        cmd = f'gh api repos/o/r/pulls --input - <<EOF\n{{"head": "{head}"}}\nEOF'
        assert bash(cmd) == PrCreation(head=None, repo="o/r")
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-76"}})
        assert head_of(bash(cmd, {"stdout": pr})) == "claude/issue-76"

    def test_a_variable_head_in_the_input_file_is_unreadable(self) -> None:
        files = {"/work/pr.json": json.dumps({"head": "$BR"})}
        assert bash("gh api repos/o/r/pulls --input pr.json", files=files) == PrCreation(head=None, repo="o/r")

    PR_JSON = json.dumps({"number": 5, "head": {"ref": "claude/issue-76"}})

    @pytest.mark.parametrize(
        "cmd",
        [
            "python - <<'EOF2'\nimport subprocess\nsubprocess.run(['gh', 'api', 'repos/o/r/pulls', '-f', 'head=claude/issue-76'])\nEOF2",
            "python3 -c \"import subprocess; subprocess.run(['gh','api','repos/o/r/pulls','-f','head=claude/issue-76'])\"",
            "python - <<'EOF2'\nsubprocess.run(['gh', 'api',\n    'repos/o/r/pulls',\n    '-f', 'head=claude/issue-76'])\nEOF2",
        ],
    )
    def test_a_call_the_command_line_cannot_be_read_from_is_read_when_the_response_is_the_created_pr(self, cmd: str) -> None:
        assert bash(cmd, {"stdout": self.PR_JSON}) == PrCreation(head="claude/issue-76", repo="o/r", number=5)

    @pytest.mark.parametrize(
        "response",
        [
            None,
            {"stdout": ""},
            {"stdout": "https://github.com/o/r/pull/5"},
            {"stdout": "", "stderr": "gh: Validation Failed (HTTP 422)"},
            {"stdout": json.dumps([{"number": 5, "head": {"ref": "claude/issue-9"}}])},
            {"stdout": json.dumps({"number": 5, "url": "u"})},
        ],
    )
    def test_a_call_the_command_line_cannot_be_read_from_is_not_a_creation_unless_the_response_is_the_created_pr(self, response: object) -> None:
        cmd = "python - <<'EOF2'\nsubprocess.run(['gh', 'api', 'repos/o/r/pulls?head=o:claude/issue-9'])\nEOF2"
        assert bash(cmd, response) is None

    ROWS = [{"number": n, "title": "t", "head": f"claude/issue-{n}"} for n in (1, 2)]

    @pytest.mark.parametrize(
        "stdout",
        [
            json.dumps(ROWS, indent=1)[:-20],
            'tests/test_x.py:    cmd = "gh api repos/o/r/pulls"\ntests/test_x.py-    pr = \'{"number": 5, "head": {"ref": "claude/issue-74"}}\'\n',
        ],
        ids=["truncated list", "search result line"],
    )
    def test_output_that_only_contains_a_pr_like_object_is_not_a_creation(self, stdout: str) -> None:
        cmd = "grep -rn 'repos/o/r/pulls' -A2 tests/"
        assert bash(cmd, {"stdout": stdout, "stderr": ""}) is None

    def test_a_created_pr_in_a_wrapper_delivered_as_a_string_is_read(self) -> None:
        cmd = "python - <<'EOF2'\nsubprocess.run(['gh', 'api', 'repos/o/r/pulls'])\nEOF2"
        assert bash(cmd, json.dumps({"stdout": self.PR_JSON})) == PrCreation(head="claude/issue-76", repo="o/r", number=5)

    @pytest.mark.parametrize(
        "cmd",
        [
            "gh api repos/o/r/pulls --jq '.[0]'",
            "gh api 'repos/o/r/pulls?head=o:claude/issue-9' -X GET --jq '.[0]'",
            "x=$(gh api repos/o/r/pulls --jq '.[0]')",
        ],
    )
    def test_a_get_the_command_line_reads_is_not_a_creation_even_when_the_response_is_one_pr(self, cmd: str) -> None:
        assert bash(cmd, {"stdout": self.PR_JSON}) is None

    def test_another_command_that_prints_a_pr_is_not_a_creation(self) -> None:
        cmd = "cat > n.md <<'E'\ngh api repos/o/r/pulls -f head=claude/issue-9\nE\ngh pr view 5 --json number,headRefName"
        assert bash(cmd, {"stdout": json.dumps({"number": 5, "headRefName": "claude/issue-9"})}) is None

    def test_a_heredoc_that_only_mentions_the_call_is_not_a_creation(self) -> None:
        cmd = "git commit -F - <<'EOF'\nfix: gh api repos/o/r/pulls with head=claude/issue-9\nEOF"
        assert bash(cmd, {"stdout": "[main abc] fix\n"}) is None

    def test_a_shell_variable_head_without_a_response_is_unknown(self) -> None:
        assert bash('gh api repos/o/r/pulls -f head="$BR"') == PrCreation(head=None, repo="o/r")

    def test_head_is_read_from_a_heredoc_body(self) -> None:
        cmd = ('gh api -X POST repos/o/r/pulls --input - --jq .html_url <<EOF\n'
               '{"title":"t","head":"claude/issue-74","base":"main","body":"use -X GET"}\nEOF')
        assert head_of(bash(cmd, {"stdout": "https://github.com/o/r/pull/9"})) == "claude/issue-74"

    @pytest.mark.parametrize(
        "cmd",
        [
            "git commit -F - <<'EOF'\nsee -f head=claude/issue-9\nEOF\ngh api repos/o/r/pulls -X POST -f head=claude/issue-116",
            "git commit -F - <<'EOF'\n{\"head\": \"claude/issue-9\"}\nEOF\n"
            "gh api -X POST repos/o/r/pulls --input - <<EOF\n{\"head\": \"claude/issue-116\"}\nEOF",
        ],
    )
    def test_head_is_not_read_from_an_earlier_heredoc(self, cmd: str) -> None:
        assert head_of(bash(cmd)) == "claude/issue-116"

    def test_a_creation_without_a_readable_head(self) -> None:
        assert bash("gh api repos/o/r/pulls -X POST --input -", {"stdout": "{}"}) == PrCreation(head=None, repo="o/r")


class TestFailedCreation:
    @pytest.mark.parametrize(
        "response",
        [
            {"stdout": json.dumps({"message": "Validation Failed", "errors": [], "status": "422"})},
            {"stdout": "", "stderr": "gh: Validation Failed (HTTP 422)"},
            {"stdout": json.dumps({"message": "Not Found", "status": "404"}), "stderr": "gh: Not Found (HTTP 404)"},
        ],
    )
    def test_a_failed_creation_is_not_a_creation(self, response: object) -> None:
        assert bash("gh api repos/o/r/pulls -X POST -f head=claude/issue-74", response) is None

    REFUSED = '{"message":"You have exceeded a secondary rate limit.","status":"403"}gh: You have exceeded a secondary rate limit. (HTTP 403)\n'

    def test_a_refusal_piped_into_stdout_is_not_a_creation(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74 2>&1 | tail -3"
        assert bash(cmd, {"stdout": self.REFUSED, "stderr": ""}) is None

    def test_a_refusal_delivered_as_a_string_is_not_a_creation(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74"
        assert bash(cmd, "Exit code 1\n" + self.REFUSED) is None

    @pytest.mark.parametrize("response_of", [lambda pr: {"stdout": pr, "stderr": ""}, lambda pr: pr], ids=["stdout", "string"])
    def test_a_created_pr_whose_body_quotes_a_gh_error_is_still_a_creation(self, response_of: Callable[[str], object]) -> None:
        pr = json.dumps({"number": 5, "body": "gh: Forbidden (HTTP 403)", "head": {"ref": "claude/issue-74"}})
        assert head_of(bash("gh api repos/o/r/pulls -X POST -f head=claude/issue-74", response_of(pr))) == "claude/issue-74"

    QUOTING_PR = json.dumps({"number": 5, "body": "gh: Forbidden (HTTP 403)", "head": {"ref": "claude/issue-74"}})

    @pytest.mark.parametrize(
        "stdout",
        [
            QUOTING_PR + "exit=0\n",
            "branch pushed\n" + json.dumps(json.loads(QUOTING_PR), indent=2) + "\n",
            '{"ok":true}\n' + QUOTING_PR + "\n",
        ],
        ids=["trailing text", "pretty printed after a line", "after another object"],
    )
    def test_a_created_pr_among_other_output_is_still_a_creation(self, stdout: str) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74"
        assert head_of(bash(cmd, {"stdout": stdout, "stderr": ""})) == "claude/issue-74"

    def test_a_quoting_pr_in_a_wrapper_delivered_as_a_string_is_still_a_creation(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74"
        assert head_of(bash(cmd, json.dumps({"stdout": self.QUOTING_PR}))) == "claude/issue-74"

    def test_a_created_pr_wins_over_an_http_error_of_a_later_call_on_stderr(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74; gh api repos/o/r/labels/x"
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-74"}})
        assert head_of(bash(cmd, {"stdout": pr, "stderr": "gh: Not Found (HTTP 404)"})) == "claude/issue-74"

    def test_a_refusal_without_a_message_is_not_a_creation(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74 2>&1 | tail -3"
        assert bash(cmd, {"stdout": "gh: HTTP 502\n", "stderr": ""}) is None

    @pytest.mark.parametrize("stdout", ["5\n", "https://github.com/o/r/pull/5\n"])
    def test_a_creation_that_prints_only_what_jq_picked_is_still_a_creation(self, stdout: str) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74 --jq .number"
        assert head_of(bash(cmd, {"stdout": stdout, "stderr": ""})) == "claude/issue-74"

    def test_a_creation_that_succeeds_after_a_refusal_in_the_same_command_is_a_creation(self) -> None:
        cmd = "gh api repos/o/r/pulls -X POST -f head=claude/issue-74 2>&1 || gh api repos/o/r/pulls -X POST -f head=claude/issue-74 2>&1"
        pr = json.dumps({"number": 5, "head": {"ref": "claude/issue-74"}})
        assert head_of(bash(cmd, {"stdout": self.REFUSED + pr, "stderr": ""})) == "claude/issue-74"

    def test_a_call_sent_to_the_background_is_not_a_creation(self) -> None:
        cmd = "sleep 60 && gh api repos/o/r/pulls -X POST -f head=claude/issue-74"
        response = {"stdout": "", "stderr": "", "interrupted": False, "isImage": False, "noOutputExpected": False,
                    "backgroundTaskId": "b44kn3ozv", "backgroundOutputPath": "/tmp/tasks/b44kn3ozv.output"}
        assert bash(cmd, response) is None

    def test_a_pr_response_with_a_message_field_is_still_a_creation(self) -> None:
        pr = json.dumps({"number": 5, "message": "m", "head": {"ref": "claude/issue-74"}})
        assert head_of(bash("gh api repos/o/r/pulls -X POST -f head=claude/issue-74", {"stdout": pr})) == "claude/issue-74"


class TestIssueOf:
    @pytest.mark.parametrize(
        ("head", "issue"),
        [("claude/issue-1429", 1429), ("hayato1980:claude/issue-90", 90), ("claude/issue-0", 0)],
    )
    def test_issue_branches(self, head: str, issue: int) -> None:
        assert issue_of(head) == issue

    @pytest.mark.parametrize(
        "head",
        [None, "", "claude/happy-fox-1a2b3c", "claude/issue-", "claude/issue-12-extra", "feature/claude/issue-12", "main", "claude/issue-12\n"],
    )
    def test_other_heads(self, head: str | None) -> None:
        assert issue_of(head) is None


class TestTargetRepo:
    """作った先の owner/repo。本文を読みに行くリポを決める。読めなければ None（hook は作業ディレクトリの origin を使う）。"""

    @pytest.mark.parametrize(
        "endpoint, repo",
        [
            ("repos/acme/widgets/pulls", "acme/widgets"),
            ("/repos/acme/my.repo_2/pulls?per_page=1", "acme/my.repo_2"),
            ("'repos/{owner}/{repo}/pulls'", None),
            ('"repos/$REPO/$NAME/pulls"', None),
        ],
    )
    def test_the_repo_comes_from_the_endpoint(self, endpoint: str, repo: str | None) -> None:
        result = bash(f"gh api {endpoint} -f head=claude/issue-1")
        assert result is not None and result.repo == repo

    def test_a_call_the_command_line_cannot_be_read_from_keeps_the_repo(self) -> None:
        response = json.dumps({"number": 5, "head": {"ref": "claude/issue-1"}})
        result = bash("""python3 -c "import subprocess; subprocess.run(['gh','api','repos/acme/widgets/pulls'])\"""", response)
        assert result is not None and result.repo == "acme/widgets"

    def test_a_mcp_input_without_owner_or_repo_has_none(self) -> None:
        assert detect("mcp__github__create_pull_request", {"head": "claude/issue-1"}, None, cwd=CWD, read_file=lambda p: None) == PrCreation(head="claude/issue-1")


class TestCreatedPrInTheResponse:
    """応答に作った PR の URL・番号があれば、そこから読む。URL はリポも持つので、エンドポイントより優先する。"""

    CMD = "gh api 'repos/{owner}/{repo}/pulls' -f head=claude/issue-1"
    URL = "https://github.com/acme/widgets/pull/12"

    @pytest.mark.parametrize(
        "response",
        [
            pytest.param({"stdout": json.dumps({"number": 12, "html_url": URL, "body": "https://github.com/o/r/pull/3"})}, id="full-json"),
            pytest.param({"stdout": URL + "\n"}, id="jq-html-url"),
            pytest.param({"stdout": f"pushed\n{URL}\n{URL}\n"}, id="same-url-twice-among-other-lines"),
        ],
    )
    def test_the_repo_and_number_come_from_the_url(self, response: object) -> None:
        result = bash(self.CMD, response)
        assert result is not None and (result.repo, result.number) == ("acme/widgets", 12)

    def test_the_url_of_the_mcp_response_is_read(self) -> None:
        result = mcp("claude/issue-1", {"id": "1", "url": self.URL})
        assert result is not None and (result.repo, result.number) == ("acme/widgets", 12)

    def test_a_number_without_a_url_keeps_the_repo_of_the_endpoint(self) -> None:
        result = bash("gh api repos/o/r/pulls -f head=claude/issue-1", {"stdout": '{"number": 12}'})
        assert result is not None and (result.repo, result.number) == ("o/r", 12)

    @pytest.mark.parametrize(
        "stdout",
        ["", "12\n", "see https://github.com/acme/widgets/pull/12\n",
         "https://github.com/acme/widgets/pull/12\nhttps://github.com/acme/widgets/pull/3\n"],
    )
    def test_an_output_that_does_not_name_one_pr_gives_no_number(self, stdout: str) -> None:
        result = bash("gh api repos/o/r/pulls -f head=claude/issue-1", {"stdout": stdout})
        assert result is not None and (result.repo, result.number) == ("o/r", None)

    @pytest.mark.parametrize(
        "cmd, directory",
        [
            (CMD, CWD),
            ("cd /other && " + CMD, "/other"),
            ('cd "$DIR" && ' + CMD, None),
        ],
    )
    def test_an_unreadable_repo_is_left_to_the_directory_of_the_call(self, cmd: str, directory: str | None) -> None:
        result = bash(cmd)
        assert result is not None and (result.repo, result.directory) == (None, directory)


class TestWorkInProgressMark:
    """題の先頭の `[WIP]` は、途中経過の draft PR の印（#352）。`detect` が題を読み、`render` が「今すぐ」を「完了したと判断したら」に替える。"""

    @pytest.mark.parametrize("title, wip", [("[WIP] 直す", True), ("[WIP]直す", True), ("直す", False), ("直す [WIP]", False), ("[wip] 直す", False)])
    def test_mcp_title(self, title: str, wip: bool) -> None:
        result = detect("mcp__github__create_pull_request", {"head": "claude/issue-1", "title": title}, None, cwd=CWD, read_file=lambda p: None)
        assert result == PrCreation(head="claude/issue-1", wip=wip)

    @pytest.mark.parametrize(
        "cmd, wip",
        [
            ("gh api repos/o/r/pulls -f head=claude/issue-1 -f 'title=[WIP] 直す'", True),
            ("gh api repos/o/r/pulls -f head=claude/issue-1 -f title=直す", False),
            ("gh api repos/o/r/pulls -f head=claude/issue-1 -f body='[WIP] と書いた本文' -f title=直す", False),
            ('gh api repos/o/r/pulls --input - <<EOF\n{"head": "claude/issue-1", "title": "[WIP] 直す"}\nEOF', True),
            ('gh api repos/o/r/pulls --input - <<EOF\n{"head": "claude/issue-1", "title": "直す"}\nEOF', False),
        ],
    )
    def test_gh_api_title(self, cmd: str, wip: bool) -> None:
        assert bash(cmd) == PrCreation(head="claude/issue-1", wip=wip, repo="o/r")

    def test_the_title_in_the_input_file_is_read(self) -> None:
        body = json.dumps({"head": "claude/issue-1", "title": "[WIP] 直す"})
        assert bash("gh api repos/o/r/pulls --input pr.json", files={"/work/pr.json": body}) == PrCreation(head="claude/issue-1", wip=True, repo="o/r")

    def test_an_empty_title_in_the_command_falls_back_to_the_response_like_the_mcp_input(self) -> None:
        response = json.dumps({"number": 5, "title": "[WIP] 直す", "head": {"ref": "claude/issue-1"}})
        assert bash("gh api repos/o/r/pulls -f head=claude/issue-1 -f title=", response) == PrCreation(head="claude/issue-1", wip=True, repo="o/r", number=5)
        mcp_result = detect("mcp__github__create_pull_request", {"head": "claude/issue-1", "title": ""}, response, cwd=CWD, read_file=lambda p: None)
        assert mcp_result == PrCreation(head="claude/issue-1", wip=True, number=5)

    def test_the_title_comes_from_the_response_when_the_command_has_none(self) -> None:
        response = json.dumps({"number": 5, "title": "[WIP] 直す", "head": {"ref": "claude/issue-1"}})
        assert bash("gh api repos/o/r/pulls -f head=claude/issue-1", response) == PrCreation(head="claude/issue-1", wip=True, repo="o/r", number=5)


class TestRender:
    RULES = "1. 返信の先頭に `[修正]` を付ける。\n2. resolve しない。\n\n自分で `/code-review` は回さない。"

    def test_names_the_issue_branch_and_the_child_file(self) -> None:
        ctx = render(1429, "/p", self.RULES)
        assert "#1429" in ctx and "claude/issue-1429" in ctx
        assert "/p/skills/review-dialogue/child-review-dispatch.md" in ctx
        assert "PR 作成後の自動レビュー dispatch" in ctx

    def test_hands_the_lookup_to_the_counterpart_script(self) -> None:
        ctx = render(7, "/p", self.RULES)
        assert "scripts/ci/session_closeout.sh --plugin-root /p counterpart --want reviewer --issue 7" in ctx
        assert "found なら" in ctx and "none なら" in ctx and "ambiguous" in ctx and "automode-blocked" in ctx

    def test_embeds_the_rules_once_when_given(self) -> None:
        ctx = render(7, "/p", self.RULES)
        assert "`[修正]` を付ける" in ctx and "resolve しない" in ctx
        assert ctx.count("/code-review") == 1  # 節に書いてある 1 回だけ。render が足さない

    def test_without_the_rules_only_points_at_the_runbook(self) -> None:
        ctx = render(7, "/p", None)
        assert "手順 3" in ctx and "runbook_section.py" in ctx
        assert "[修正]" not in ctx and "resolve しない" not in ctx  # 規則の写しを持たない

    def test_before_the_pr_exists_it_says_when_to_run_not_that_it_ran(self) -> None:
        ctx = render(7, "/p", self.RULES, pr_created=False)
        assert ctx.startswith("claude/issue-7 の PR（draft）を作ったら、")
        assert "自分で実行せよ" in ctx and "今すぐ" not in ctx and "作成した実装セッション" not in ctx

    def test_before_the_pr_exists_it_tells_how_to_mark_a_work_in_progress_draft(self) -> None:
        ctx = render(7, "/p", self.RULES, pr_created=False)
        assert "題の先頭に `[WIP]` を付ける" in ctx
        assert "[WIP]" not in render(7, "/p", self.RULES)  # 作ったあとの文面には出ない

    def test_after_the_pr_exists_it_says_run_now(self) -> None:
        ctx = render(7, "/p", self.RULES)
        assert ctx.startswith("あなたは claude/issue-7 の draft PR を作成した実装セッションである。")
        assert "今すぐ実行せよ" in ctx

    def test_the_procedure_is_the_same_before_and_after(self) -> None:
        def tail(ctx: str) -> str:
            return ctx.split("の「PR 作成後の自動レビュー dispatch」を", 1)[1].split("、ブランチ", 1)[1]

        before = tail(render(7, "/p", self.RULES, pr_created=False))
        hint = before.split("）。", 1)[1].split("scripts/ci/", 1)[0]  # PR を作る前だけの、題の印の案内
        assert tail(render(7, "/p", self.RULES)) == before.replace(hint, "")


class TestRenderWorkInProgress:
    RULES = "1. 返信の先頭に `[修正]` を付ける。"

    def test_a_marked_pr_says_to_dispatch_when_it_is_judged_done_not_now(self) -> None:
        ctx = render(7, "/p", self.RULES, wip=True)
        assert "今すぐ" not in ctx
        assert "作業中の印（題の先頭の `[WIP]`）" in ctx and "完了したと判断したら自分で実行せよ" in ctx

    def test_an_unmarked_pr_is_unchanged(self) -> None:
        assert render(7, "/p", self.RULES, wip=False) == render(7, "/p", self.RULES)

    def test_the_procedure_is_the_same_for_a_marked_pr(self) -> None:
        def tail(ctx: str) -> str:
            return ctx.split("、ブランチ", 1)[1]

        assert tail(render(7, "/p", self.RULES, wip=True)) == tail(render(7, "/p", self.RULES))


class TestHookMain:
    """`hook` サブコマンドの入口。stdin の JSON を読み、stdout に PostToolUse の出力を書く。"""

    @staticmethod
    def run(stdin: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
            plugin_root: Path = PLUGIN) -> tuple[int, str, str]:
        import io

        from pr_creation.__main__ import main

        opened = PullSummary(number=12, state="open", merged=False, draft=True)
        github = StubGitHub(issue=lambda _n: IssueState(state="open", prs=[opened]),
                            pull=lambda n: pull_of(n, head="claude/issue-9", body="Closes #9"))
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        code = main(["hook", "--plugin-root", str(plugin_root)], github=github)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def test_an_exception_is_loud_and_exit_1(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        import pr_creation.__main__ as cli

        def boom(*args: object, **kwargs: object) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(cli, "detect", boom)
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "x"}})
        code, out, err = self.run(payload, monkeypatch, capsys)
        assert (code, out) == (1, "") and "boom" in err

    def test_a_marked_title_gets_the_when_done_wording(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
        def run(title: str) -> str:
            payload = json.dumps({"tool_name": "mcp__github__create_pull_request", "tool_input": {"head": "claude/issue-9", "title": title}})
            code, out, _ = self.run(payload, monkeypatch, capsys)
            assert code == 0
            return json.loads(out)["hookSpecificOutput"]["additionalContext"]

        assert "今すぐ実行せよ" in run("直す") and "今すぐ" not in run("[WIP] 直す")
        assert "完了したと判断したら自分で実行せよ" in run("[WIP] 直す")

    def test_missing_runbook_section_still_dispatches_with_a_warning(self, monkeypatch: pytest.MonkeyPatch,
                                                                     capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
        payload = json.dumps({"tool_name": "mcp__github__create_pull_request", "tool_input": {"head": "claude/issue-9"}})
        code, out, err = self.run(payload, monkeypatch, capsys, plugin_root=tmp_path)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        assert code == 0 and "claude/issue-9" in ctx and "runbook_section.py" in ctx
        assert "runbook" in err
