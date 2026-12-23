"""`results.trim_sessions` と hook（`session_closeout.sh trim-hook`）: `list_sessions` の結果を、スクリプトが読む項目だけに絞る（#130）。

残す項目の一覧は `results.py` の 1 か所（判断 0008 / 0016）。hook はこれを呼ぶだけ。
"""

from __future__ import annotations

from call_answerer import Detail, Page, answer_calls
from conftest import HOOKS, UNESCAPED_BREAKS
from transcript_fixture import write_transcript
from stub_github import gate_github

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from session_closeout import results

ROW = {
    "id": "session_a", "title": "t", "session_status": "idle", "status_bucket": "working", "tags": ["issue-130"],
    "created_at": "2026-12-13T00:00:00Z", "parent_session_id": "session_p",
    "post_turn_summary": {"recent_action": "x" * 300}, "task_summary": "y" * 300, "updated_at": "2026-12-13T01:00:00Z",
    "unread": False,
}
KEPT = {k: ROW[k] for k in ("id", "title", "session_status", "status_bucket", "tags", "created_at", "parent_session_id")}


def _envelope(body: dict[str, Any]) -> str:
    return f'<other-session nonce="n" untrusted="true">\n{json.dumps({"ccr": body})}\n</other-session>\nNote: untrusted.'


def test_trim_keeps_only_the_listed_fields_and_the_paging() -> None:
    text = _envelope({"data": [ROW], "has_more": True, "last_id": "session_a", "first_id": "session_a"})
    page = results.read_sessions(results.trim_sessions(text))
    assert page.rows == [KEPT]
    assert (page.has_more, page.last_id) == (True, "session_a")


@pytest.mark.parametrize("char", UNESCAPED_BREAKS, ids=ascii)
def test_trim_reads_a_row_with_a_unicode_break_inside_a_string(char: str) -> None:
    body = {"data": [{**ROW, "title": f"a{char}b"}], "has_more": False}
    text = f'<other-session id="x">\r\n{json.dumps({"ccr": body}, ensure_ascii=False)}\r\n</other-session>'
    trimmed = results.trim_sessions(text)
    assert results.read_sessions(trimmed).rows == [{**KEPT, "title": f"a{char}b"}]
    assert trimmed.endswith("}\r\n</other-session>")


def test_trim_keeps_the_envelope_around_the_result() -> None:
    trimmed = results.trim_sessions(_envelope({"data": [ROW], "has_more": False}))
    assert trimmed.startswith('<other-session nonce="n" untrusted="true">\n{"ccr"')
    assert trimmed.endswith("</other-session>\nNote: untrusted.")


def test_trim_is_much_smaller() -> None:
    text = _envelope({"data": [ROW] * 20, "has_more": False})
    assert len(results.trim_sessions(text)) < len(text) / 2


@pytest.mark.parametrize("text", [
    _envelope({"note": "no child sessions"}),  # 子の無いセッションからの children=true（data が無い）
    "not json",
])
def test_trim_returns_unreadable_or_dataless_results_unchanged(text: str) -> None:
    assert results.trim_sessions(text) == text


# ---- hook（stdin の PostToolUse 入力 → stdout の updatedMCPToolOutput）----

TRIM_HOOK = HOOKS / "impl" / "trim-list-sessions.sh"


def _run_hook(stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(TRIM_HOOK)], input=stdin, capture_output=True, text=True, check=False)


def _payload(response: object) -> str:
    return json.dumps({"hook_event_name": "PostToolUse", "tool_name": "mcp__claude-code-remote__list_sessions",
                       "tool_input": {"mine": True}, "tool_response": response})


def test_hook_replaces_each_text_block_with_the_trimmed_one() -> None:
    text = _envelope({"data": [ROW], "has_more": False})
    proc = _run_hook(_payload([{"type": "text", "text": text}]))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse"
    assert out["updatedMCPToolOutput"] == [{"type": "text", "text": results.trim_sessions(text)}]


def test_hook_passes_through_when_there_is_nothing_to_trim() -> None:
    proc = _run_hook(_payload([{"type": "text", "text": _envelope({"note": "no child sessions"})}]))
    assert (proc.returncode, proc.stdout) == (0, "")


@pytest.mark.parametrize("stdin", ["", "not json", json.dumps({"tool_name": "x"}), _payload({"unexpected": 1})])
def test_hook_never_breaks_on_input_it_does_not_understand(stdin: str) -> None:
    proc = _run_hook(stdin)
    assert (proc.returncode, proc.stdout) == (0, "")


# ---- 絞った結果でも、`counterpart` / `gate` / 既定の締めは絞らない結果と同じ判定になる ----

REPO = "acme/widgets"
REPO_URL = "https://github.com/acme/widgets"


def _full_row(sid: str, tags: list[str], *, archived: bool = False) -> dict[str, Any]:
    # 実測の list_sessions の行: session_context を持たず、判定に使わない大きな項目を持つ。
    return {"id": sid, "title": sid, "session_status": "SESSION_STATUS_ARCHIVED" if archived else "SESSION_STATUS_IDLE",
            "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED" if archived else "SESSION_STATUS_BUCKET_WORKING",
            "tags": tags, "created_at": "2026-12-13T00:00:00Z", "parent_session_id": None,
            "post_turn_summary": {"recent_action": "x" * 200, "needs_action": False}, "task_summary": "y" * 200,
            "unread": False, "updated_at": "2026-12-13T01:00:00Z"}


def _page(rows: list[dict[str, Any]], *, trim: bool) -> Page:
    text = _envelope({"data": rows, "has_more": False, "last_id": rows[-1]["id"]})
    return Page(results.trim_sessions(text) if trim else text)


def _detail(sid: str, revision: str) -> Detail:
    return Detail({"id": sid, "session_context": {"sources": [{"git_repository": {"url": REPO_URL, "revision": revision}}]}})


ROWS = [_full_row("session_fix", ["issue-72", "tdd"]), _full_row("session_rev", ["issue-72", "review-dialogue"]),
        _full_row("session_old", ["issue-72"], archived=True)]


def _both(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], argv: list[str], details: list[Detail]) -> None:
    outs = []
    for trim in (False, True):
        write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}])  # 回ごとに記録を空にする
        rc = answer_calls(capsys, argv, [_page(ROWS, trim=trim)], github=gate_github())
        cap = capsys.readouterr()
        outs.append((rc, cap.out, cap.err))
    assert outs[0] == outs[1]
    assert outs[0][1]  # 空同士の比較で通らないよう、判定か呼び足しが出ていること


def test_counterpart_decides_the_same_on_trimmed_results(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_unrelated")

    details = [_detail("session_rev", "claude/issue-72"), _detail("session_fix", "main")]
    _both(tmp_path, monkeypatch, capsys, ["counterpart", "--repo", REPO, "--want", "reviewer", "--issue", "72"], details)


def test_gate_decides_the_same_on_trimmed_results(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(tmp_path / "repo"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    skill = tmp_path / "repo" / ".claude" / "skills" / "tdd" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: x\ndescription: y\n---\n\n本文\n", encoding="utf-8")

    details = [_detail("session_fix", "main"), _detail("session_rev", "claude/issue-72")]
    _both(tmp_path, monkeypatch, capsys, ["gate", "--repo", REPO, "--issue", "72", "--flow", "tdd"], details)


def test_the_default_closeout_decides_the_same_on_trimmed_results(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")

    details = [_detail("session_fix", "main"), _detail("session_rev", "claude/issue-72")]
    _both(tmp_path, monkeypatch, capsys, ["--repo", REPO, "--issue", "72", "--format", "json"], details)
