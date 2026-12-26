"""`counterpart`: issue（または PR）について、自分の役割から見た相手を判定する。

セッションの記録（jsonl）から MCP の結果を読み、足りなければ `call` 行で呼び足しを頼む（→ loop.py）。
標準出力の行頭の語: `call <tool> <json>` / `rerun --cursor <値>` / `found <id>` `none` `ambiguous <id>,<id>`。
終了コード: 0 = 判定 / 2 = 呼び足しが要る / 1 = 人へ渡す。GitHub は読まない。
標準エラーに、状態ごとの次の動きを `次:` で始まる行で出す（標準出力の行頭の語・終了コードとは独立）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from . import results as results_mod
from .bundles import (LIST_SESSIONS_LIMIT, Grouping, Page, Session, group,
                      issue_branch, issue_tag, normalize_session_id, page_from, parse_timestamp, pr_tag)
from .listing import read_bundles, read_session_details
from .launch import Env, declare_common, launch
from .loop import REDO_STEP, STEP_PREFIX, Handoff, Need, Solve, TranscriptResults, Verdict, gather, open_results, require


# 初回の実行で対象の指定が足りないときの次の動き。呼び足しをまだ頼んでいないので、起点の取り直しは言わない
ADD_TARGET_STEP = (f"{STEP_PREFIX} 人へは渡さない。issue のある PR なら `--issue <番号>`（`counterpart` では `--pr` と置き換える。"
                   "head が `claude/issue-<番号>` でなければ `--head <PR の head ブランチ>` も足す）、"
                   "issue の無い PR なら `--head <PR の head ブランチ>` を足して、同じコマンドを実行し直す")


@dataclass(frozen=True)
class Target:
    """相手を探す対象。`issue-<番号>` か `pr-<番号>` のタグで引き、`branch` と revision を突き合わせる。"""

    issue: int | None
    pr: int | None
    branch: str

    @classmethod
    def of(cls, issue: int | None, pr: int | None, head: str | None, rerun: bool = False) -> Target:
        """`counterpart` と `roundtrip close` が共有する組み立て。--head があれば対象ブランチはそれ、無ければ issue のブランチ（claude/issue-<番号>）。
        issue があればタグは issue で引く（PR タグは使わない）。issue が無いときだけ PR のタグで引くので、--head が要る。
        足りなければ人へ渡さない。再実行（`rerun`）なら初回の引数を落としているので打ち直しを、初回なら足りない引数を言う。"""
        if issue is None and not head:
            raise Handoff("--issue が無いときは --head（PR の head ブランチ）が要る", step=REDO_STEP if rerun else ADD_TARGET_STEP)
        return cls(issue, None if issue is not None else pr, head or issue_branch(issue))

    def bundle(self, grouping: Grouping) -> list[Session]:
        return grouping.bundles.get(self.issue, []) if self.issue is not None else grouping.pr_bundles.get(self.pr, [])


@dataclass(frozen=True)
class Options:
    want: str
    target: Target
    repo: str
    self_id: str
    since: datetime | None = None
    parent: str | None = None
    child: str | None = None


def _detail(results: TranscriptResults, session_id: str, repo: str) -> Session:
    return read_session_details(results, [session_id], repo)[session_id]


def _confirmed(candidate: Session, o: Options, issues: set[int] | None, prs: set[int] | None, is_counterpart: Callable[[Session], bool]) -> bool:
    """候補を、ページの行と同じ規則（group と役割の判定）に通して相手と確かめられるか。規則を 2 か所に書かない（判断 0008）。"""
    grouping = group([Page([candidate], False, None)], o.self_id, issues, o.repo, prs=prs)
    return any(is_counterpart(s) for s in o.target.bundle(grouping))


def _is_fixer_parent(candidate: Session, o: Options, issues: set[int] | None, prs: set[int] | None) -> bool:
    """自分（レビュー側）の親（`--parent`）が、レビュー側でなければ修正側と認める。タグを持たない親（手元で開いたセッション）は、
    親子の手がかりが対象との結びつきなので、対象のタグを補ってから `_confirmed` に通す（アーカイブ・自分・リポ・役割の規則は `group` のまま。#353）。
    別の issue / PR のタグを持つ親には補わないので、従来どおり認めない。"""
    if candidate.lacks_issue_and_pr_tags():
        tag = issue_tag(o.target.issue) if o.target.issue is not None else pr_tag(o.target.pr)
        candidate = replace(candidate, tags=(*candidate.tags, tag))
    return _confirmed(candidate, o, issues, prs, lambda s: not s.reviews(o.target.branch))


def _is_own_reviewer(candidate: Session, o: Options, issues: set[int] | None, prs: set[int] | None) -> bool:
    # 自分が dispatch した子だけ（parent_session_id が自分）。別の親の子は決めない。
    return candidate.parent_id == o.self_id and _confirmed(candidate, o, issues, prs, lambda s: s.reviews(o.target.branch))


def _child_detail(results: TranscriptResults, o: Options) -> Session:
    """`--child` の詳細。`get_session` の失敗は終了コード 1 のまま、`--child` を外した再実行を言う（判断 0018 の 3・7）。
    `--cursor` も外すのは、起点より後に残る失敗した呼び出しを、子の一覧の候補を確かめるときに読み直さないため。"""
    try:
        return _detail(results, o.child, o.repo)
    except Handoff as e:
        raise Handoff(str(e), step=f"{STEP_PREFIX} `--child` と `--cursor` を外して同じコマンドを再実行する（人へは渡さない）") from e


def _children_need() -> Need:
    return Need("list_sessions", {"children": True, "limit": LIST_SESSIONS_LIMIT})


def _parent_of(detail: results_mod.SessionDetail) -> str | None:
    """自分の `get_session {}` の結果から、親の session id（無ければ None）。`_self` と `_independent_needs` が共有する。"""
    parent = detail.body.get("parent_session_id")
    return normalize_session_id(parent) if parent else None


def _needs_self(o: Options) -> bool:
    return (o.want == "reviewer" and o.since is None) or (o.want == "fixer" and o.parent is None)


def _independent_needs(results: TranscriptResults, o: Options) -> list[Need]:
    """先に、互いに独立なので一緒に頼める呼び足し（自分の `get_session {}`・dispatch した子の一覧、自分の結果が見えていれば親の `get_session`）。"""
    needs = [Need("get_session", {})] if _needs_self(o) else []
    if o.want == "reviewer":
        needs.append(_children_need())
    if o.want == "fixer" and not o.parent:
        mine = results.get(Need("get_session", {}))
        if isinstance(mine, results_mod.SessionDetail) and (parent := _parent_of(mine)):
            needs.append(Need("get_session", {"session_id": parent}))
    return needs


def _self(results: TranscriptResults, o: Options) -> tuple[datetime | None, str | None]:
    """自分の `get_session {}` から、`--since`（レビュー側）と `--parent`（修正側）の既定を引く。引数で渡されたものが先。"""
    if not _needs_self(o):
        return o.since, o.parent
    body = require(results, Need("get_session", {}), results_mod.SessionDetail)
    since, parent = o.since, o.parent
    if o.want == "reviewer" and isinstance(body.body.get("created_at"), str):
        since = parse_timestamp(body.body["created_at"])
    if o.want == "fixer" and (found := _parent_of(body)):
        parent = found
    return since, parent


def solve(results: TranscriptResults, o: Options) -> Verdict:
    issues = {o.target.issue} if o.target.issue is not None else None
    prs = {o.target.pr} if o.target.pr is not None else None
    # dispatch したレビュー側の id があれば、まずそれだけを確かめる。確かめられたら、自分の `get_session` も子の一覧も読まない。
    if o.want == "reviewer" and o.child and _is_own_reviewer(_child_detail(results, o), o, issues, prs):
        return Verdict("found", (o.child,))
    gather(results, _independent_needs(results, o))  # 独立な呼び足しは 1 回の出力にまとめる（#204）
    since, parent = _self(results, o)
    # dispatch した子（レビュー側を引くとき）・親（修正側を引くとき）は、ページを読む前に確かめる。
    # タグの無い親は、ページにタグ付きの修正側がいないときだけの答え（レビューを dispatch しただけのセッションでもありうる。#571）。
    untagged_parent: str | None = None
    if o.want == "fixer" and parent:
        detail = _detail(results, parent, o.repo)
        if _is_fixer_parent(detail, o, issues, prs):
            if not detail.lacks_issue_and_pr_tags():
                return Verdict("found", (parent,))
            untagged_parent = parent
    if o.want == "reviewer":
        children = require(results, _children_need(), results_mod.SessionsPage)
        listed = [s.id for s in page_from(children).sessions]
        # 全候補の詳細が揃ってから決める（取りこぼした候補が 2 件目かもしれない）。
        details = read_session_details(results, listed, o.repo)
        confirmed = [i for i in listed if _is_own_reviewer(details[i], o, issues, prs)]
        if len(confirmed) == 1:
            return Verdict("found", (confirmed[0],))
    # 相手の判定は `status_bucket` を読まないので検証しない。
    grouping = read_bundles(results, since, check_buckets=False, self_id=o.self_id, issues=issues, repo=o.repo, prs=prs)
    want_reviewer = o.want == "reviewer"
    found = tuple(s.id for s in o.target.bundle(grouping) if s.reviews(o.target.branch) == want_reviewer)
    returned_parent = None if found else untagged_parent
    for s, reason in grouping.excluded:
        if s.id != returned_parent:  # 相手として返す親の行は、除外と言わない
            print(f"除外: {s.id} — {reason}", file=sys.stderr)
    if not found:
        return Verdict("found", (returned_parent,)) if returned_parent else Verdict("none")
    return Verdict("found", found) if len(found) == 1 else Verdict("ambiguous", found)


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh counterpart", description=__doc__)
    ap.add_argument("--want", required=True, choices=["reviewer", "fixer"], help="探す側（自分の反対側）")
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--issue", type=int, help="issue 番号（タグ issue-<番号>）")
    which.add_argument("--pr", type=int, help="issue を持たない PR の番号（タグ pr-<番号>。--head が要る）")
    ap.add_argument("--head", help="PR の head ブランチ（対象ブランチ）。--issue と併用すると claude/issue-<番号> より優先する")
    ap.add_argument("--since", help="相手の下限になる時刻（ISO 8601）。dispatch 前の確認では自分（修正側）のセッションの作成時刻でよい（issue の作成時刻より新しく、読む範囲が狭い）。読んだ最も古い行がこれより前に届いたら、"
                    "続きのページを読まずに判定する。`--want reviewer` のときだけ渡す（レビュー側は対象より後に dispatch されるが、"
                    "修正側は対象より前に作られうるので、`fixer` では取りこぼす）。無ければ最後のページまで読む")
    ap.add_argument("--parent", help="自分（レビュー側）の parent_session_id。`--want fixer` のとき、ページを読む前にこれを修正側の候補として"
                    "`get_session` で確かめる（無ければ自分の `get_session` から引く）。アーカイブされておらず、対象のタグを持ち、"
                    "修正側の条件を満たせば、ページを読まずに `found <親>` を返す。満たさなければ通常どおりページを読む。"
                    "タグを一つも持たない親（手元で開いたセッション）は、ほかの条件を満たしていても、ページを読んでタグ付きの修正側がいないときだけ `found <親>` にする")
    ap.add_argument("--child", help="自分（修正側）が dispatch したレビュー側の session id。`--want reviewer` のとき、ページを読む前にこれをレビュー側の候補として"
                    "`get_session` で確かめる。アーカイブされておらず、対象のタグを持ち、revision が対象ブランチで、"
                    "`parent_session_id` が自分なら、自分の `get_session` も子の一覧も読まずに `found <子>` を返す。"
                    "`get_session` の失敗は終了コード 1（`--child` と `--cursor` を外して再実行する）。"
                    "無いか満たさなければ `list_sessions(children=true)` の各候補を同じ条件で確かめ、ちょうど 1 件が満たせば `found <子>`、"
                    "空・0 件・2 件以上なら通常どおりページを読む（children=true には `has_more` が無く、空を「子は無い」と読めないため）")
    declare_common(ap, self_id_help="除外する自分の session id（既定は環境変数から）")
    args = ap.parse_args(argv)

    def setup(env: Env) -> tuple[TranscriptResults, Solve]:
        target = Target.of(args.issue, args.pr, args.head, rerun=args.cursor is not None)
        since = parse_timestamp(args.since) if args.since else None
        results = open_results(args.cursor)
        o = Options(want=args.want, target=target, repo=env.repo, self_id=env.required_self_id,
                    since=since, parent=args.parent, child=args.child)
        return results, lambda r: solve(r, o)

    return launch(args, setup, with_verdict_steps=True)
