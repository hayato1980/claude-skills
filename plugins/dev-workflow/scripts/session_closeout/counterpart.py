"""`counterpart`: issue（または PR）について、自分の役割から見た相手を保存ファイルだけで判定する。

標準出力は 1 行: `found <session_id>` / `none` / `ambiguous <id>,<id>,…`（いずれも終了コード 0）。
終了コード: 2 = ページが足りない / 3 = get_session での revision の確認が要る / 1 = 入力の失敗。
GitHub は読まない（保存ファイルだけで判定する）。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .bundles import (EXIT_INCOMPLETE, EXIT_NEEDS_CONTEXT, LIST_SESSIONS_LIMIT, Grouping, ListingIncomplete, Page, Session, detail_session, group,
                      issue_branch, needs_context_message, parse_page, parse_timestamp, read_listing)
from .environment import default_repo, default_self_id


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


def _detail_of(session_id: str, session_paths: list[Path]) -> Session | None:
    """`--session` に渡された `get_session` の結果のうち、`session_id` のものを Session として読む。無ければ None。"""
    for p in session_paths:
        try:
            s = detail_session(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # 読めない結果は確認に使わない。通常の経路が同じファイルを読み、失敗はそこで報告する
        if s.id == session_id:
            return s
    return None


def _confirmed(candidate: Session | None, target: Target, self_id: str, issues: set[int] | None, repo: str, prs: set[int] | None,
               is_counterpart: Callable[[Session], bool]) -> bool:
    """候補を、ページの行と同じ規則（group と役割の判定）に通して相手と確かめられるか。規則を 2 か所に書かない（判断 0008）。"""
    if candidate is None:
        return False
    grouping = group([Page([candidate], False, None)], self_id, issues, repo, prs=prs)
    return any(is_counterpart(s) for s in target.bundle(grouping))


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
    args = ap.parse_args(argv)
    try:
        target = Target.from_args(args)
        repo = args.repo or default_repo()
        since = parse_timestamp(args.since) if args.since else None
        if not args.self_id:
            raise ValueError("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
                             "自分の除外が黙って無効になるので止める")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1

    issues = {target.issue} if target.issue is not None else None
    prs = {target.pr} if target.pr is not None else None
    # 払い出した子（レビュー側を引くとき）・親（修正側を引くとき）は、ページを読む前に確かめる。
    if args.want == "fixer" and args.parent:
        candidate = _detail_of(args.parent, args.session)
        if _confirmed(candidate, target, args.self_id, issues, repo, prs, lambda s: not s.reviews(target.branch)):
            print(f"found {args.parent}")
            return 0
    if args.want == "reviewer":
        def own_reviewer(child_id: str) -> bool:
            candidate = _detail_of(child_id, args.session)
            # 自分が払い出した子だけ（parent_session_id が自分）。別の親の子は決めない。
            return bool(candidate and candidate.parent_id == args.self_id
                        and _confirmed(candidate, target, args.self_id, issues, repo, prs, lambda s: s.reviews(target.branch)))

        if args.child and own_reviewer(args.child):
            print(f"found {args.child}")
            return 0
        if not args.child and args.children:
            try:
                listed = [s.id for s in parse_page(args.children.read_text(encoding="utf-8"), allow_missing_data=True).sessions]
            except (OSError, ValueError) as e:
                print(f"--children を読めない（ページを読んで判定する）: {e}", file=sys.stderr)
                listed = []
            # 1 件でも詳細が無く確かめられない候補があれば決めない（取りこぼした候補が 2 件目かもしれない）。
            if listed and all(_detail_of(i, args.session) for i in listed):
                confirmed = [i for i in listed if own_reviewer(i)]
            else:
                confirmed = []
            if len(confirmed) == 1:
                print(f"found {confirmed[0]}")
                return 0
    if not args.pages:
        print(f'list_sessions(mine=true, limit={LIST_SESSIONS_LIMIT}) の結果が要る（--parent / --child / --children で決まらなかった）', file=sys.stderr)
        return EXIT_INCOMPLETE
    try:
        pages, _ = read_listing(args.pages, args.session, confirm_all=True, since=since)
    except ListingIncomplete as e:
        print(e, file=sys.stderr)
        return EXIT_INCOMPLETE
    except (OSError, ValueError) as e:
        print(f"結果ファイルを読めない: {e}", file=sys.stderr)
        return 1

    grouping = group(pages, args.self_id, issues, repo, prs=prs)
    if grouping.needs_context:
        print(needs_context_message(grouping.needs_context), file=sys.stderr)
        return EXIT_NEEDS_CONTEXT
    for s, reason in grouping.excluded:
        print(f"除外: {s.id} — {reason}", file=sys.stderr)
    want_reviewer = args.want == "reviewer"
    found = [s.id for s in target.bundle(grouping) if s.reviews(target.branch) == want_reviewer]
    if not found:
        print("none")
    elif len(found) == 1:
        print(f"found {found[0]}")
    else:
        print(f"ambiguous {','.join(found)}")
    return 0
