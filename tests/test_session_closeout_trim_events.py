"""`results.trim_events` と hook: `list_events` の結果から、ツールの入出力と計測値を落とす（#609）。"""

from __future__ import annotations

from conftest import HOOKS

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from session_closeout import results
from session_closeout.__main__ import main

USAGE = {"input_tokens": 2, "output_tokens": 17, "cache_read_input_tokens": 95641}
PAGING = {"has_more": True, "first_id": "u1", "last_id": "r1"}


def _event(kind: str, uuid: str, inner: dict[str, Any]) -> dict[str, Any]:
    return {"created_at": "2026-12-23T00:00:00Z", kind: {"uuid": uuid, "internal_anthropic_catchall": inner}}


def _message(content: object, **extra: Any) -> dict[str, Any]:
    return {"message": {"content": content, "role": "x"}, "session_id": "s", "timestamp": "t", **extra}


PROMPT = _event("user", "u1", _message("issue に取り組む", inbound_origin="mcp_create_session", client_platform="ios"))
TOOL_OUTPUT = _event("user", "u2", _message([{"type": "tool_result", "tool_use_id": "toolu_1", "content": "x" * 500}],
                                            tool_use_result={"stdout": "x" * 500}))
INJECTED = _event("user", "u3", _message([{"type": "text", "text": "Base directory for this skill: " + "y" * 500}], isSynthetic=True))
# サブエージェントへの指示。`isSynthetic` は付かず、`parent_tool_use_id` などが付く。
DELEGATED = _event("user", "u4", _message("You are the Spec axis of a code review", parent_tool_use_id="toolu_2",
                                          agent_id="a4b3", subagent_type="general-purpose"))
THINKING = _event("assistant", "a1", _message([{"type": "thinking", "thinking": "", "signature": "z" * 500}]))
REPLY = _event("assistant", "a2", {**_message([{"type": "text", "text": "直しました"},
                                               {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]),
                                   "request_id": "req_1", "wire_tool_inputs": {"toolu_1": {"command": "ls"}}})
REPLY["assistant"]["internal_anthropic_catchall"]["message"]["usage"] = USAGE
END = _event("result", "r1", {"subtype": "success", "is_error": False, "result": "完了", "stop_reason": "end_turn",
                              "terminal_reason": "completed", "api_error_status": None, "usage": USAGE, "duration_ms": 104374,
                              "modelUsage": {"m": USAGE}, "permission_denials": []})
EVENTS = [PROMPT, TOOL_OUTPUT, INJECTED, DELEGATED, THINKING, REPLY, END]


def _envelope(body: dict[str, Any]) -> str:
    return f'<other-session nonce="n" untrusted="true">\nDATA.\n    {json.dumps({"ccr": body}, ensure_ascii=False)}\n</other-session nonce="n">'


def test_trim_keeps_the_texts_and_how_the_turn_ended_with_ids_times_and_paging() -> None:
    page = results.trim_events(_envelope({"data": EVENTS, **PAGING}))
    body = json.loads(results.ccr_line(page) or "")["ccr"]
    assert body == {**PAGING, "data": [
        _event("user", "u1", {"inbound_origin": "mcp_create_session", "message": {"content": "issue に取り組む"}}),
        _event("assistant", "a2", {"message": {"content": [{"type": "text", "text": "直しました"}]}}),
        _event("result", "r1", {"subtype": "success", "is_error": False, "result": "完了", "stop_reason": "end_turn",
                                "terminal_reason": "completed"}),
    ]}
    assert page.startswith('<other-session nonce="n" untrusted="true">\nDATA.\n    {"ccr"')
    assert page.endswith('\n</other-session nonce="n">')


UNEXPECTED = [
    "not json",
    _envelope({"note": "data が無い"}),
    _envelope({"data": [PROMPT, "文字列のイベント"]}),
    _envelope({"data": [{"type": "user", "message": {"content": "種類のキーを持たない形"}}]}),
    _envelope({"data": [{"created_at": "t", "user": {"uuid": "u", "message": {"content": "catchall が無い"}}}]}),
    _envelope({"data": [_event("assistant", "a", {"text": "message が無い"})]}),
    _envelope({"data": [_event("user", "u", _message({"text": "content が配列でも文字列でもない"}))]}),
    "Error: result (363,947 characters) exceeds maximum allowed tokens. Output has been saved to /tmp/x.txt.",
]


@pytest.mark.parametrize("text", UNEXPECTED)
def test_trim_returns_an_unexpected_shape_unchanged(text: str) -> None:
    assert results.trim_events(text) == text


def test_trim_drops_the_kinds_the_retro_does_not_read_and_keeps_the_paging_of_an_emptied_page() -> None:
    events = [_event("system", "s1", {"subtype": "init"}), _event("env_manager_log", "e1", {}),
              {"created_at": "t", "internal_anthropic_catchall": {"type": "compaction"}}]
    body = json.loads(results.ccr_line(results.trim_events(_envelope({"data": events, **PAGING}))) or "")["ccr"]
    assert body == {"data": [], **PAGING}


# ---- hook（stdin の PostToolUse 入力 → stdout の updatedMCPToolOutput）----

TRIM_HOOK = HOOKS / "impl" / "trim-list-events.sh"
TOOL = "mcp__claude-code-remote__list_events"


def _run_hook(response: object, tool: str = TOOL, kinds: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    tool_input = {} if kinds is None else {"kinds": kinds}
    stdin = json.dumps({"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": tool_input, "tool_response": response})
    return subprocess.run(["bash", str(TRIM_HOOK)], input=stdin, capture_output=True, text=True, check=False)


def test_hook_replaces_each_text_block_with_the_trimmed_one() -> None:
    text = _envelope({"data": EVENTS, **PAGING})
    proc = _run_hook([{"type": "text", "text": text}])
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out == {"hookEventName": "PostToolUse", "updatedMCPToolOutput": [{"type": "text", "text": results.trim_events(text)}]}
    assert len(proc.stdout) < len(text) / 2


@pytest.mark.parametrize("response", [
    [{"type": "text", "text": text}] for text in UNEXPECTED
] + [UNEXPECTED[-1], {"unexpected": 1}, []])
def test_hook_says_nothing_on_a_response_it_does_not_understand(response: object) -> None:
    proc = _run_hook(response)
    assert (proc.returncode, proc.stdout) == (0, "")


def test_hook_leaves_a_result_only_call_whole_for_the_token_measurement() -> None:
    proc = _run_hook([{"type": "text", "text": _envelope({"data": [END]})}], kinds=["result"])
    assert (proc.returncode, proc.stdout) == (0, "")


def test_hook_trims_a_call_that_reads_results_with_the_texts() -> None:
    proc = _run_hook([{"type": "text", "text": _envelope({"data": [END]})}], kinds=["assistant", "result"])
    assert "usage" not in proc.stdout and "updatedMCPToolOutput" in proc.stdout


def test_hook_leaves_other_tools_alone() -> None:
    proc = _run_hook([{"type": "text", "text": _envelope({"data": EVENTS})}], tool="mcp__claude-code-remote__get_event")
    assert (proc.returncode, proc.stdout) == (0, "")


# ---- 絞った結果でも、`events` は絞らない結果と同じ行を出す ----

FAILED_END = _event("result", "r2", {"subtype": "error_during_execution", "is_error": True, "result": None, "errors": ["落ちた"]})


def test_events_prints_the_same_lines_from_the_trimmed_result(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = _envelope({"data": [*EVENTS, FAILED_END], **PAGING})
    outs = []
    for name, dumped in (("full.txt", text), ("trimmed.txt", results.trim_events(text))):
        (tmp_path / name).write_text(dumped, encoding="utf-8")
        assert main(["events", str(tmp_path / name)]) == 0
        outs.append(capsys.readouterr().out.splitlines())
    assert outs[0] == outs[1] == ["[user] issue に取り組む", "直しました", "[result success is_error=false] 完了",
                                  "[result error_during_execution is_error=true] None"]
