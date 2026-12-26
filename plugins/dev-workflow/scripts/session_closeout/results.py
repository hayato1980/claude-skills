"""MCP の結果を読む規則を 1 か所に置く（封筒の検出・`ccr` の剥がし・素の JSON・ツールごとの必須キー）。

結果のテキストは次のどれかの形で来る: `<other-session …>` の封筒に包まれた `{"ccr":…}` の 1 行、保存ファイル（ラッパー行つき）、
素の JSON、JSON 文字列、content ブロックの配列、`{"content":[…]}`、`{"stdout":…}`。`read` が読み分けるツールの結果は `read_*` で読む。`payload` は形を問わない広い読み取りで、本体の dict だけを取り出す。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

_TRIGGER_ID = re.compile(r"trig_[A-Za-z0-9]+")
_WRAPPER_KEYS = frozenset({"content", "stdout", "is_error", "type"})


def _unwrap(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return _unwrap(json.loads(value))
        except json.JSONDecodeError:
            line = ccr_line(value)  # content ブロックの中の `<other-session …>` の封筒
            return value if line is None else _unwrap(json.loads(line))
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


def _json_lines(text: str) -> list[str]:
    """JSON の行を読むための行の割り方。`\\n` だけで割る（JSON の文字列は U+2028 などを素で含むので、`splitlines` は使わない）。"""
    return text.split("\n")


def _is_ccr_line(line: str) -> bool:
    return line.lstrip().startswith('{"ccr"')


def ccr_line(text: str) -> str | None:
    """`{"ccr"` で始まる最初の行（字下げは外す）。JSON として読めなければ ValueError。無ければ None。"""
    for line in _json_lines(text):
        if _is_ccr_line(line):
            json.loads(line)
            return line.strip()
    return None


def _first_json_line(text: str) -> Any | None:
    for line in _json_lines(text):
        if line.lstrip().startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None


def _found(text: str, tool: str, *, any_json_line: bool = False) -> Any:
    """`{"ccr":…}` の行、無ければ全文の JSON。

    `any_json_line`（get_session だけ。旧 `_detail_body` の規則）のときは、`ccr` 行を特別扱いせず、`{` で始まる最初の読める行 → 全文の順に読む。
    """
    unreadable = f"{tool} の結果として読めない" if tool else "結果として読めない"
    if any_json_line:
        found = _first_json_line(text)
        if found is not None:
            return found
    else:
        try:
            line = ccr_line(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"{unreadable}: ccr の行が JSON として読めない ({e})") from e
        if line is not None:
            return json.loads(line)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"{unreadable}: JSON 行が見つからない ({e})") from e


def _body(text: str, tool: str, *, any_json_line: bool = False) -> dict[str, Any]:
    """`ccr` を 1 段だけ剥がした本体。"""
    found = _found(text, tool, any_json_line=any_json_line)
    body = found.get("ccr", found) if isinstance(found, dict) else None
    if not isinstance(body, dict):
        raise ValueError(f"{tool} の結果として読めない: オブジェクトではない")
    return body


def payload(text: str) -> dict[str, Any]:
    """どの形の結果（content ブロック・JSON 文字列・`stdout` も含む）からでも本体の dict を取り出す。読めなければ ValueError。

    `read` が読み分ける `read_*` は、この広い規則を使わず `ccr` を 1 段だけ剥がす。
    """
    try:
        found = _found(text, "")
    except ValueError:
        found = _first_json_line(text)
        if found is None:
            raise
    body = _unwrap(found)
    if not isinstance(body, dict):
        raise ValueError(f"結果として読めない: オブジェクトではない ({type(body).__name__})")
    return body


# `list_sessions` の行に残す項目の正本（#130）。hook はこれを呼ぶだけで、一覧を自分では持たない（判断 0008 / 0016）。
# `title` は `--format json` の承認表が出すので残す。`session_context` は行に載らない（`get_session` にだけ載る）ので入れない。
SESSION_ROW_KEYS = ("id", "title", "session_status", "status_bucket", "tags", "created_at", "parent_session_id")


def _with_rows(body: Any, row: Callable[[Any], list[Any]]) -> dict[str, Any]:
    """`data` の配列だけを `row` で作り直した本体。`data` の配列が無ければ ValueError。"""
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise ValueError("data の配列が無い")
    return {**body, "data": [kept for item in body["data"] for kept in row(item)]}


def _rewrite_ccr(text: str, rewrite: Callable[[Any], dict[str, Any]]) -> str:
    """`ccr` の行の本体だけを `rewrite` で作り直した文字列にする。封筒は残す。

    絞れない結果（読めない・`ccr` の行が無い・`rewrite` が ValueError）は、情報を落とさないよう変えずに返す。
    """
    out: list[str] = []
    trimmed = False
    for line in _json_lines(text):
        if not trimmed and _is_ccr_line(line):
            try:
                found = json.loads(line)
                body = rewrite(found.get("ccr") if isinstance(found, dict) else None)
            except ValueError:
                return text
            indent = line[: len(line) - len(line.lstrip())]
            ending = line[len(line.rstrip("\r")):]
            line = indent + json.dumps({"ccr": body}, ensure_ascii=False) + ending
            trimmed = True
        out.append(line)
    return "\n".join(out) if trimmed else text


def _trim_data(text: str, row: Callable[[Any], list[Any]]) -> str:
    """`ccr` の行の `data` だけを `row` で作り直した同じ形の文字列にする。封筒と `data` 以外の項目は残す。

    `row` は 1 件を、残す 0 件か 1 件のリストにする。想定外の形なら ValueError。
    """
    return _rewrite_ccr(text, lambda body: _with_rows(body, row))


def trim_sessions(text: str) -> str:
    """`list_sessions` の結果を、`SESSION_ROW_KEYS` の項目だけにする。"""
    return _trim_data(text, lambda r: [{k: r[k] for k in SESSION_ROW_KEYS if k in r} if isinstance(r, dict) else r])


# `list_triggers` の予約に残す項目の正本（#318）。予約の prompt は `derived_state` の下など置き場が 1 つではないので、落とす項目ではなく残す項目を並べる。
TRIGGER_ROW_KEYS = ("id", "name", "enabled", "persistent_session_id", "next_run_at", "cron_expression", "run_once_at",
                    "created_at", "ended_reason", "suspension_reason", "last_run")
TRIGGERS_NOTE = "各予約の prompt などを落とした。全文は get_trigger で trigger_id を指定して 1 件ずつ読める。"


def trim_triggers(text: str) -> str:
    """`list_triggers` の結果の予約を `TRIGGER_ROW_KEYS` の項目だけにし、落としたことを `note` に書く。

    実測の結果は素の JSON。`ccr` の封筒つきも同じに絞る。落とすものが無い・絞れない結果は変えずに返す。
    """
    dropped = False

    def row(trigger: Any) -> list[Any]:
        nonlocal dropped
        if not isinstance(trigger, dict):
            raise ValueError("予約がオブジェクトではない")
        dropped = dropped or bool(set(trigger) - set(TRIGGER_ROW_KEYS))
        return [{k: trigger[k] for k in TRIGGER_ROW_KEYS if k in trigger}]

    def rewrite(body: Any) -> dict[str, Any]:
        new = _with_rows(body, row)
        return {"note": TRIGGERS_NOTE, **new} if dropped else new

    if any(_is_ccr_line(line) for line in _json_lines(text)):
        trimmed = _rewrite_ccr(text, rewrite)
    else:
        try:
            trimmed = json.dumps(rewrite(json.loads(text)), ensure_ascii=False)
        except ValueError:
            return text
    return trimmed if dropped else text


# `list_events` の結果に残すものの正本（#609）。振り返りに使う文とターンの終わり方だけを残し、ツールの入出力と計測値は落とす。
RESULT_EVENT_KEYS = ("subtype", "is_error", "result", "stop_reason", "terminal_reason", "api_error_status", "errors")
# イベントの中身を載せるキー。`events` も読む。
CATCHALL_KEY = "internal_anthropic_catchall"
# 1 件のイベントは、`created_at` と、この中の 1 つのキー（種類）を持つ。`other` の種類だけは `CATCHALL_KEY` が直に載る。
EVENT_KINDS = frozenset({"user", "assistant", "result", "system", "env_manager_log", "control_request", "control_response",
                         "keep_alive", "stream_event", "tool_progress", "tool_use_summary", "rate_limit_event",
                         CATCHALL_KEY})


def texts_of(content: Any) -> list[str] | None:
    """message の content（文字列か、パーツの配列）にある文。どちらでもない形は None。"""
    if isinstance(content, str):
        return [content]
    if isinstance(content, list) and all(isinstance(part, dict) for part in content):
        return [part["text"] for part in content if part.get("type") == "text"]
    return None


def _text_content(content: Any) -> str | list[dict[str, Any]]:
    texts = texts_of(content)
    if texts is None:
        raise ValueError("message の content の形が想定と違う")
    return content if isinstance(content, str) else [{"type": "text", "text": text} for text in texts]


def is_injected(inner: dict[str, Any]) -> bool:
    """`user` のイベントの中身が、セッションの外から届いた文でないか。`isSynthetic` はハーネスが足した文（スキルの本文など）、`parent_tool_use_id` があるのはサブエージェントへの指示。
    偽になる文はオーナーの発言とは限らない（他セッションや予約から届いた文も偽）。"""
    return bool(inner.get("isSynthetic") or inner.get("parent_tool_use_id"))


def _trim_inner(kind: str, inner: dict[str, Any]) -> dict[str, Any] | None:
    """残すものが無ければ None。"""
    if kind == "result":
        return {k: inner[k] for k in RESULT_EVENT_KEYS if inner.get(k) is not None}
    message = inner.get("message")
    if not isinstance(message, dict):
        raise ValueError(f"{kind} のイベントに message が無い")
    content = _text_content(message.get("content"))
    if not content or (kind == "user" and is_injected(inner)):
        return None
    origin = {"inbound_origin": inner["inbound_origin"]} if "inbound_origin" in inner else {}
    return {**origin, "message": {"content": content}}


def _trim_event(event: Any) -> list[Any]:
    kinds = sorted(set(event) - {"created_at"}) if isinstance(event, dict) else []
    if len(kinds) != 1 or kinds[0] not in EVENT_KINDS:
        raise ValueError(f"イベントの形が想定と違う: {kinds}")
    kind = kinds[0]
    if kind not in ("user", "assistant", "result"):
        return []
    body = event[kind]
    inner = body.get(CATCHALL_KEY) if isinstance(body, dict) else None
    if not isinstance(inner, dict):
        raise ValueError(f"{kind} のイベントに {CATCHALL_KEY} が無い")
    kept = _trim_inner(kind, inner)
    if kept is None:
        return []
    ident = {"uuid": body["uuid"]} if "uuid" in body else {}
    when = {"created_at": event["created_at"]} if "created_at" in event else {}
    return [{**when, kind: {**ident, CATCHALL_KEY: kept}}]


def measures_usage(tool_input: Any) -> bool:
    """`result` だけを頼む `list_events` は、トークン使用量の測定の読み方なので絞らない（`docs/research/review-token-remeasure-2026-12.md`）。"""
    return isinstance(tool_input, dict) and tool_input.get("kinds") == ["result"]


def trim_events(text: str) -> str:
    """`list_events` の結果を、ユーザーとアシスタントの文・`result` の終わり方と最終テキスト・イベントの id と時刻だけにする。

    残すものが無いイベントは丸ごと落とす。`first_id` / `last_id` / `has_more` は残すので、ページ送りは変わらない。
    """
    return _trim_data(text, _trim_event)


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

    @property
    def continues(self) -> bool:
        return self.has_more or bool(self.next_cursor)


def read_sessions(text: str, *, children: bool = False) -> SessionsPage:
    """`list_sessions` の結果。`data` の無い結果は、子の無いセッションからの `children=true` のときだけ空として読む（#127 / #141）。
    それ以外で読まないのは、取り違えた結果や壊れた一覧を「空の最終ページ」と読まないため。行の `id` もここで確かめる。"""
    body = _body(text, "list_sessions")
    if "data" not in body and not children:
        raise ValueError(f"list_sessions の結果として読めない: data キーが無い (keys={sorted(body)})")
    rows = body.get("data", [])
    for row in rows:
        if "id" not in row:
            raise ValueError(f"list_sessions の行に id が無い: {sorted(row)}")
    return SessionsPage(rows=rows, has_more=bool(body.get("has_more")), last_id=body.get("last_id"))


def read_session(text: str) -> SessionDetail:
    """`get_session` の結果。"""
    body = _body(text, "get_session", any_json_line=True)
    if "id" not in body or "session_context" not in body:
        raise ValueError(f"get_session の結果として読めない: id / session_context が無い (keys={sorted(body)})")
    return SessionDetail(id=body["id"], context=body["session_context"], body=body)


def read_events(text: str) -> EventsPage:
    """`list_events` の結果（`ccr` の封筒が必須。素の JSON は読まない）。"""
    found = _found(text, "list_events")
    body = found.get("ccr") if isinstance(found, dict) else None
    if not isinstance(body, dict) or "data" not in body:
        raise ValueError("list_events の結果として読めない: ccr.data が無い")
    return EventsPage(data=body["data"])


def read_triggers(text: str) -> TriggersPage:
    """`list_triggers` の結果（封筒つきでも素の JSON でも）。"""
    body = _body(text, "list_triggers")
    if not isinstance(body.get("data"), list):
        raise ValueError("list_triggers の結果として読めない: data の配列が無い")
    return TriggersPage(data=body["data"], has_more=bool(body.get("has_more")), next_cursor=body.get("next_cursor"))


@dataclass(frozen=True)
class TriggerDetail:
    """`get_trigger` の結果（#152 で実測。`{"trigger": {id, ended_reason, last_run: {status, …}, …}}`）。読むのは `last_run.status` と `ended_reason`。"""

    id: str | None
    last_run: dict[str, Any]
    ended_reason: str | None


def read_trigger(text: str) -> TriggerDetail:
    """`get_trigger` の結果（封筒つきでも素の JSON でも。`{"trigger": {…}}` の入れ子も読む）。"""
    body = _body(text, "get_trigger")
    inner = body.get("trigger")
    if isinstance(inner, dict):
        body = inner
    last_run = dict(body["last_run"]) if isinstance(body.get("last_run"), dict) else {}
    if isinstance(last_run.get("status"), str):  # 実測: `ROUTINE_RUN_STATUS_SUCCEEDED`。接頭辞を外して `SUCCEEDED` / `FAILED` で比べる
        last_run["status"] = last_run["status"].removeprefix("ROUTINE_RUN_STATUS_")
    return TriggerDetail(id=body.get("id"), last_run=last_run, ended_reason=body.get("ended_reason") or None)


def read_trigger_id(text: str) -> str | None:
    """`create_trigger` / `send_later` の結果の、今張った予約の id（`trig_…`）。読めなければ None。

    `send_later` の結果は、他の予約を `other_reminders` に先に並べ、自分の id を最上位の `trigger_id` に置く。最初に見つかった `trig_…` は自分の id とは限らない。
    """
    try:
        body: dict[str, Any] | None = payload(text)
    except ValueError:
        body = None
    if body is not None:
        trigger = body.get("trigger")
        for candidate in (body.get("trigger_id"), trigger.get("id") if isinstance(trigger, dict) else None):
            if isinstance(candidate, str) and _TRIGGER_ID.fullmatch(candidate):
                return candidate
    if "other_reminders" in text:  # 他の予約の id が混ざる結果は、先頭の一致を自分の id とみなさない
        return None
    found = _TRIGGER_ID.search(text)
    return found.group(0) if found else None


def read_fire_at(text: str) -> datetime | None:
    """`send_later` の結果の起動時刻（`fire_at`、UTC）。読めなければ None。"""
    try:
        value = payload(text).get("fire_at")
        return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else None
    except ValueError:
        return None


Body = SessionsPage | SessionDetail | EventsPage | TriggersPage | TriggerDetail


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
    if tool == "get_trigger":
        return read_trigger(text)
    raise ValueError(f"未対応のツール: {tool}")
