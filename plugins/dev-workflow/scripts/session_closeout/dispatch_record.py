"""`dispatch-record`: dispatch（`create_session` の成功）を issue のコメントに残す。`gate` はこの記録で重複セッションを探す（判断 0019）。

コメントは人が読む行と、機械が読む隠しタグ 1 つ（`<!-- dispatch-record {json} -->`）でできている。書く形と読む形はここの 1 か所に置く。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .port import GitHub



@dataclass(frozen=True)
class DispatchRecord:
    """issue のコメントに残した dispatch の記録（`create_session` が成功したときに `dispatch-record` が書く。#211）。"""

    session_id: str
    flow: str
    at: str


_TAG = re.compile(r"<!-- dispatch-record (\{.*?\}) -->")


def render(record: DispatchRecord) -> str:
    tag = json.dumps({"session": record.session_id, "flow": record.flow, "at": record.at}, ensure_ascii=False, separators=(",", ":"))
    return (f"## dispatch の記録\n\n- セッション: `{record.session_id}`\n- フロー: `{record.flow}`\n- 時刻: {record.at}\n\n"
            f"<!-- dispatch-record {tag} -->")


def parse(comment_body: str) -> list[DispatchRecord]:
    """コメント本文の記録。タグの無いコメント・読めないタグは、記録とみなさず飛ばす。"""
    found: list[DispatchRecord] = []
    for m in _TAG.finditer(comment_body):
        try:
            data = json.loads(m.group(1))
            found.append(DispatchRecord(str(data["session"]), str(data["flow"]), str(data["at"])))
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
    return found


def record(issue: int, session: str, flow: str, make_github: Callable[[str], GitHub], *, repo: str | None = None, at: str | None = None) -> int:
    """記録を issue に 1 件書く。`dispatch-record` と hook `record-dispatch` が共有する入口。書けなければ stderr に出して 1。

    `repo` が無ければ `git remote origin`、`at` が無ければ今。
    """
    try:
        if not session.strip():
            raise ValueError("--session が空。`create_session` の結果の id を渡す")
        from .environment import default_repo

        target = repo or default_repo()
        when = at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        make_github(target).post_comment(issue, render(DispatchRecord(session.strip(), flow, when)))
    except (OSError, ValueError) as e:
        print(f"dispatch の記録を残せない: {e}", file=sys.stderr)
        return 1
    return 0


def run(argv: list[str], make_github: Callable[[str], GitHub]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh dispatch-record", description=__doc__)
    ap.add_argument("--issue", type=int, required=True, help="dispatch した issue 番号")
    ap.add_argument("--session", required=True, help="`create_session` が返した session id")
    ap.add_argument("--flow", required=True, help="dispatch したフロー語（プラグイン名の接頭辞なし）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--at", help="dispatch した時刻（ISO 8601）。無ければ今")
    args = ap.parse_args(argv)
    rc = record(args.issue, args.session, args.flow, make_github, repo=args.repo, at=args.at)
    if rc == 0:
        print(f"recorded {args.session.strip()} on #{args.issue}")
    return rc
