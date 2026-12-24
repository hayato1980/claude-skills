"""`counterpart` と `gate` と既定の締め（`closeout._solve`）が共有する、セッションの引き方。

入口は 2 つ。ページを読んで束ねる `read_bundles`（呼び手の違いは引数で渡す）と、id を指して `get_session` で引く `read_session_details`
（`counterpart` が親・子を確かめるときと、`gate`）。
後者はページを読まず指した id だけを引き、`group` が行に課す絞り込み（issue / PR のタグ・リポ・アーカイブ・自分の除外）は掛けない。
要る呼び手が掛ける（`counterpart` は引いた詳細を `group` に通し、`gate` は通さない。判断 0019）。足りない結果は `Ask` を投げて頼む（→ loop.py）。ページの読み方・詳細の引き方・束の確かめ方の規則はここの 1 か所に置く。
"""

from __future__ import annotations

from datetime import datetime

from . import results as results_mod
from .bundles import (LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS, TRUNCATED, Grouping, Page, Session, SourceRef, fill_session_context,
                      group, page_from, session_from, stop_reason, validate_buckets)
from .loop import Ask, Need, TranscriptResults, require


def _read_pages(results: TranscriptResults, since: datetime | None, limit: int) -> tuple[list[Page], bool]:
    """`list_sessions` のページを、続きが要らなくなるまで先頭から順に読む。打ち切りで止めたかも返す。足りなければ `Ask`。"""
    pages: list[Page] = []
    args: dict[str, object] = {"mine": True, "limit": limit}
    while True:
        body = require(results, Need("list_sessions", dict(args)), results_mod.SessionsPage)
        pages.append(page_from(body))
        if not pages[-1].has_more:
            return pages, False
        if reason := stop_reason(pages, since):
            return pages, reason == TRUNCATED
        if pages[-1].last_id is None:
            raise ValueError("続きがあるのに last_id が無い")
        args["after_id"] = pages[-1].last_id


def read_bundles(results: TranscriptResults, since: datetime | None, *, check_buckets: bool, self_id: str | None, issues: set[int] | None, repo: str,
                 prs: set[int] | None = None, limit: int = LIST_SESSIONS_LIMIT) -> Grouping:
    """ページを読み、候補を `get_session` で確かめた束（`Grouping`）を返す。打ち切ったかどうかは `Grouping.truncated_after`。足りなければ `Ask`。

    `check_buckets`: 生きた行の `status_bucket` が既知の値かを確かめる。`limit`: `list_sessions` の `limit`。"""
    pages, truncated = _read_pages(results, since, limit)
    if check_buckets:
        validate_buckets(pages)
    truncated_after = STOP_AFTER_ARCHIVED_SESSIONS if truncated else None
    grouping = group(pages, self_id, issues, repo, truncated_after=truncated_after, prs=prs)
    if grouping.needs_context:
        pages = fill_session_context(pages, _read_source_refs(results, grouping.needs_context))
        grouping = group(pages, self_id, issues, repo, truncated_after=truncated_after, prs=prs)
    return grouping


def read_session_details(results: TranscriptResults, ids: list[str], linked_repo: str | None) -> dict[str, Session]:
    """id ごとに `get_session` の結果を引く（頼んだ id がキー。どの source を読むかは `session_from` の `linked_repo`。`status`・`revision` を持つので、役割は束と同じく revision で決められる。束の絞り込みは掛けない）。1 件でも足りなければ、足りない分をまとめて `Ask`。"""
    found: dict[str, Session] = {}
    missing: list[Need] = []
    for sid in ids:
        need = Need("get_session", {"session_id": sid})
        body = results.get(need)
        if body is None:
            missing.append(need)
            continue
        assert isinstance(body, results_mod.SessionDetail)
        found[sid] = session_from(body, linked_repo)
    if missing:
        raise Ask(missing)
    return found


def _read_source_refs(results: TranscriptResults, sessions: list[Session]) -> dict[str, SourceRef]:
    """候補ごとに `get_session` の結果から（repo, revision）を引く。"""
    return {sid: SourceRef(d.repo_url, d.revision) for sid, d in read_session_details(results, [s.id for s in sessions], None).items()}
