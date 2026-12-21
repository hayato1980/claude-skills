"""`counterpart`: issue（または PR）について、自分の役割から見た相手を判定する。

既定ではセッションの記録（jsonl）から MCP の結果を読み、足りなければ `call` 行で呼び足しを頼む（→ loop.py）。
結果ファイルを渡す入口は、記録を読めないとき（サブエージェントの中など）の予備。
標準出力の行頭の語: `call <tool> <json>` / `rerun --cursor <uuid>`（ファイル渡しは `append-file`）/ `found <id>` `none` `ambiguous <id>,<id>`。
終了コード: 0 = 判定 / 2 = 呼び足しが要る / 1 = 人へ渡す。GitHub は読まない。
標準エラーに、状態ごとの次の動きを `次:` で始まる行で出す（標準出力の行頭の語・終了コードとは独立）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from . import results as results_mod
from .bundles import (LIST_SESSIONS_LIMIT, Grouping, Page, Session, fill_session_context, forget_context, group,
                      issue_branch, issue_tag, normalize_session_id, page_from, parse_timestamp, pr_tag, session_from)
from .listing import read_details, read_pages
from .launch import Env, declare_common, launch
from .loop import Ask, Need, Results, Solve, TranscriptResults, Verdict, gather, open_results


@dataclass(frozen=True)
class Target:
    """相手を探す対象。`issue-<番号>` か `pr-<番号>` のタグで引き、`branch` と revision を突き合わせる。"""

    issue: int | None
    pr: int | None
    branch: str

    @classmethod
    def of(cls, issue: int | None, pr: int | None, head: str | None) -> Target:
        """`counterpart` と `roundtrip close` が共有する組み立て。--head があれば対象ブランチはそれ、無ければ issue のブランチ（claude/issue-<番号>）。
        issue があればタグは issue で引く（PR タグは使わない）。issue が無いときだけ PR のタグで引くので、--head が要る。"""
        if issue is None and not head:
            raise ValueError("--issue が無いときは --head（PR の head ブランチ）が要る")
        return cls(issue, None if issue is not None else pr, head or issue_branch(issue))

    def bundle(self, grouping: Grouping) -> list[Session]:
        return grouping.bundles.get(self.issue, []) if self.issue is not None else grouping.pr_bundles.get(self.pr, [])


@dataclass(frozen=True)
class Options:
    want: str
    target: Target
    repo: str
    self_id: str
    auto: bool  # 記録モード: 自分の get_session と children を自分で頼む。ファイル渡しでは引数で渡されたものだけ使う
    since: datetime | None = None
    parent: str | None = None
    child: str | None = None


def _detail(results: Results, session_id: str, *, required: bool) -> Session | None:
    need = Need("get_session", {"session_id": session_id})
    body = results.get(need)
    if body is None:
        if required:
            raise Ask([need])
        return None
    assert isinstance(body, results_mod.SessionDetail)
    return session_from(body)


def _confirmed(candidate: Session | None, o: Options, issues: set[int] | None, prs: set[int] | None, is_counterpart: Callable[[Session], bool]) -> bool:
    """候補を、ページの行と同じ規則（group と役割の判定）に通して相手と確かめられるか。規則を 2 か所に書かない（判断 0008）。"""
    if candidate is None:
        return False
    grouping = group([Page([candidate], False, None)], o.self_id, issues, o.repo, prs=prs)
    return any(is_counterpart(s) for s in o.target.bundle(grouping))


def _is_fixer_parent(candidate: Session | None, o: Options, issues: set[int] | None, prs: set[int] | None) -> bool:
    """自分（レビュー側）の親（`--parent`）が、レビュー側でなければ修正側と認める。タグを持たない親（手元で開いたセッション）は、
    親子の手がかりが対象との結びつきなので、対象のタグを補ってから `_confirmed` に通す（アーカイブ・自分・リポ・役割の規則は `group` のまま。#353）。
    別の issue / PR のタグを持つ親には補わないので、従来どおり認めない。"""
    if candidate and not candidate.issue_numbers() and not candidate.pr_numbers():
        tag = issue_tag(o.target.issue) if o.target.issue is not None else pr_tag(o.target.pr)
        candidate = replace(candidate, tags=(*candidate.tags, tag))
    return _confirmed(candidate, o, issues, prs, lambda s: not s.reviews(o.target.branch))


def _own_reviewer(results: Results, o: Options, child_id: str, issues: set[int] | None, prs: set[int] | None, *, required: bool) -> bool:
    candidate = _detail(results, child_id, required=required)
    # 自分が dispatch した子だけ（parent_session_id が自分）。別の親の子は決めない。
    return bool(candidate and candidate.parent_id == o.self_id
                and _confirmed(candidate, o, issues, prs, lambda s: s.reviews(o.target.branch)))


def _children_need() -> Need:
    return Need("list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT})


def _parent_of(detail: results_mod.SessionDetail) -> str | None:
    """自分の `get_session {}` の結果から、親の session id（無ければ None）。`_self` と `independent_needs` が共有する。"""
    parent = detail.body.get("parent_session_id")
    return normalize_session_id(parent) if parent else None


def _needs_self(o: Options) -> bool:
    return o.auto and ((o.want == "reviewer" and o.since is None) or (o.want == "fixer" and o.parent is None))


def independent_needs(results: Results, o: Options) -> list[Need]:
    """先に、互いに独立なので一緒に頼める呼び足し（自分の `get_session {}`・dispatch した子の一覧、自分の結果が見えていれば親の `get_session`）。
    `roundtrip close` など、ほかの問い合わせの呼び足しともまとめて頼めるよう、規則はここ（判断 0008）に置く。"""
    needs = [Need("get_session", {})] if _needs_self(o) else []
    if o.auto and o.want == "reviewer" and not o.child:
        needs.append(_children_need())
    if o.auto and o.want == "fixer" and not o.parent:
        mine = results.get(Need("get_session", {}))
        if isinstance(mine, results_mod.SessionDetail) and (parent := _parent_of(mine)):
            needs.append(Need("get_session", {"session_id": parent}))
    return needs


def _self(results: Results, o: Options) -> tuple[datetime | None, str | None]:
    """自分の `get_session {}` から、`--since`（レビュー側）と `--parent`（修正側）の既定を引く。引数で渡されたものが先。"""
    if not _needs_self(o):
        return o.since, o.parent
    need = Need("get_session", {})
    body = results.get(need)
    if body is None:
        raise Ask([need])
    assert isinstance(body, results_mod.SessionDetail)
    since, parent = o.since, o.parent
    if o.want == "reviewer" and isinstance(body.body.get("created_at"), str):
        since = parse_timestamp(body.body["created_at"])
    if o.want == "fixer" and (found := _parent_of(body)):
        parent = found
    return since, parent


def solve(results: Results, o: Options) -> Verdict:
    issues = {o.target.issue} if o.target.issue is not None else None
    prs = {o.target.pr} if o.target.pr is not None else None
    gather(results, independent_needs(results, o))  # 独立な呼び足しは 1 回の出力にまとめる（#204）
    since, parent = _self(results, o)
    # dispatch した子（レビュー側を引くとき）・親（修正側を引くとき）は、ページを読む前に確かめる。
    if o.want == "fixer" and parent:
        candidate = _detail(results, parent, required=o.auto)
        if _is_fixer_parent(candidate, o, issues, prs):
            return Verdict("found", (parent,))
    if o.want == "reviewer":
        if o.child and _own_reviewer(results, o, o.child, issues, prs, required=o.auto):
            return Verdict("found", (o.child,))
        if not o.child:
            children_need = _children_need()
            children = results.get(children_need)
            if children is None and o.auto:
                raise Ask([children_need])
            if children is not None:
                assert isinstance(children, results_mod.SessionsPage)
                listed = [s.id for s in page_from(children).sessions]
                # 1 件でも詳細が無く確かめられない候補があれば決めない（取りこぼした候補が 2 件目かもしれない）。
                wanted = [Need("get_session", {"session_id": i}) for i in listed]
                missing = [n for n in wanted if results.get(n) is None]
                if missing and o.auto:
                    raise Ask(missing)
                confirmed = [] if missing or not listed else [i for i in listed if _own_reviewer(results, o, i, issues, prs, required=False)]
                if len(confirmed) == 1:
                    return Verdict("found", (confirmed[0],))
    pages = read_pages(results, since)
    grouping, pages = _group_confirmed(results, pages, o, issues, prs)
    for s, reason in grouping.excluded:
        print(f"除外: {s.id} — {reason}", file=sys.stderr)
    want_reviewer = o.want == "reviewer"
    found = tuple(s.id for s in o.target.bundle(grouping) if s.reviews(o.target.branch) == want_reviewer)
    if not found:
        return Verdict("none")
    return Verdict("found", found) if len(found) == 1 else Verdict("ambiguous", found)


def _group_confirmed(results: Results, pages: list[Page], o: Options, issues: set[int] | None, prs: set[int] | None) -> tuple[Grouping, list[Page]]:
    """行に載っている session_context は信じず、候補ごとに `get_session` の結果で確かめる。"""
    pages = forget_context(pages)
    grouping = group(pages, o.self_id, issues, o.repo, prs=prs)
    details = read_details(results, grouping.needs_context)
    pages = fill_session_context(pages, details)
    return group(pages, o.self_id, issues, o.repo, prs=prs), pages


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh counterpart", description=__doc__)
    ap.add_argument("pages", nargs="*", type=Path, help="list_sessions の結果ファイル（取得順）。`--parent` / `--child` / `--children` で決まるときは要らない。手で抜いた JSON を渡すときに読む項目は、各行の `id`（必須）・`session_status`・`tags`・`created_at`（`--since` のときだけ）と、外側の `has_more`・`last_id`。`status_bucket` は読まない")
    ap.add_argument("--want", required=True, choices=["reviewer", "fixer"], help="探す側（自分の反対側）")
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--issue", type=int, help="issue 番号（タグ issue-<番号>）")
    which.add_argument("--pr", type=int, help="issue を持たない PR の番号（タグ pr-<番号>。--head が要る）")
    ap.add_argument("--head", help="PR の head ブランチ（対象ブランチ）。--issue と併用すると claude/issue-<番号> より優先する")
    ap.add_argument("--since", help="相手の下限になる時刻（ISO 8601）。dispatch 前の確認では自分（修正側）のセッションの作成時刻でよい（issue の作成時刻より新しく、読む範囲が狭い）。読んだ最も古い行がこれより前に届いたら、"
                    "続きのページを読まずに判定する。`--want reviewer` のときだけ渡す（レビュー側は対象より後に dispatch されるが、"
                    "修正側は対象より前に作られうるので、`fixer` では取りこぼす）。無ければ最後のページまで読む")
    ap.add_argument("--parent", help="自分（レビュー側）の parent_session_id。`--want fixer` のとき、ページを読む前にこれを修正側の候補として"
                    "確かめる。その `get_session` の結果（--session）で、アーカイブされておらず、対象のタグを持ち（タグを一つも持たない手元のセッションも可。別の issue / PR のタグは不可）、"
                    "修正側の条件を満たせば、ページを読まずに `found <親>` を返す。満たさない・結果が無いときは通常どおりページを読む")
    ap.add_argument("--child", help="自分（修正側）が dispatch したレビュー側の session id。`--want reviewer` のとき、ページを読む前にこれをレビュー側の候補として"
                    "確かめる。その `get_session` の結果（--session）で、アーカイブされておらず、対象のタグを持ち、revision が対象ブランチで、"
                    "`parent_session_id` が自分なら、ページを読まずに `found <子>` を返す。満たさない・結果が無いときは通常どおりページを読む")
    ap.add_argument("--children", type=Path, help="list_sessions(children=true) の結果ファイル。`--child` が無いとき、`--want reviewer` の候補を引く。各候補は `--child` と同じ条件で"
                    "`get_session` の結果（--session）から確かめ、全候補の詳細があり、ちょうど 1 件が満たせば、ページを読まずに `found <子>` を返す。"
                    "空・data 無し・詳細の無い候補がある・満たすのが 0 件か 2 件以上のときは通常どおりページを読む（children=true には `has_more` が無く、空を「子は無い」と読めないため）")
    ap.add_argument("--session", action="append", type=Path, default=[], help="get_session の結果ファイル")
    declare_common(ap, self_id_help="除外する自分の session id（既定は環境変数から）")
    args = ap.parse_args(argv)

    def setup(env: Env) -> tuple[Results, Solve]:
        target = Target.of(args.issue, args.pr, args.head)
        since = parse_timestamp(args.since) if args.since else None
        results = open_results(args.pages, args.session, args.children, args.cursor)
        o = Options(want=args.want, target=target, repo=env.repo, self_id=env.required_self_id, auto=isinstance(results, TranscriptResults),
                    since=since, parent=args.parent, child=args.child)
        return results, lambda r: solve(r, o)

    return launch(args, setup, with_verdict_steps=True)
