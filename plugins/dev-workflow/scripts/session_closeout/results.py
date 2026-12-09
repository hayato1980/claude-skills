"""MCP の結果を読む規則を 1 か所に置く（封筒の検出・`ccr` の剥がし・素の JSON・ツールごとの必須キー）。

結果のテキストは次のどれかの形で来る: `<other-session …>` の封筒に包まれた `{"ccr":…}` の 1 行、保存ファイル（ラッパー行つき）、
素の JSON、JSON 文字列、content ブロックの配列、`{"content":[…]}`、`{"stdout":…}`。呼び手はここの `read_*` だけを使う。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

_WRAPPER_KEYS = frozenset({"content", "stdout", "is_error", "type"})


def _unwrap(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return _unwrap(json.loads(value))
        except json.JSONDecodeError:
            return value
    if isinstance(value, list):
        for part in value:
            text = part.get("text") if isinstance(part, dict) else part
            if isinstance(text, str):
                return _unwrap(text)
        return value
    if isinstance(value, dict):
        if "ccr" in value:
            return _unwrap(value["ccr"])
        if value and set(value) <= _WRAPPER_KEYS:
            for key in ("content", "stdout"):
                if key in value:
                    return _unwrap(value[key])
    return value


def _json_line(text: str, *, prefix: str) -> Any | None:
    for line in text.splitlines():
        if line.lstrip().startswith(prefix):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                if prefix == '{"ccr"':
                    raise
    return None


def payload(text: str) -> dict[str, Any]:
    """結果のテキストから本体の dict を取り出す（封筒・`ccr` を剥がす）。読めなければ ValueError。"""
    found = _json_line(text, prefix='{"ccr"')
    if found is None:
        try:
            found = json.loads(text)
        except json.JSONDecodeError:
            found = _json_line(text, prefix="{")
    if found is None:
        raise ValueError("結果として読めない: JSON 行が見つからない")
    body = _unwrap(found)
    if not isinstance(body, dict):
        raise ValueError(f"結果として読めない: オブジェクトではない ({type(body).__name__})")
    return body


@dataclass(frozen=True)
class SessionsPage:
    rows: list[dict[str, Any]]
    has_more: bool
    last_id: str | None


@dataclass(frozen=True)
class SessionDetail:
    id: str
    context: dict[str, Any]
    body: dict[str, Any]


@dataclass(frozen=True)
class EventsPage:
    data: list[Any]


@dataclass(frozen=True)
class TriggersPage:
    data: list[dict[str, Any]]
    has_more: bool
    next_cursor: str | None


def _payload_of(tool: str, text: str) -> dict[str, Any]:
    try:
        return payload(text)
    except ValueError as e:
        raise ValueError(f"{tool} の結果として読めない: {str(e).removeprefix('結果として読めない: ')}") from e


def read_sessions(text: str, *, children: bool = False) -> SessionsPage:
    """`list_sessions` の結果。`data` の無い結果は、子の無いセッションからの `children=true` のときだけ空として読む（#127 / #141）。"""
    body = _payload_of("list_sessions", text)
    if "data" not in body and not children:
        raise ValueError(f"list_sessions の結果として読めない: data キーが無い (keys={sorted(body)})")
    return SessionsPage(rows=body.get("data", []), has_more=bool(body.get("has_more")), last_id=body.get("last_id"))


def read_session(text: str) -> SessionDetail:
    """`get_session` の結果。"""
    body = _payload_of("get_session", text)
    if "id" not in body or "session_context" not in body:
        raise ValueError(f"get_session の結果として読めない: id / session_context が無い (keys={sorted(body)})")
    return SessionDetail(id=body["id"], context=body["session_context"], body=body)


def read_events(text: str) -> EventsPage:
    """`list_events` の結果。"""
    body = _payload_of("list_events", text)
    if "data" not in body:
        raise ValueError("list_events の結果として読めない: ccr.data が無い")
    return EventsPage(data=body["data"])


def read_triggers(text: str) -> TriggersPage:
    """`list_triggers` の結果（封筒つきでも素の JSON でも）。"""
    body = _payload_of("list_triggers", text)
    if not isinstance(body.get("data"), list):
        raise ValueError("list_triggers の結果として読めない: data の配列が無い")
    return TriggersPage(data=body["data"], has_more=bool(body.get("has_more")), next_cursor=body.get("next_cursor"))


Body = SessionsPage | SessionDetail | EventsPage | TriggersPage


def read(tool: str, text: str, args: dict[str, Any]) -> Body:
    """ツール名で読み分ける入口（呼び足しループ用）。`list_sessions` の `children` は呼び出しの引数から取る。"""
    if tool == "list_sessions":
        return read_sessions(text, children=bool(args.get("children")))
    if tool == "get_session":
        return read_session(text)
    if tool == "list_events":
        return read_events(text)
    if tool == "list_triggers":
        return read_triggers(text)
    raise ValueError(f"未対応のツール: {tool}")
