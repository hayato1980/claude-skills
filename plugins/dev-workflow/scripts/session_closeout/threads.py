"""`threads`: PR の未対応のレビュースレッドを、役割別に出す（本文つき。標準出力は JSON の配列）。

役割は発言の先頭の語（`[修正]` / `[レビュー]`）で見分ける（投稿者はどちらも同じ）。
「自分の番」は、スレッドの末尾の発言が自分のマーカーでないこと（相手のマーカーでも、マーカーの無い人のコメントでも）。
承認依頼スレッド（`[レビュー] 判断の変更の承認依頼`）は、どちらの役割にも出さない: オーナー宛てで、修正側は返信せず、レビュー側は resolve せず合意の判定からも外す（runbook 7-1a）。
オーナーの差し戻しを読むときは、スレッドを直接読む。
REST は thread の ID を返さないので、出す `thread_id` は先頭 comment の ID（返信・resolve が使う数値 ID）。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .port import GitHub

FIXER_MARK = "[修正]"
REVIEWER_MARK = "[レビュー]"
APPROVAL_REQUEST_MARK = "[レビュー] 判断の変更の承認依頼"  # オーナー宛て。修正側は返信しない（runbook 7-1a）


@dataclass(frozen=True)
class ThreadComment:
    id: int
    body: str


@dataclass(frozen=True)
class ReviewThread:
    path: str
    line: int | None
    resolved: bool
    comments: tuple[ThreadComment, ...]


def _row(t: ReviewThread) -> dict[str, object]:
    return {"thread_id": t.comments[0].id, "path": t.path, "line": t.line,
            "comments": [{"id": c.id, "body": c.body} for c in t.comments]}


ROLE_MARKS = {"fixer": FIXER_MARK, "reviewer": REVIEWER_MARK}


def _is_open(t: ReviewThread) -> bool:
    """未対応のスレッド: `resolved=false` で、承認依頼スレッドでない。"""
    return not t.resolved and not t.comments[0].body.startswith(APPROVAL_REQUEST_MARK)


def select(threads: list[ReviewThread], role: str) -> list[dict[str, object]]:
    if role not in ROLE_MARKS:
        raise ValueError(f"役割は {' / '.join(ROLE_MARKS)} のどちらか: {role}")
    mark = ROLE_MARKS[role]
    return [_row(t) for t in threads if _is_open(t) and not t.comments[-1].body.startswith(mark)]


def count_open(threads: list[ReviewThread]) -> int:
    """未対応のスレッドの数（`roundtrip wait` が使う）: `resolved=false` で承認依頼スレッドを除く。`select` と違い、末尾の発言が誰かは問わない（レビュー側の番のスレッドも数える）。"""
    return sum(1 for t in threads if _is_open(t))


def run(argv: list[str], make_github: Callable[[str], GitHub]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh threads", description=__doc__)
    ap.add_argument("--pr", type=int, required=True, help="PR 番号")
    ap.add_argument("--role", choices=["fixer", "reviewer"], required=True, help="自分の役割（fixer=修正側 / reviewer=レビュー側）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    args = ap.parse_args(argv)
    try:
        from .environment import default_repo

        threads = make_github(args.repo or default_repo()).review_threads(args.pr)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(json.dumps(select(threads, args.role), ensure_ascii=False, indent=2))
    return 0
