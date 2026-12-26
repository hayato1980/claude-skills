"""PostToolUse hook（`list_triggers`）: 各予約の prompt を、会話に載る前に落とす（#318）。

結果の形は 2026-12-26 の実測: `ccr` の封筒の無い素の JSON で、prompt は `derived_state.prompt` にある。
"""

from __future__ import annotations

from call_answerer import Triggers, answer_calls
from conftest import HOOKS
from transcript_fixture import write_transcript

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from session_closeout import results

PROMPT = "予約の長い指示文。" * 200
ROW: dict[str, Any] = {
    "id": "trig_a", "name": "[往復] PR #95 チェックイン 2/4", "cron_expression": "", "enabled": True,
    "next_run_at": "2026-12-26T05:44:00Z", "run_once_at": "2026-12-26T05:44:00Z", "created_at": "2026-12-26T05:33:41Z",
    "persistent_session_id": "session_me", "ended_reason": "", "suspension_reason": "",
    "creator": {"account_uuid": "00000000-0000-0000-0000-000000000000"},
    "derived_state": {"folders_state": "FOLDERS_STATE_NONE", "folders": [], "prompt": PROMPT, "model": ""},
}

TRIM_HOOK = HOOKS / "impl" / "trim-list-triggers.sh"


def _run_hook(response: object) -> subprocess.CompletedProcess[str]:
    stdin = json.dumps({"hook_event_name": "PostToolUse", "tool_name": "mcp__claude-code-remote__list_triggers",
                        "tool_input": {"enabled": True, "limit": 100}, "tool_response": response})
    return subprocess.run(["bash", str(TRIM_HOOK)], input=stdin, capture_output=True, text=True, check=False)


def _trimmed_text(text: str) -> str:
    proc = _run_hook([{"type": "text", "text": text}])
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse"
    [block] = out["updatedMCPToolOutput"]
    return block["text"]


def test_hook_drops_the_prompt_and_keeps_what_identifies_the_trigger() -> None:
    trimmed = _trimmed_text(json.dumps({"data": [ROW], "has_more": True, "next_cursor": "CUR1"}, ensure_ascii=False))
    body = json.loads(trimmed)
    assert "予約の長い指示文" not in trimmed
    [row] = body["data"]
    kept = ("id", "name", "enabled", "persistent_session_id", "next_run_at", "run_once_at")
    assert {k: row[k] for k in kept} == {k: ROW[k] for k in kept}
    assert (body["has_more"], body["next_cursor"]) == (True, "CUR1")


def test_hook_says_the_prompt_was_dropped_and_how_to_read_it() -> None:
    note = json.loads(_trimmed_text(json.dumps({"data": [ROW], "has_more": False})))["note"]
    assert "prompt" in note and "get_trigger" in note and "trigger_id" in note


def test_hook_drops_the_prompt_inside_the_envelope_too() -> None:
    body = json.dumps({"ccr": {"data": [ROW], "has_more": False}}, ensure_ascii=False)
    trimmed = _trimmed_text(f'<other-session nonce="n" untrusted="true">\n{body}\n</other-session>')
    assert "予約の長い指示文" not in trimmed
    assert trimmed.startswith('<other-session nonce="n" untrusted="true">\n{"ccr"') and trimmed.endswith("\n</other-session>")


@pytest.mark.parametrize("text", [
    json.dumps({"data": [], "has_more": False}),  # 落とすものが無い
    json.dumps({"data": [{"id": "trig_a", "name": "n"}], "has_more": False}),
    json.dumps({"error": "boom"}),  # data が無い
    json.dumps({"data": ["想定外"], "has_more": False}),
    "not json",
])
def test_hook_passes_through_when_there_is_nothing_to_trim(text: str) -> None:
    proc = _run_hook([{"type": "text", "text": text}])
    assert (proc.returncode, proc.stdout) == (0, "")


# ---- 絞った結果でも、`self-archive` は絞らない結果と同じ判定と呼び足しを出す ----

def _self_archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
                  pages: list[dict[str, Any]], *, trim: bool) -> tuple[int, str]:
    write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}])  # 回ごとに記録を空にする
    texts = [json.dumps(page, ensure_ascii=False) for page in pages]
    if trim:
        texts = [results.trim_triggers(text) for text in texts]
    rc = answer_calls(capsys, ["self-archive", "--pr", "95"], [Triggers(text) for text in texts])
    return rc, capsys.readouterr().out


@pytest.mark.parametrize(("pages", "verdict"), [
    ([{"data": [ROW], "has_more": False}], "archive-self"),
    ([{"data": [{**ROW, "name": "来週の dispatch"}], "has_more": False}], "keep-self 来週の dispatch"),
    ([{"data": [ROW], "has_more": True, "next_cursor": "CUR1"},
      {"data": [{**ROW, "name": "来週の dispatch"}], "has_more": False}], "keep-self 来週の dispatch"),
    ([{"data": [ROW], "has_more": True, "next_cursor": "CUR1"}], 'call list_triggers {"enabled":true,"limit":100,"cursor":"CUR1"}'),
])
def test_self_archive_decides_the_same_on_trimmed_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str],
                                                          pages: list[dict[str, Any]], verdict: str) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")
    full = _self_archive(tmp_path, monkeypatch, capsys, pages, trim=False)
    assert _self_archive(tmp_path, monkeypatch, capsys, pages, trim=True) == full
    assert full[1].splitlines()[0] == verdict
