"""`threads`: PR の未対応のレビュースレッドを、役割別に出す（本文つき。標準出力は JSON の配列）。

役割は発言の先頭の語（`[修正]` / `[レビュー]`）で見分ける（投稿者はどちらも同じ）。
REST は thread の ID を返さないので、出す `thread_id` は先頭 comment の ID（返信・resolve が使う数値 ID）。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass

FIXER_MARK = "[修正]"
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


def select(threads: list[ReviewThread], role: str) -> list[dict[str, object]]:
    open_threads = [t for t in threads if not t.resolved]
    if role == "reviewer":  # 相手（修正側）が返信した番
        return [_row(t) for t in open_threads if t.comments[-1].body.startswith(FIXER_MARK)]
    return [_row(t) for t in open_threads
            if not t.comments[0].body.startswith(APPROVAL_REQUEST_MARK) and not t.comments[-1].body.startswith(FIXER_MARK)]


def run(argv: list[str], make_fetch: Callable[[str], Callable[[int], list[ReviewThread]]]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh threads", description=__doc__)
    ap.add_argument("--pr", type=int, required=True, help="PR 番号")
    ap.add_argument("--role", choices=["fixer", "reviewer"], required=True, help="自分の役割（fixer=修正側 / reviewer=レビュー側）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    args = ap.parse_args(argv)
    try:
        from .environment import default_repo

        threads = make_fetch(args.repo or default_repo())(args.pr)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    print(json.dumps(select(threads, args.role), ensure_ascii=False, indent=2))
    return 0
