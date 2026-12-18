"""`counterpart` と `gate` と既定の締め（`__main__._solve`）が共有する、`list_sessions` のページ読みと `get_session` の補完。

足りない結果は `Ask` を投げて頼む（→ loop.py）。ページの読み方・詳細の引き方の規則はここの 1 か所に置く。
"""

from __future__ import annotations

from datetime import datetime

from . import results as results_mod
from .bundles import LIST_SESSIONS_LIMIT, Page, Session, SourceRef, page_from, session_from, should_stop
from .loop import Ask, Need, Results


def read_pages(results: Results, since: datetime | None, limit: int = LIST_SESSIONS_LIMIT) -> list[Page]:
    """`list_sessions` のページを、続きが要らなくなるまで先頭から順に読む。足りなければ `Ask`。"""
    pages: list[Page] = []
    args: dict[str, object] = {"mine": True, "limit": limit}
    while True:
        need = Need("list_sessions", dict(args))
        body = results.get(need)
        if body is None:
            raise Ask([need])
        assert isinstance(body, results_mod.SessionsPage)
        pages.append(page_from(body))
        if not pages[-1].has_more or should_stop(pages, since):
            return pages
        if pages[-1].last_id is None:
            raise ValueError("続きがあるのに last_id が無い")
        args["after_id"] = pages[-1].last_id


def read_details(results: Results, sessions: list[Session]) -> dict[str, SourceRef]:
    """候補ごとに `get_session` の結果から（repo, revision）を引く。1 件でも足りなければ、足りない分をまとめて `Ask`。"""
    details: dict[str, SourceRef] = {}
    missing: list[Need] = []
    for s in sessions:
        need = Need("get_session", {"session_id": s.id})
        body = results.get(need)
        if body is None:
            missing.append(need)
            continue
        assert isinstance(body, results_mod.SessionDetail)
        d = session_from(body)
        details[d.id] = SourceRef(d.repo_url, d.revision)
    if missing:
        raise Ask(missing)
    return details


def read_statuses(results: Results, ids: list[str]) -> dict[str, str]:
    """記録された id ごとに `get_session` の `session_status` を引く。1 件でも足りなければ、足りない分をまとめて `Ask`。"""
    statuses: dict[str, str] = {}
    missing: list[Need] = []
    for sid in ids:
        need = Need("get_session", {"session_id": sid})
        body = results.get(need)
        if body is None:
            missing.append(need)
            continue
        assert isinstance(body, results_mod.SessionDetail)
        statuses[sid] = body.body.get("session_status", "")
    if missing:
        raise Ask(missing)
    return statuses
