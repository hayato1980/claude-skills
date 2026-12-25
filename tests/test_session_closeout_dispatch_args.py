"""`session_closeout dispatch-args`: 番号（issue か PR）とフロー語から、`create_session` の引数を完成した形で出す。

実行して出力・終了コードで固定する。利用側の設定（`docs/agents/ccw-dispatch.md`）とスキルは実ファイル、GitHub の読みは偽の port（`StubGitHub`）を `main(github=)` に注入する。
期待するモデル ID などの値は、手順書が固定していた値そのもの（コードの表から組み立てない）。
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from call_answerer import Detail, Page, answer_calls
from stub_github import StubGitHub
from transcript_fixture import write_transcript

from session_closeout.__main__ import main
from session_closeout.dispatch_record import parse
from session_closeout.judge import PullRequest

REPO = "acme/widgets"
SOURCE_URL = "https://github.com/acme/widgets"
TITLE = "feat(skill): issue を CCW セッションへ dispatch するスキルを作る"

DISPATCH_DOC = """# CCW dispatch（create-ccw-session）の設定

## モデル表に足す行

なし（このリポにリポ固有のスキルは無い）。

## source_url

`https://github.com/acme/widgets`
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _skill(path: Path) -> None:
    _write(path, "---\nname: x\n---\n\n本文\n")


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """利用側のリポ（設定ファイル）と、導入済みプラグインのキャッシュ（スキル）。"""
    repo = tmp_path / "repo"
    config = tmp_path / "config"
    _write(repo / "docs" / "agents" / "ccw-dispatch.md", DISPATCH_DOC)
    for flow in ("tdd", "wizard", "research", "prototype", "writing-for-agents", "domain-modeling", "diagnosing-bugs", "grilling"):
        _skill(config / "plugins" / "cache" / "mattpocock" / "mattpocock-skills" / "1.0.0" / "skills" / "engineering" / flow / "SKILL.md")
    _skill(config / "plugins" / "cache" / "hayato" / "dev-workflow" / "abc" / "skills" / "review-dialogue" / "SKILL.md")
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(repo))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return repo


def _github(title: str = TITLE) -> StubGitHub:
    return StubGitHub(issue_title=lambda _n: title)


def _run(capsys: pytest.CaptureFixture[str], *argv: str, github: StubGitHub | None = None) -> tuple[int, list[str], str]:
    rc = main(["dispatch-args", "--repo", REPO, *argv], github=github or _github())
    cap = capsys.readouterr()
    return rc, cap.out.splitlines(), cap.err


def _call(capsys: pytest.CaptureFixture[str], *argv: str, github: StubGitHub | None = None) -> dict[str, Any]:
    """`do create_session` の引数。終了コード 0 で、出力の最後の行がそれであること。"""
    rc, out, err = _run(capsys, *argv, github=github)
    assert rc == 0, err
    verb, tool, payload = out[-1].split(" ", 2)
    assert (verb, tool) == ("do", "create_session")
    return json.loads(payload)


def test_an_issue_dispatch_is_complete(capsys: pytest.CaptureFixture[str]) -> None:
    call = _call(capsys, "--issue", "683", "--flow", "tdd", "--tag", "skill")

    assert call == {
        "title": f"#683 [tdd] {TITLE}",
        "tags": ["tdd", "issue-683", "skill"],
        "prompt": "issue #683 に取り組む。Skill ツールで `mattpocock-skills:tdd` を引数 `#683` で発動する。",
        "model": "claude-sonnet-5-6",
        "effort": "high",
        "source_url": SOURCE_URL,
        "outcome_branch": "claude/issue-683",
    }
    assert list(call["tags"]) == ["tdd", "issue-683", "skill"]


def test_the_review_of_an_issue_starts_from_its_branch_with_opus(capsys: pytest.CaptureFixture[str]) -> None:
    call = _call(capsys, "--issue", "683", "--flow", "review-dialogue", "--tag", "skill")

    assert call == {
        "title": f"#683 [review-dialogue] {TITLE}",
        "tags": ["review-dialogue", "issue-683", "skill"],
        "prompt": "issue #683 に取り組む。Skill ツールで `dev-workflow:review-dialogue` を引数 `#683` で発動する。",
        "model": "claude-opus-5-6",
        "effort": "high",
        "source_url": SOURCE_URL,
        "outcome_branch": "claude/issue-683",
        "source_revision": "claude/issue-683",
    }


def test_without_a_third_tag_the_tags_have_two_elements(capsys: pytest.CaptureFixture[str]) -> None:
    assert _call(capsys, "--issue", "683", "--flow", "tdd")["tags"] == ["tdd", "issue-683"]


def test_the_title_is_the_issue_title_verbatim(capsys: pytest.CaptureFixture[str]) -> None:
    title = '[area] feat: "引用" と `コード` を含む、とても長いタイトルは切り詰めない' + "あ" * 200
    assert _call(capsys, "--issue", "7", "--flow", "tdd", github=_github(title))["title"] == f"#7 [tdd] {title}"


def test_the_review_of_a_pr_without_an_issue_works_on_its_head_branch(capsys: pytest.CaptureFixture[str]) -> None:
    github = StubGitHub(pull=lambda _n: PullRequest(number=91, state="open", merged=False, draft=True, head="claude/some-work", title=TITLE))
    call = _call(capsys, "--pr", "91", "--flow", "review-dialogue", "--tag", "skill", github=github)

    assert call == {
        "title": f"PR #91 [review-dialogue] {TITLE}",
        "tags": ["review-dialogue", "pr-91", "skill"],
        "prompt": "PR #91 に取り組む。Skill ツールで `dev-workflow:review-dialogue` を引数 `#91` で発動する。",
        "model": "claude-opus-5-6",
        "effort": "high",
        "source_url": SOURCE_URL,
        "outcome_branch": "claude/some-work",
        "source_revision": "claude/some-work",
    }


def test_a_pr_without_an_issue_can_only_be_dispatched_for_review(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _run(capsys, "--pr", "91", "--flow", "tdd", github=StubGitHub())
    assert (rc, out) == (1, [])
    assert "review-dialogue" in err


@pytest.mark.parametrize(("flow", "model", "effort"), [
    ("tdd", "claude-sonnet-5-6", "high"),
    ("wizard", "claude-sonnet-5-6", "medium"),
    ("research", "claude-sonnet-5-6", "medium"),
    ("prototype", "claude-sonnet-5-6", "medium"),
    ("writing-for-agents", "claude-opus-5-6", "high"),
    ("domain-modeling", "claude-opus-5-6", "high"),
    ("diagnosing-bugs", "claude-opus-5-6", "high"),
    ("grilling", "claude-opus-5-6", "high"),
    ("review-dialogue", "claude-opus-5-6", "high"),
])
def test_the_common_model_and_effort_table(capsys: pytest.CaptureFixture[str], flow: str, model: str, effort: str) -> None:
    call = _call(capsys, "--issue", "683", "--flow", flow)
    assert (call["model"], call["effort"]) == (model, effort)
    assert ("source_revision" in call) == (flow == "review-dialogue")


def test_a_flow_word_in_neither_table_gets_opus_and_no_effort(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _skill(project / ".claude" / "skills" / "run-experiment" / "SKILL.md")
    rc, out, err = _run(capsys, "--issue", "683", "--flow", "run-experiment")

    assert rc == 0, err
    call = json.loads(out[-1].removeprefix("do create_session "))
    assert call["model"] == "claude-opus-5-6"
    assert "effort" not in call
    # リポ固有スキルは接頭辞なし。
    assert call["prompt"] == "issue #683 に取り組む。Skill ツールで `run-experiment` を引数 `#683` で発動する。"
    assert [line for line in out if line.startswith("note ") and "表に無いので既定" in line]


def test_a_flow_word_with_no_skill_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _run(capsys, "--issue", "683", "--flow", "no-such-flow")
    assert (rc, out) == (1, [])
    assert "no-such-flow" in err


def test_a_flow_word_that_two_plugins_provide_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _skill(tmp_path / "config" / "plugins" / "cache" / "other" / "other-skills" / "1" / "skills" / "tdd" / "SKILL.md")
    rc, out, err = _run(capsys, "--issue", "683", "--flow", "tdd")
    assert (rc, out) == (1, [])
    assert "mattpocock-skills" in err and "other-skills" in err


def test_two_cached_versions_of_one_plugin_are_one_skill(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _skill(tmp_path / "config" / "plugins" / "cache" / "hayato" / "dev-workflow" / "def" / "skills" / "review-dialogue" / "SKILL.md")
    assert "`dev-workflow:review-dialogue`" in _call(capsys, "--issue", "683", "--flow", "review-dialogue")["prompt"]


def _doc(project: Path, *, model_rows: str = "なし", effort_rows: str | None = None, source_url: str | None = "`https://github.com/acme/widgets`") -> None:
    parts = ["# CCW dispatch", f"## モデル表に足す行\n\n{model_rows}"]
    if effort_rows is not None:
        parts.append(f"## effort 表に足す行\n\n{effort_rows}")
    if source_url is not None:
        parts.append(f"## source_url\n\n{source_url}")
    _write(project / "docs" / "agents" / "ccw-dispatch.md", "\n\n".join(parts) + "\n")


def _repo_flow(project: Path, *names: str) -> None:
    for name in names:
        _skill(project / ".claude" / "skills" / name / "SKILL.md")


def _assigned(capsys: pytest.CaptureFixture[str], flow: str) -> tuple[str, str | None, list[str]]:
    """(model, effort, note の行)。"""
    rc, out, err = _run(capsys, "--issue", "683", "--flow", flow)
    assert rc == 0, err
    call = json.loads(out[-1].removeprefix("do create_session "))
    return call["model"], call.get("effort"), [line for line in out if line.startswith("note ")]


def test_repo_rows_assign_a_repo_flow_and_override_a_common_effort(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_flow(project, "run-experiment")
    _doc(project, model_rows="- `run-experiment sonnet`", effort_rows="- `run-experiment medium`\n- `tdd xhigh`")

    assert _assigned(capsys, "run-experiment") == ("claude-sonnet-5-6", "medium", [])
    assert _assigned(capsys, "tdd") == ("claude-sonnet-5-6", "xhigh", [])


@pytest.mark.parametrize("value", ["low", "medium", "high", "xhigh", "max"])
def test_every_effort_value_is_accepted(project: Path, capsys: pytest.CaptureFixture[str], value: str) -> None:
    _doc(project, effort_rows=f"- `tdd {value}`")
    assert _assigned(capsys, "tdd")[1:] == (value, [])


def test_a_repo_row_cannot_change_the_model_of_a_common_flow(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _doc(project, model_rows="- `review-dialogue sonnet`")
    model, _, notes = _assigned(capsys, "review-dialogue")
    assert model == "claude-opus-5-6"
    assert len(notes) == 1 and "書き損じ" in notes[0] and "review-dialogue sonnet" in notes[0]


@pytest.mark.parametrize("row", [
    "- `run-experiment haiku`",  # 値が違う
    "- `run-experiment claude-sonnet-5-6`",  # ID は書かない
    "- `run-experiment` sonnet",  # 2 語とも中に書く
    "- run-experiment sonnet",  # バッククォートが無い
    "- `run-experiment sonnet extra`",
])
def test_an_unreadable_model_row_is_noted_and_the_default_applies(project: Path, capsys: pytest.CaptureFixture[str], row: str) -> None:
    _repo_flow(project, "run-experiment")
    _doc(project, model_rows=row)
    model, _, notes = _assigned(capsys, "run-experiment")
    assert model == "claude-opus-5-6"
    assert any("書き損じ" in n and row in n for n in notes)


@pytest.mark.parametrize("rows", ["- `tdd huge`", "- tdd low", "- `tdd`"])
def test_an_unreadable_effort_row_is_noted_and_the_common_value_applies(project: Path, capsys: pytest.CaptureFixture[str], rows: str) -> None:
    _doc(project, effort_rows=rows)
    _, effort, notes = _assigned(capsys, "tdd")
    assert effort == "high"
    assert len(notes) == 1 and "書き損じ" in notes[0] and rows in notes[0]


def test_an_effort_heading_with_no_rows_is_noted(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _doc(project, effort_rows="なし")
    _, effort, notes = _assigned(capsys, "tdd")
    assert effort == "high"
    assert len(notes) == 1 and "書き損じ" in notes[0] and "effort 表に足す行" in notes[0]


@pytest.mark.parametrize("rows", ["なし", "- なし", "- `なし`"])
def test_a_model_table_that_says_none_is_not_a_slip(project: Path, capsys: pytest.CaptureFixture[str], rows: str) -> None:
    _doc(project, model_rows=rows)
    assert _assigned(capsys, "tdd")[2] == []


def test_rows_inside_a_code_fence_are_not_settings(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _doc(project, model_rows="なし\n\n```markdown\n## source_url\n- `tdd opus`\n`https://github.com/example/other`\n```",
         effort_rows="```\n- `tdd max`\n```\n\n- `tdd low`")
    assert _call(capsys, "--issue", "683", "--flow", "tdd")["source_url"] == SOURCE_URL
    assert _assigned(capsys, "tdd") == ("claude-sonnet-5-6", "low", [])


@pytest.mark.parametrize("line", [
    "`https://github.com/acme/widgets`",
    "- `https://github.com/acme/widgets`",
    "https://github.com/acme/widgets",
    "このリポ（`https://github.com/acme/widgets`）。",
])
def test_the_source_url_is_read_from_its_section(project: Path, capsys: pytest.CaptureFixture[str], line: str) -> None:
    _doc(project, source_url=line)
    assert _call(capsys, "--issue", "683", "--flow", "tdd")["source_url"] == SOURCE_URL


@pytest.mark.parametrize("source_url", [None, "（あとで書く）", "`https://github.com/acme/widgets` か `https://github.com/acme/other`"])
def test_without_exactly_one_source_url_nothing_is_dispatched(project: Path, capsys: pytest.CaptureFixture[str], source_url: str | None) -> None:
    _doc(project, source_url=source_url)
    rc, out, err = _run(capsys, "--issue", "683", "--flow", "tdd")
    assert (rc, out) == (1, [])
    assert "source_url" in err


@pytest.mark.parametrize("missing", ["file", "モデル表に足す行"])
def test_without_the_contract_nothing_is_dispatched(project: Path, capsys: pytest.CaptureFixture[str], missing: str) -> None:
    doc = project / "docs" / "agents" / "ccw-dispatch.md"
    if missing == "file":
        doc.unlink()
    else:
        _write(doc, "## source_url\n\n`https://github.com/acme/widgets`\n")
    rc, out, err = _run(capsys, "--issue", "683", "--flow", "tdd")
    assert (rc, out) == (1, [])
    assert "ccw-dispatch.md" in err


def test_without_a_number_only_the_model_and_effort_are_given(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 承認表の行を、起票する前（番号が無い）に埋めるとき。GitHub は読まない。
    rc, out, err = _run(capsys, "--flow", "tdd", github=StubGitHub())
    assert rc == 0, err
    assert out == ['values {"flow":"tdd","model":"claude-sonnet-5-6","effort":"high"}']


def test_without_a_number_a_flow_in_no_table_has_no_effort(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_flow(project, "run-experiment")
    rc, out, err = _run(capsys, "--flow", "run-experiment", github=StubGitHub())
    assert rc == 0, err
    assert out[-1] == 'values {"flow":"run-experiment","model":"claude-opus-5-6"}'


def test_when_the_title_cannot_be_read_nothing_is_dispatched(capsys: pytest.CaptureFixture[str]) -> None:
    def unreadable(number: int) -> str:
        raise ValueError(f"#{number} の issue を取れない")

    rc, out, err = _run(capsys, "--issue", "683", "--flow", "tdd", github=StubGitHub(issue_title=unreadable))
    assert (rc, out) == (1, [])
    assert "#683 の issue を取れない" in err


@pytest.mark.parametrize("number", [["--issue", "683"], ["--pr", "91"]])
def test_the_output_leaves_a_record_and_the_review_is_recognised_as_the_reviewer(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], number: list[str]
) -> None:
    github = StubGitHub(issue_title=lambda _n: TITLE,
                        pull=lambda n: PullRequest(number=n, state="open", merged=False, draft=True, head="claude/some-work", title=TITLE))
    call = _call(capsys, *number, "--flow", "review-dialogue", "--tag", "skill", github=github)

    # dispatch の記録: issue の形は 1 件残り、issue を持たない PR の形は残さない。
    posted: list[tuple[int, str]] = []
    event = {"tool_input": call, "tool_response": json.dumps({"id": "session_R"})}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    assert main(["record-hook"], github=StubGitHub(post_comment=lambda n, body: posted.append((n, body)))) == 0
    if number[0] == "--issue":
        assert [(n, [(r.session_id, r.flow) for r in parse(body)]) for n, body in posted] == [(683, [("session_R", "review-dialogue")])]
    else:
        assert posted == []
    capsys.readouterr()

    # できたセッション（tags と source は出力のまま）を、修正側から引くとレビュー側として見つかる。
    repo_ref = {"url": call["source_url"], "revision": call["source_revision"]}
    row = {"id": "session_R", "session_status": "SESSION_STATUS_IDLE", "tags": call["tags"], "title": call["title"]}
    page = Page({"data": [row], "has_more": False, "last_id": "session_R"})
    detail = Detail({"id": "session_R", "session_context": {"sources": [{"git_repository": repo_ref}]}})
    write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}])
    target = ["--issue", "683"] if number[0] == "--issue" else ["--pr", "91", "--head", call["outcome_branch"]]
    rc = answer_calls(capsys, ["counterpart", "--repo", REPO, "--self-id", "cse_me", "--want", "reviewer", *target], [page, detail])
    assert (rc, capsys.readouterr().out.strip()) == (0, "found session_R")


@pytest.mark.parametrize(("table", "row"), [
    ("model", "- `run-experiment: sonnet`"),
    ("model", "`run-experiment sonnet`"),
    ("effort", "- `tdd: xhigh`"),
    ("effort", "`tdd xhigh`"),
    ("effort", "- なし"),
])
def test_a_row_that_would_be_silently_lost_is_noted(project: Path, capsys: pytest.CaptureFixture[str], table: str, row: str) -> None:
    _repo_flow(project, "run-experiment")
    if table == "model":
        _doc(project, model_rows=row)
        model, _, notes = _assigned(capsys, "run-experiment")
        assert model == "claude-opus-5-6"
    else:
        _doc(project, effort_rows=row)
        _, effort, notes = _assigned(capsys, "tdd")
        assert effort == "high"
    assert any("書き損じ" in n and row in n for n in notes)


def test_prose_with_code_spans_is_not_a_row(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _doc(project, model_rows="なし（このリポに `.claude/skills/` のリポ固有スキルは無い）。")
    assert _assigned(capsys, "tdd")[2] == []


@pytest.mark.parametrize("flow", ["no-such-flow", "mattpocock-skills:tdd"])
def test_without_a_number_a_flow_word_with_no_skill_is_refused(capsys: pytest.CaptureFixture[str], flow: str) -> None:
    rc, out, err = _run(capsys, "--flow", flow, github=StubGitHub())
    assert (rc, out) == (1, [])
    assert flow in err


@pytest.mark.parametrize("line", [
    "**https://github.com/acme/widgets**",
    "https://github.com/acme/widgetsを渡す",
    '"https://github.com/acme/widgets"',
    "`git@github.com:acme/widgets.git`",
    "`ssh://git@github.com/acme/widgets`",
    "`http://github.com/acme/widgets`",
    "`https://github.com/acme`",
    "`https://github.com/acme/widgets/tree/main`",
])
def test_a_source_url_that_is_not_a_github_repository_url_is_refused(project: Path, capsys: pytest.CaptureFixture[str], line: str) -> None:
    _doc(project, source_url=line)
    rc, out, err = _run(capsys, "--issue", "683", "--flow", "tdd")
    assert (rc, out) == (1, [])
    assert "source_url" in err


@pytest.mark.parametrize("url", ["https://github.com/acme/widgets.git", "https://github.com/acme/widgets/", "https://github.com/Acme-1/wid_gets.js"])
def test_a_github_repository_url_is_passed_as_written(project: Path, capsys: pytest.CaptureFixture[str], url: str) -> None:
    _doc(project, source_url=f"`{url}`")
    assert _call(capsys, "--issue", "683", "--flow", "tdd")["source_url"] == url


def test_every_line_of_a_table_is_noted(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    table = "| フロー語 | モデル |\n|---|---|\n| `run-experiment` | sonnet |"
    _doc(project, model_rows=table)
    notes = _assigned(capsys, "tdd")[2]
    assert [n.rsplit("箇条書きで書く）: ", 1)[1] for n in notes] == table.splitlines()
    assert all("書き損じ" in n and "モデル表に足す行" in n for n in notes)


def test_bullet_rows_still_apply_next_to_a_table(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _repo_flow(project, "run-experiment")
    _doc(project, model_rows="- `run-experiment sonnet`\n\n| `b` | sonnet |", effort_rows="- `run-experiment low`\n\n  | `tdd` | max |")
    model, effort, notes = _assigned(capsys, "run-experiment")
    assert (model, effort) == ("claude-sonnet-5-6", "low")
    assert [n.rsplit("箇条書きで書く）: ", 1)[1] for n in notes] == ["| `b` | sonnet |", "| `tdd` | max |"]
