"""`gate`: issue を子のセッションへ払い出してよいかを判定する（create-ccw-session の払い出す前の門）。

標準出力: 通るなら `pass`。止まるなら 1 行ずつ `stop <コード> <理由>`（複数の理由が重なれば全部出す）。
終了コード: 0 = 通る / 4 = 止まる / 2 = ページが足りない / 3 = get_session での確認が要る / 1 = 入力・通信の失敗。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

from .bundles import (EXIT_INCOMPLETE, EXIT_NEEDS_CONTEXT, ListingIncomplete, bucket_short, group, issue_branch,
                      needs_context_message, parse_timestamp, read_listing, validate_buckets)
from .environment import default_repo, default_self_id
from .judge import IssueState

# 実装の PR が出たあとに払い出すので、マージ済み PR があっても spec とはみなさない。
# 重複の判定も別規則: レビュー側は push しない（`claude/issue-<番号>` へ push するのは修正側だけ）ので、同じフローの重複だけを見る。
REVIEW_FLOW = "review-dialogue"

EXIT_STOP = 4


def find_skills(flow: str) -> list[Path]:
    """フロー語の SKILL.md を、対象リポの `.claude/skills/` と導入済みプラグインのキャッシュから探す。"""
    repo_root = Path(os.environ.get("SESSION_CLOSEOUT_REPO_ROOT") or ".")
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    found = [p for p in [repo_root / ".claude" / "skills" / flow / "SKILL.md"] if p.is_file()]
    # プラグイン側はパスにバージョンとカテゴリが入るので、skills/ の下を深さ指定なしで探す。
    found += [p for p in (config / "plugins" / "cache").rglob("SKILL.md") if p.parent.name == flow and "skills" in p.parts]
    return found


def invocation_disabled(skill: Path) -> bool:
    """frontmatter（先頭の `---` で囲んだ範囲）に `disable-model-invocation: true` があるか。本文の同じ語は数えない。"""
    lines = skill.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            return False
        if line.split("#")[0].replace('"', "").replace("'", "").split() == ["disable-model-invocation:", "true"]:
            return True
    return False


def run(argv: list[str], make_fetch: Callable[[str], Callable[[int], IssueState]]) -> int:
    """`make_fetch` は対象リポ（owner/repo）から issue の取得関数を作る（入口が渡す。GitHub に触るのは入口側）。"""
    ap = argparse.ArgumentParser(prog="session_closeout.sh gate", description=__doc__)
    ap.add_argument("pages", nargs="+", type=Path, help="list_sessions の結果ファイル（取得順）")
    ap.add_argument("--issue", type=int, required=True, help="払い出す issue 番号")
    ap.add_argument("--flow", required=True, help="フロー語（プラグイン名の接頭辞なし）")
    ap.add_argument("--self-id", default=default_self_id(), help="除外する自分の session id（既定は環境変数から）")
    ap.add_argument("--repo", help="owner/repo（既定は git remote origin）")
    ap.add_argument("--allow-spec", action="store_true",
                    help="マージ済み PR を持つ open な issue（spec の形）をオーナーが「このまま払い出す」と明示したとき")
    ap.add_argument("--allow-duplicate", action="store_true",
                    help="同じ issue の重複セッション（修正側＝push する側、またはレビューの同じフロー）が走っていると聞いたうえで、オーナーが「そのまま進める」と明示したとき")
    ap.add_argument("--session", action="append", type=Path, default=[], help="get_session の結果ファイル")
    ap.add_argument("--since", help="払い出す issue の作成時刻（ISO 8601）。読んだ最も古い行がこれより前に届いたら、"
                    "続きのページを読まずに判定する（重複セッションは issue より前には作られない）。無ければ最後のページまで読む")
    args = ap.parse_args(argv)
    try:
        repo = args.repo or default_repo()
        since = parse_timestamp(args.since) if args.since else None
        if not args.self_id:
            raise ValueError("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
                             "自分の除外が黙って無効になるので止める")
        pages, _ = read_listing(args.pages, args.session, since=since)
        validate_buckets(pages)
    except ListingIncomplete as e:
        print(e, file=sys.stderr)
        return EXIT_INCOMPLETE
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    grouping = group(pages, args.self_id, {args.issue}, repo)
    if grouping.needs_context:
        print(needs_context_message(grouping.needs_context), file=sys.stderr)
        return EXIT_NEEDS_CONTEXT

    stops: list[str] = []
    skills = find_skills(args.flow)
    if not skills:
        stops.append(f"stop flow-not-found フロー語 `{args.flow}` の SKILL.md が見つからない（近い語に読み替えず、オーナーに聞き返す）")
    elif any(invocation_disabled(p) for p in skills):
        stops.append(f"stop flow-not-invocable フロー語 `{args.flow}` は disable-model-invocation: true で、子が Skill ツールから呼べない"
                     "（近い語に読み替えず、オーナーに聞き返す）")
    if not args.allow_duplicate:
        for s in grouping.bundles.get(args.issue, []):
            if args.flow == REVIEW_FLOW:
                duplicate = args.flow in s.tags
                what = "同じ issue・同じフローのセッション"
            else:
                # 修正側（push する側）は、フロー語が違っても同じ `claude/issue-<番号>` に push する。
                duplicate = args.flow in s.tags or not s.reviews(issue_branch(args.issue))
                what = "同じ issue の修正側（push する側）または同じフローのセッション"
            if duplicate:
                stops.append(f"stop duplicate-session {what} {s.id}（{bucket_short(s.bucket)}）が残っている"
                             "（引き継ぐ・止めて新しく立てる・そのまま進める、をオーナーに聞く）")
    if not args.allow_spec and args.flow != REVIEW_FLOW:
        try:
            state = make_fetch(repo)(args.issue)
        except (OSError, KeyError, json.JSONDecodeError) as e:
            print(f"#{args.issue} の issue / PR を取れない: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        if state.state == "open" and any(p.merged for p in state.prs):
            merged = ", ".join(f"#{p.number}" for p in state.prs if p.merged)
            stops.append(f"stop spec-issue open な issue にマージ済み PR（{merged}）がある。spec とみなして払い出さない。"
                         "残りを `/to-tickets` で割ってから、割ったチケットを払い出す"
                         "（オーナーが「このまま払い出す」と明示したときだけ --allow-spec で通す）")
    if stops:
        print("\n".join(stops))
        return EXIT_STOP
    print("pass")
    return 0
