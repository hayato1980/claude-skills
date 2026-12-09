"""`counterpart`: issue（または PR）について、自分の役割から見た相手を判定する。

既定ではセッションの記録（jsonl）から MCP の結果を読み、足りなければ `call` 行で呼び足しを頼む（→ loop.py）。
結果ファイルを渡す入口は、記録を読めないとき（サブエージェントの中など）の予備。
標準出力の行頭の語: `call <tool> <json>` / `rerun --cursor <uuid>`（ファイル渡しは `append-file`）/ `found <id>` `none` `ambiguous <id>,<id>`。
終了コード: 0 = 判定 / 2 = 呼び足しが要る / 1 = 人へ渡す。GitHub は読まない。
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from . import results as results_mod
from .bundles import (LIST_SESSIONS_LIMIT, STOP_AFTER_ARCHIVED_SESSIONS, Grouping, Page, Session, SourceRef, group, is_older_than, is_truncated,
                      issue_branch, normalize_session_id, page_from, parse_timestamp, session_from)
from .environment import default_repo, default_self_id
from .loop import EXIT_HANDOFF, FileResults, Handoff, Need, Results, TranscriptResults, Verdict, drive


@dataclass(frozen=True)
class Target:
    """相手を探す対象。`issue-<番号>` か `pr-<番号>` のタグで引き、`branch` と revision を突き合わせる。"""

    issue: int | None
    pr: int | None
    branch: str

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> Target:
        if args.pr is not None and not args.head:
            raise ValueError("--pr には --head（PR の head ブランチ）が要る")
        # --head があれば対象ブランチはそれ。無ければ issue のブランチ（claude/issue-<番号>）。
        return cls(args.issue, args.pr, args.head or issue_branch(args.issue))

    def bundle(self, grouping: Grouping) -> list[Session]:
        return grouping.bundles.get(self.issue, []) if self.issue is not None else grouping.pr_bundles.get(self.pr, [])


@dataclass(frozen=True)
class Options:
    want: str
    target: Target
    repo: str
    self_id: str
    since: datetime | None
    parent: str | None
    child: str | None
    auto: bool  # 記録モード: 自分の get_session と children を自分で頼む。ファイル渡しでは引数で渡されたものだけ使う


class _Ask(Exception):
    """足りない結果。`solve` の中から投げ、外側で `list[Need]` にして返す。"""

    def __init__(self, needs: list[Need]) -> None:
        self.needs = needs


def _detail(results: Results, session_id: str, *, required: bool) -> Session | None:
    body = results.get(Need("get_session", {"session_id": session_id}))
    if body is None:
        if required:
            raise _Ask([Need("get_session", {"session_id": session_id})])
        return None
    assert isinstance(body, results_mod.SessionDetail)
    return session_from(body)


def _confirmed(candidate: Session | None, o: Options, issues: set[int] | None, prs: set[int] | None, is_counterpart: Callable[[Session], bool]) -> bool:
    """候補を、ページの行と同じ規則（group と役割の判定）に通して相手と確かめられるか。規則を 2 か所に書かない（判断 0008）。"""
    if candidate is None:
        return False
    grouping = group([Page([candidate], False, None)], o.self_id, issues, o.repo, prs=prs)
    return any(is_counterpart(s) for s in o.target.bundle(grouping))


def _own_reviewer(results: Results, o: Options, child_id: str, issues: set[int] | None, prs: set[int] | None, *, required: bool) -> bool:
    candidate = _detail(results, child_id, required=required)
    # 自分が払い出した子だけ（parent_session_id が自分）。別の親の子は決めない。
    return bool(candidate and candidate.parent_id == o.self_id
                and _confirmed(candidate, o, issues, prs, lambda s: s.reviews(o.target.branch)))


def _self(results: Results, o: Options) -> tuple[datetime | None, str | None]:
    """自分の `get_session {}` から、`--since`（レビュー側）と `--parent`（修正側）の既定を引く。引数で渡されたものが先。"""
    need = (o.want == "reviewer" and o.since is None) or (o.want == "fixer" and o.parent is None)
    if not o.auto or not need:
        return o.since, o.parent
    body = results.get(Need("get_session", {}))
    if body is None:
        raise _Ask([Need("get_session", {})])
    assert isinstance(body, results_mod.SessionDetail)
    since, parent = o.since, o.parent
    if o.want == "reviewer" and isinstance(body.body.get("created_at"), str):
        since = parse_timestamp(body.body["created_at"])
    if o.want == "fixer" and body.body.get("parent_session_id"):
        parent = normalize_session_id(body.body["parent_session_id"])
    return since, parent


def solve(results: Results, o: Options) -> Verdict | list[Need]:
    try:
        return _solve(results, o)
    except _Ask as ask:
        return ask.needs


def _solve(results: Results, o: Options) -> Verdict:
    issues = {o.target.issue} if o.target.issue is not None else None
    prs = {o.target.pr} if o.target.pr is not None else None
    since, parent = _self(results, o)
    # 払い出した子（レビュー側を引くとき）・親（修正側を引くとき）は、ページを読む前に確かめる。
    if o.want == "fixer" and parent:
        candidate = _detail(results, parent, required=o.auto)
        if _confirmed(candidate, o, issues, prs, lambda s: not s.reviews(o.target.branch)):
            return Verdict("found", (parent,))
    if o.want == "reviewer":
        if o.child and _own_reviewer(results, o, o.child, issues, prs, required=o.auto):
            return Verdict("found", (o.child,))
        if not o.child:
            children = results.get(Need("list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT}))
            if children is None and o.auto:
                raise _Ask([Need("list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT})])
            if children is not None:
                assert isinstance(children, results_mod.SessionsPage)
                listed = [s.id for s in page_from(children).sessions]
                # 1 件でも詳細が無く確かめられない候補があれば決めない（取りこぼした候補が 2 件目かもしれない）。
                missing = [Need("get_session", {"session_id": i}) for i in listed if results.get(Need("get_session", {"session_id": i})) is None]
                if missing and o.auto:
                    raise _Ask(missing)
                confirmed = [] if missing or not listed else [i for i in listed if _own_reviewer(results, o, i, issues, prs, required=False)]
                if len(confirmed) == 1:
                    return Verdict("found", (confirmed[0],))
    pages = _read_pages(results, since)
    grouping, pages = _group_confirmed(results, pages, o, issues, prs)
    for s, reason in grouping.excluded:
        print(f"除外: {s.id} — {reason}", file=sys.stderr)
    want_reviewer = o.want == "reviewer"
    found = tuple(s.id for s in o.target.bundle(grouping) if s.reviews(o.target.branch) == want_reviewer)
    if not found:
        return Verdict("none")
    return Verdict("found", found) if len(found) == 1 else Verdict("ambiguous", found)


def _read_pages(results: Results, since: datetime | None) -> list[Page]:
    """`list_sessions` のページを、続きが要らなくなるまで先頭から順に読む。足りなければ `_Ask`。"""
    pages: list[Page] = []
    args: dict[str, object] = {"mine": True, "limit": LIST_SESSIONS_LIMIT}
    while True:
        body = results.get(Need("list_sessions", dict(args)))
        if body is None:
            raise _Ask([Need("list_sessions", dict(args))])
        assert isinstance(body, results_mod.SessionsPage)
        pages.append(page_from(body))
        if not pages[-1].has_more or is_truncated(pages, STOP_AFTER_ARCHIVED_SESSIONS) or is_older_than(pages, since):
            return pages
        if pages[-1].last_id is None:
            raise ValueError("続きがあるのに last_id が無い")
        args["after_id"] = pages[-1].last_id


def _group_confirmed(results: Results, pages: list[Page], o: Options, issues: set[int] | None, prs: set[int] | None) -> tuple[Grouping, list[Page]]:
    """行に載っている session_context は信じず、候補ごとに `get_session` の結果で確かめる。"""
    pages = [replace(p, sessions=[replace(s, context_known=False) for s in p.sessions]) for p in pages]
    grouping = group(pages, o.self_id, issues, o.repo, prs=prs)
    needs = [Need("get_session", {"session_id": s.id}) for s in grouping.needs_context]
    details: dict[str, SourceRef] = {}
    missing = []
    for need in needs:
        body = results.get(need)
        if body is None:
            missing.append(need)
            continue
        assert isinstance(body, results_mod.SessionDetail)
        d = session_from(body)
        details[d.id] = SourceRef(d.repo_url, d.revision)
    if missing:
        raise _Ask(missing)
    pages = [replace(p, sessions=[replace(s, repo_url=details[s.id].url, revision=details[s.id].revision, context_known=True)
                                   if not s.context_known and s.id in details else s for s in p.sessions]) for p in pages]
    return group(pages, o.self_id, issues, o.repo, prs=prs), pages


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh counterpart", description=__doc__)
    ap.add_argument("pages", nargs="*", type=Path, help="list_sessions の結果ファイル（取得順）。`--parent` / `--child` / `--children` で決まるときは要らない。手で抜いた JSON を渡すときに読む項目は、各行の `id`（必須）・`session_status`・`tags`・`created_at`（`--since` のときだけ）と、外側の `has_more`・`last_id`。`status_bucket` は読まない")
    ap.add_argument("--want", required=True, choices=["reviewer", "fixer"], help="探す側（自分の反対側）")
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--issue", type=int, help="issue 番号（タグ issue-<番号>）")
    which.add_argument("--pr", type=int, help="issue を持たない PR の番号（タグ pr-<番号>。--head が要る）")
    ap.add_argument("--head", help="PR の head ブランチ（対象ブランチ）。--issue と併用すると claude/issue-<番号> より優先する")
    ap.add_argument("--since", help="相手の下限になる時刻（ISO 8601）。払い出し前の確認では自分（修正側）のセッションの作成時刻でよい（issue の作成時刻より新しく、読む範囲が狭い）。読んだ最も古い行がこれより前に届いたら、"
                    "続きのページを読まずに判定する。`--want reviewer` のときだけ渡す（レビュー側は対象より後に払い出されるが、"
                    "修正側は対象より前に作られうるので、`fixer` では取りこぼす）。無ければ最後のページまで読む")
    ap.add_argument("--parent", help="自分（レビュー側）の parent_session_id。`--want fixer` のとき、ページを読む前にこれを修正側の候補として"
                    "確かめる。その `get_session` の結果（--session）で、アーカイブされておらず、対象のタグを持ち、修正側の条件を満たせば、"
                    "ページを読まずに `found <親>` を返す。満たさない・結果が無いときは通常どおりページを読む")
    ap.add_argument("--child", help="自分（修正側）が払い出したレビュー側の session id。`--want reviewer` のとき、ページを読む前にこれをレビュー側の候補として"
                    "確かめる。その `get_session` の結果（--session）で、アーカイブされておらず、対象のタグを持ち、revision が対象ブランチで、"
                    "`parent_session_id` が自分なら、ページを読まずに `found <子>` を返す。満たさない・結果が無いときは通常どおりページを読む")
    ap.add_argument("--children", type=Path, help="list_sessions(children=true) の結果ファイル。`--child` が無いとき、`--want reviewer` の候補を引く。各候補は `--child` と同じ条件で"
                    "`get_session` の結果（--session）から確かめ、全候補の詳細があり、ちょうど 1 件が満たせば、ページを読まずに `found <子>` を返す。"
                    "空・data 無し・詳細の無い候補がある・満たすのが 0 件か 2 件以上のときは通常どおりページを読む（children=true には `has_more` が無く、空を「子は無い」と読めないため）")
    ap.add_argument("--self-id", default=default_self_id(), help="除外する自分の session id（既定は環境変数から）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--session", action="append", type=Path, default=[], help="get_session の結果ファイル")
    ap.add_argument("--cursor", help="記録の起点（直前の `rerun --cursor <uuid>` が出した値）。初回は付けない（記録の最後のイベントを起点にする）")
    args = ap.parse_args(argv)
    try:
        target = Target.from_args(args)
        repo = args.repo or default_repo()
        since = parse_timestamp(args.since) if args.since else None
        if not args.self_id:
            raise ValueError("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
                             "自分の除外が黙って無効になるので止める")
        from_files = bool(args.pages or args.session or args.children)
        results: Results
        if from_files:
            results = FileResults(args.pages, args.session, args.children)
        else:
            session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
            if not session_id:
                raise ValueError("環境変数 CLAUDE_CODE_SESSION_ID が未設定（セッションの中で呼ぶ。結果ファイルを渡す予備の入口もある）")
            results = TranscriptResults.from_record(session_id, args.cursor)
    except (ValueError, Handoff) as e:
        print(e, file=sys.stderr)
        return EXIT_HANDOFF
    o = Options(want=args.want, target=target, repo=repo, self_id=args.self_id, since=since,
                parent=args.parent, child=args.child, auto=not from_files)
    return drive(lambda r: solve(r, o), results)
