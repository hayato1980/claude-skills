"""呼び手の代役: `session_closeout` の `call` 行に答え、判定が出るまで `rerun` 行の引数で再実行する。

答えは本番と同じ道（セッションの記録に呼び出しと結果が書かれる）で渡す。`counterpart`・`gate`・`self-archive`・既定の締めのテストが共有する。
呼ぶ前に、記録（`write_transcript`。空でよければ conftest の `record`）が要る。
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest

from transcript_fixture import SESSION_ID, bash_call, envelope, tool_call, tool_result

from session_closeout import transcript
from session_closeout.__main__ import main
from session_closeout.loop import EXIT_CALL
from session_closeout.port import GitHub

# 呼び足しが進み続ける不具合で、テストが終わらなくなるのを止める上限。
MAX_TURNS = 50
# 自分の `get_session {}` の既定の答え（親も作成時刻も無い）と、`children=true` の既定の答え（子は無い）。
NO_PARENT: dict[str, Any] = {"id": "session_self", "session_context": {"sources": []}}
NO_CHILDREN: dict[str, Any] = {"has_more": False}


@dataclass(frozen=True)
class Page:
    """`list_sessions(mine=true)` の 1 ページ。渡した順がページの順。`str` は結果の本文そのもの。"""

    result: dict[str, Any] | str


@dataclass(frozen=True)
class Detail:
    """`get_session(session_id=…)` の結果。`id` で引く。`str` は、指す id と本文そのもの。"""

    result: dict[str, Any] | str
    session_id: str = ""

    @property
    def key(self) -> str:
        return self.result["id"] if isinstance(self.result, dict) else self.session_id


@dataclass(frozen=True)
class Children:
    """`list_sessions(children=true)` の結果。"""

    result: dict[str, Any] | str


@dataclass(frozen=True)
class Triggers:
    """`list_triggers` の 1 ページ。渡した順がページの順。"""

    result: dict[str, Any] | str


Answer = Page | Detail | Children | Triggers


def _text(result: dict[str, Any] | str) -> str:
    return result if isinstance(result, str) else envelope(result)


def _page_after(pages: list[dict[str, Any] | str], cursor: str | None, key: str) -> dict[str, Any] | str | None:
    """`cursor` を続きの鍵（`key`）に持つページの次。`cursor` が無ければ最初のページ。"""
    if cursor is None:
        return pages[0] if pages else None
    for page, following in zip(pages, pages[1:]):
        body = page if isinstance(page, dict) else json.loads(page)  # 本文そのもののページは、素の JSON のものだけがたどれる
        if body.get(key) == cursor:
            return following
    return None


def _reply(tool: str, args: dict[str, Any], answers: Sequence[Answer]) -> str | None:
    """頼まれた呼び出しの結果の本文。答えを持っていなければ None。"""
    result: dict[str, Any] | str | None = None
    if tool == "get_session" and not args:
        result = NO_PARENT
    elif tool == "get_session":
        result = next((a.result for a in answers if isinstance(a, Detail) and a.key == args["session_id"]), None)
    elif tool == "list_sessions" and args.get("children"):
        result = next((a.result for a in answers if isinstance(a, Children)), NO_CHILDREN)
    elif tool == "list_sessions":
        result = _page_after([a.result for a in answers if isinstance(a, Page)], args.get("after_id"), "last_id")
    elif tool == "list_triggers":
        result = _page_after([a.result for a in answers if isinstance(a, Triggers)], args.get("cursor"), "next_cursor")
    return None if result is None else _text(result)


def _record(events: list[dict[str, Any]]) -> None:
    with transcript.record(SESSION_ID).open("a", encoding="utf-8") as f:
        f.write("".join(json.dumps(e) + "\n" for e in events))


def answer_calls(capsys: pytest.CaptureFixture[str], argv: list[str], answers: Sequence[Answer] = (), *, github: GitHub | None = None) -> int:
    """`argv` を引数にして `main` を流し、`call` 行に `answers` で応じる。

    判定か失敗が出るか、答えを持たない呼び出しだけになったら終わる。`main` と同じように終了コードを返し、最後の 1 回の出力を
    標準出力・標準エラーに残す（途中の回の出力は残さない）。
    """
    assert os.environ.get("CLAUDE_CODE_SESSION_ID") == SESSION_ID, "先に write_transcript を呼ぶ"
    cursor: list[str] = []
    for turn in range(MAX_TURNS):
        rc = main([*argv, *cursor], github=github)
        cap = capsys.readouterr()

        def last() -> int:
            sys.stdout.write(cap.out)
            sys.stderr.write(cap.err)
            return rc

        if rc != EXIT_CALL:
            return last()
        *calls, rerun = cap.out.splitlines()
        assert rerun.startswith("rerun --cursor "), cap.out
        replies = []
        for line in calls:
            _, tool, raw = line.split(" ", 2)
            call_args = json.loads(raw)
            if (text := _reply(tool, call_args, answers)) is not None:
                replies.append((tool, call_args, text))
        if not replies:
            return last()
        shell = f"{turn}-{len(transcript.record(SESSION_ID).read_bytes())}"  # 同じ記録に何度流しても、呼び出しの id が重ならない
        events = [bash_call(f"b{shell}", " ".join(["session_closeout.sh", *argv, *cursor])), tool_result(f"b{shell}", cap.out)]
        for i, (tool, call_args, text) in enumerate(replies):
            events += [tool_call(tool, f"c{shell}-{i}", call_args), tool_result(f"c{shell}-{i}", text)]
        _record(events)
        cursor = rerun.split()[1:]
    pytest.fail(f"{MAX_TURNS} 回再実行しても判定が出ない")
