"""`counterpart` と `gate` と既定の締め（`closeout._solve`）が共有する、セッションの束の取り方。

入口は 2 つ。ページを読んで束ねる `read_bundles`（呼び手の違いは `Policy` で宣言して渡す）と、id を指して `get_session` で引く `read_sessions`（`gate` の記録の経路）。
足りない結果は `Ask` を投げて頼む（→ loop.py）。ページの読み方・詳細の引き方・束の確かめ方の規則はここの 1 か所に置く。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from . import results as results_mod
from .bundles import (LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS, Grouping, Page, Session, SourceRef, fill_session_context,
                      forget_context, group, is_truncated, page_from, session_from, should_stop, validate_buckets)
from .loop import Ask, Need, Results


@dataclass(frozen=True)
class Policy:
    """束の取り方の 4 つの違い。呼び手が宣言して渡す。"""

    trust_row_context: bool  # False: 行の `session_context` を信じず、候補ごとに `get_session` で確かめる（`counterpart`: 相手の判定は行の値で決めない）
    check_buckets: bool  # True: 生きた行の `status_bucket` が既知かを確かめる（判定表に使う経路。`counterpart` は bucket を読まない）
    report_truncation: bool  # True: 打ち切ったことを `Grouping.truncated_after` に載せる（締めだけ。表に「打ち切り」と出す）
    limit: int = LIST_SESSIONS_LIMIT  # `list_sessions` の `limit`（締めは全ページを読むので大きく取る）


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


def read_bundles(results: Results, since: datetime | None, *, policy: Policy, self_id: str | None, issues: set[int] | None, repo: str,
                 prs: set[int] | None = None) -> Grouping:
    """ページを読み、`session_context` を補い、確かめた束（`Grouping`）を返す。打ち切ったかどうかは `Grouping.truncated_after`。足りなければ `Ask`。"""
    pages = read_pages(results, since, limit=policy.limit)
    if policy.check_buckets:
        validate_buckets(pages)
    truncated_after = STOP_AFTER_ARCHIVED_SESSIONS if policy.report_truncation and is_truncated(pages, STOP_AFTER_ARCHIVED_SESSIONS) else None
    if not policy.trust_row_context:
        pages = forget_context(pages)
    grouping = group(pages, self_id, issues, repo, truncated_after=truncated_after, prs=prs)
    if grouping.needs_context:
        pages = fill_session_context(pages, _read_details(results, grouping.needs_context))
        grouping = group(pages, self_id, issues, repo, truncated_after=truncated_after, prs=prs)
    return grouping


def read_sessions(results: Results, ids: list[str]) -> dict[str, Session]:
    """id ごとに `get_session` の結果を引く（頼んだ id がキー。`status`・`revision` を持つので、役割は束と同じく revision で決められる。`gate` の記録の経路）。1 件でも足りなければ、足りない分をまとめて `Ask`。"""
    found: dict[str, Session] = {}
    missing: list[Need] = []
    for sid in ids:
        need = Need("get_session", {"session_id": sid})
        body = results.get(need)
        if body is None:
            missing.append(need)
            continue
        assert isinstance(body, results_mod.SessionDetail)
        found[sid] = session_from(body)
    if missing:
        raise Ask(missing)
    return found


def _read_details(results: Results, sessions: list[Session]) -> dict[str, SourceRef]:
    """候補ごとに `get_session` の結果から（repo, revision）を引く。"""
    return {sid: SourceRef(d.repo_url, d.revision) for sid, d in read_sessions(results, [s.id for s in sessions]).items()}
