"""PostToolUse hook（`create_session`）の本体: dispatch した子を、issue の記録に残す（#457）。

呼び手（親・子・締め）は記録のことを知らなくてよい。タグの `issue-<番号>` と先頭のフロー語、結果の session id から、`dispatch-record` と同じ書き方で issue にコメントを 1 件書く。
記録の形と書き込みは `dispatch_record.record` の 1 か所（判断 0019）。ここは入力の読みだけを持つ。

書き込み先のリポは、`tool_input.source_url`（dispatch 先のリポ。issue のリポと一致する）から取る。読めなければ `git remote origin`
（hook 本体が `SESSION_CLOSEOUT_REPO_ROOT` に利用側のプロジェクトを渡す）。

- `issue-<番号>` タグが無い呼び出し、入力が読めない、結果に session id が無い（子は作られていない）ときは、何もせず終了コード 0。
- GitHub に書けないときは、黙って成功にせず stderr に出して終了コード 1（hook は non-blocking）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from . import results
from .bundles import repo_from_remote_url
from .dispatch_record import record
from .port import GitHub

_ISSUE_TAG = re.compile(r"issue-([0-9]+)")


def _issue_and_flow(tool_input: Any) -> tuple[int, str] | None:
    tags = tool_input.get("tags") if isinstance(tool_input, dict) else None
    if not isinstance(tags, list) or not tags or not all(isinstance(t, str) for t in tags):
        return None
    for tag in tags[1:]:
        found = _ISSUE_TAG.fullmatch(tag)
        if found:
            return int(found.group(1)), tags[0]
    return None


def _repo(tool_input: Any) -> str | None:
    url = tool_input.get("source_url") if isinstance(tool_input, dict) else None
    if not isinstance(url, str):
        return None
    try:
        return repo_from_remote_url(url)
    except ValueError:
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


def run(stdin: str, make_github: Callable[[str], GitHub]) -> int:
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
    return record(issue, session, flow, make_github, repo=_repo(event.get("tool_input")))
