"""PostToolUse hook（`create_session`）の本体: dispatch した子を、issue の記録に残す（#457）。

呼び手（親・子・締め）は記録のことを知らなくてよい。タグの `issue-<番号>` と先頭のフロー語、結果の session id から、`dispatch-record` と同じ書き方で issue にコメントを 1 件書く。
記録の形と書き込みは `dispatch_record.py` の 1 か所（判断 0019）。ここは入力の読みだけを持つ。

- `issue-<番号>` タグが無い呼び出し、入力が読めない、結果に session id が無い（子は作られていない）ときは、何もせず終了コード 0。
- GitHub に書けないときは、黙って成功にせず stderr に出して終了コード 1（hook は non-blocking）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from . import results
from .dispatch_record import Post
from .dispatch_record import run as record_dispatch

_ISSUE_TAG = re.compile(r"issue-([0-9]+)")


def _issue_and_flow(tool_input: Any) -> tuple[int, str] | None:
    tags = tool_input.get("tags") if isinstance(tool_input, dict) else None
    if not isinstance(tags, list) or not tags or not all(isinstance(t, str) for t in tags):
        return None
    for tag in tags:
        found = _ISSUE_TAG.fullmatch(tag)
        if found and tag != tags[0]:
            return int(found.group(1)), tags[0]
    return None


def _session_id(response: Any) -> str | None:
    text = response if isinstance(response, str) else json.dumps(response)
    try:
        body = results.payload(text)
    except ValueError:
        return None
    for key in ("id", "session_id"):
        if isinstance(body.get(key), str) and body[key].strip():
            return body[key].strip()
    return None


def run(stdin: str, make_post: Callable[[str], Post]) -> int:
    try:
        event = json.loads(stdin)
    except json.JSONDecodeError:
        return 0
    if not isinstance(event, dict):
        return 0
    target = _issue_and_flow(event.get("tool_input"))
    if target is None:
        return 0
    session = _session_id(event.get("tool_response"))
    if session is None:
        return 0
    issue, flow = target
    return record_dispatch(["--issue", str(issue), "--session", session, "--flow", flow], make_post)
