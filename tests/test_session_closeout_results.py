"""`session_closeout.results`: MCP の結果の読み取りを 1 か所に置く。封筒・素の JSON・ツールごとの必須キーを表で確かめる。"""

from __future__ import annotations

import json
from typing import Any

import pytest

from session_closeout import results

BODY = {"head": {"ref": "claude/issue-1"}}


def _ccr(body: dict[str, Any]) -> str:
    return json.dumps({"ccr": body}, ensure_ascii=False)


PAYLOAD_SHAPES = {
    "bare json": json.dumps(BODY),
    "ccr line": _ccr(BODY),
    "envelope": f'<other-session id="x">\n  {_ccr(BODY)}\n</other-session>',
    "saved file with wrapper line": f"Output saved\n{_ccr(BODY)}",
    "json string": json.dumps(json.dumps(BODY)),
    "content block array": json.dumps([{"type": "text", "text": json.dumps(BODY)}]),
    "content object": json.dumps({"content": [{"type": "text", "text": json.dumps(BODY)}]}),
    "stdout": json.dumps({"stdout": json.dumps(BODY)}),
    "envelope in a content block": json.dumps([{"type": "text", "text": f'<other-session id="x">\n{_ccr(BODY)}\n</other-session>'}]),
}


@pytest.mark.parametrize("shape", PAYLOAD_SHAPES)
def test_payload_reads_every_shape(shape: str) -> None:
    assert results.payload(PAYLOAD_SHAPES[shape]) == BODY


def test_payload_rejects_unreadable_text() -> None:
    with pytest.raises(ValueError, match="JSON"):
        results.payload("not json")


def _shapes(body: dict[str, Any]) -> dict[str, str]:
    return {"bare": json.dumps(body), "ccr": _ccr(body), "envelope": f'<other-session id="x">\n{_ccr(body)}\n</other-session>'}


@pytest.mark.parametrize("shape", ["bare", "ccr", "envelope"])
def test_read_sessions_reads_rows_and_paging(shape: str) -> None:
    page = results.read_sessions(_shapes({"data": [{"id": "a"}], "has_more": True, "last_id": "a"})[shape])
    assert (page.rows, page.has_more, page.last_id) == ([{"id": "a"}], True, "a")


def test_read_sessions_without_data_is_unreadable_unless_children() -> None:
    text = _ccr({"note": "no child sessions"})
    with pytest.raises(ValueError, match="data キーが無い"):
        results.read_sessions(text)
    assert results.read_sessions(text, children=True).rows == []


def test_read_sessions_names_the_tool_when_unreadable() -> None:
    with pytest.raises(ValueError, match="list_sessions の結果として読めない"):
        results.read_sessions("not json")


@pytest.mark.parametrize("shape", ["bare", "ccr", "envelope"])
def test_read_session_reads_detail(shape: str) -> None:
    body = {"id": "s1", "session_context": {"sources": []}, "title": "t"}
    detail = results.read_session(_shapes(body)[shape])
    assert (detail.id, detail.context, detail.body["title"]) == ("s1", {"sources": []}, "t")


@pytest.mark.parametrize("missing", ["id", "session_context"])
def test_read_session_requires_id_and_context(missing: str) -> None:
    body = {"id": "s1", "session_context": {}}
    del body[missing]
    with pytest.raises(ValueError, match="id / session_context が無い"):
        results.read_session(_ccr(body))


@pytest.mark.parametrize("shape", ["ccr", "envelope"])
def test_read_events_reads_data(shape: str) -> None:
    assert results.read_events(_shapes({"data": [{"a": 1}]})[shape]).data == [{"a": 1}]


def test_read_events_requires_ccr_data() -> None:
    with pytest.raises(ValueError, match="list_events の結果として読めない: ccr.data が無い"):
        results.read_events(_ccr({"note": "x"}))


@pytest.mark.parametrize("shape", ["bare", "ccr", "envelope"])
def test_read_triggers_reads_data_and_cursor(shape: str) -> None:
    page = results.read_triggers(_shapes({"data": [{"name": "n"}], "has_more": True, "next_cursor": "c"})[shape])
    assert (page.data, page.has_more, page.next_cursor) == ([{"name": "n"}], True, "c")


def test_read_triggers_requires_a_data_list() -> None:
    with pytest.raises(ValueError, match="list_triggers の結果として読めない: data の配列が無い"):
        results.read_triggers(_ccr({"data": "x"}))


def test_read_dispatches_by_tool() -> None:
    assert isinstance(results.read("get_session", _ccr({"id": "s", "session_context": {}}), {}), results.SessionDetail)
    assert isinstance(results.read("list_events", _ccr({"data": []}), {}), results.EventsPage)
    assert isinstance(results.read("list_triggers", _ccr({"data": []}), {}), results.TriggersPage)
    # list_sessions は引数の children=true のときだけ data の無い結果を空として読む（#141）。
    assert results.read("list_sessions", _ccr({"note": "x"}), {"children": True}).rows == []  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="data キーが無い"):
        results.read("list_sessions", _ccr({"note": "x"}), {})
    with pytest.raises(ValueError, match="未対応"):
        results.read("archive_session", "{}", {})


def test_read_events_refuses_bare_json() -> None:
    with pytest.raises(ValueError, match="ccr.data が無い"):
        results.read_events(json.dumps({"data": []}))


def test_read_tools_strip_ccr_one_level_only() -> None:
    wrapped = json.dumps({"content": [{"type": "text", "text": _ccr({"data": []})}]})
    with pytest.raises(ValueError, match="data キーが無い"):
        results.read_sessions(wrapped)


STRAY_LINE = 'note\n{"data": []}'


def test_a_stray_json_line_is_read_only_for_get_session() -> None:
    detail = 'wrapper\n{"id": "s1", "session_context": {}}\nend'
    assert results.read_session(detail).id == "s1"
    for read in (results.read_sessions, results.read_events, results.read_triggers):
        with pytest.raises(ValueError, match="の結果として読めない"):
            read(STRAY_LINE)


DETAIL = {"id": "s1", "session_context": {}}


def test_get_session_takes_the_first_readable_brace_line_even_before_a_ccr_line() -> None:
    text = f'{json.dumps({"id": "first", "session_context": {}})}\n{_ccr(DETAIL)}'
    assert results.read_session(text).id == "first"


def test_get_session_skips_a_broken_ccr_line() -> None:
    text = f'{{"ccr": broken\n{json.dumps(DETAIL)}'
    assert results.read_session(text).id == "s1"
    with pytest.raises(ValueError, match="ccr の行が JSON として読めない"):
        results.read_sessions(f'{{"ccr": broken\n{json.dumps({"data": []})}')


@pytest.mark.parametrize("text", [
    '<other-session id="x">\n{"ccr": {"trigger_id": "trig_abc123"}}\n</other-session>',
    '{"ccr": {"trigger": {"id": "trig_abc123"}}}',
    "created trig_abc123 ok",
])
def test_trigger_id_is_read_from_create_trigger_and_send_later_results(text: str) -> None:
    assert results.read_trigger_id(text) == "trig_abc123"


def test_trigger_id_is_none_when_the_result_has_none() -> None:
    assert results.read_trigger_id("ok") is None


# `\n` のほかに `str.splitlines()` が割る文字のうち、JSON の文字列がエスケープせずに含められるもの（#525）。
UNESCAPED_BREAKS = ["\u2028", "\u2029", "\u0085"]


@pytest.mark.parametrize("char", UNESCAPED_BREAKS, ids=ascii)
def test_ccr_line_returns_one_line_even_with_a_unicode_break_inside_a_string(char: str) -> None:
    line = _ccr({"title": f"a{char}b"})
    assert results.ccr_line(f'<other-session id="x">\n  {line}\n</other-session>') == line


@pytest.mark.parametrize("char", UNESCAPED_BREAKS, ids=ascii)
def test_read_session_reads_an_enveloped_detail_with_a_unicode_break_inside_a_string(char: str) -> None:
    body = {"id": "s1", "session_context": {}, "title": f"a{char}b"}
    assert results.read_session(_shapes(body)["envelope"]).body == body
