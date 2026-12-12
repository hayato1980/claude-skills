"""`roundtrip close|wait|end`: 往復（レビュー側と修正側のやり取り）の閉じ方と待ちの判定。規則の置き場（判断 0002）。

標準出力の行頭の語（呼び足しの `call` / `rerun` は loop.py と同じ。**`call` は読む・結果を見て再実行、`do` は書く・実行して終わり**）:
`do <tool> <json>`（`delete_trigger` / `create_trigger` / `send_later` を、この順に、そのまま呼ぶ）/ `next-checkin <UTC 時刻>` /
`none`（相手が居ないのでポークは無し）/ `give-up partner-gone|delivery-failed|exhausted|unanswered`（人へ渡す）/ `nothing`（`end` で消すものが無い）。
`close` は常に段 1（1/4）でチェックインを張る（相手が返したときに 5 分へ戻る規則を構造で保証する）。`ambiguous` は `handoff` で終了コード 1。
`wait` は自分の記録の最後の `send_later`（名前の段）と最後のポーク、`get_trigger` の `last_run` / `ended_reason` から次を決める。
`run_once_at` は +2 分（スケジューラは最大 60 秒遅れる）。拒否されたら `close` を再実行する。
終了コード: 0 = 判定 / 2 = 呼び足し（loop.py）/ 1 = 人へ渡す。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from . import results as results_mod
from . import transcript
from .bundles import issue_branch
from .counterpart import Options, Target
from .counterpart import solve as solve_counterpart
from .environment import default_repo, default_self_id
from .loop import EXIT_HANDOFF, Ask, Handoff, Need, Results, current_session_id, drive, open_results, require_self_id
from .self_archive import read_trigger_pages
from .triggers import LADDER, Name, checkin_name, is_own_checkin, parse_name, poke_name

POKE_DELAY = timedelta(minutes=2)
PARTNER_ROLE = {"fixer": "レビュー側", "reviewer": "修正側"}
_TRIGGER_ID = re.compile(r"trig_[A-Za-z0-9]+")


@dataclass(frozen=True)
class Plan:
    """実行する行の列（`do` / `next-checkin` / 判定）。"""

    lines: tuple[str, ...]

    def line(self) -> str:
        return "\n".join(self.lines)


def _do(tool: str, args: dict[str, Any]) -> str:
    return f"do {tool} {json.dumps(args, ensure_ascii=False, separators=(',', ':'))}"


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _own_checkins(results: Results, pr: int, self_id: str) -> list[dict[str, Any]]:
    return [t for page in read_trigger_pages(results) for t in page.data if is_own_checkin(t, pr, self_id)]


def _checkin(pr: int, step: int, now: datetime) -> list[str]:
    message = (f"PR #{pr} のレビュー往復のチェックイン（{step}/{len(LADDER)}）。review-dialogue スキルの runbook の自分の手順を実行し、"
               f"相手が黙っているなら `roundtrip wait --pr {pr}` で次を決めよ。")
    return [_do("send_later", {"delay_minutes": LADDER[step - 1], "message": message, "name": checkin_name(pr, step)}),
            f"next-checkin {_utc(now + timedelta(minutes=LADDER[step - 1]))}"]


def _poke_args(pr: int, role: str, partner_id: str, now: datetime) -> dict[str, Any]:
    return {"name": poke_name(pr, PARTNER_ROLE[role]), "persistent_session_id": partner_id, "run_once_at": _utc(now + POKE_DELAY),
            "initiation": "own_followup",
            "prompt": f"PR #{pr} のレビュー往復で相手がラウンドを終えた。review-dialogue スキルの runbook の自分の手順を実行せよ。"}


def close(results: Results, o: Options, pr: int, role: str, now: datetime) -> Plan:
    verdict = solve_counterpart(results, o)
    if verdict.kind == "ambiguous":
        raise Handoff(f"handoff ambiguous {','.join(verdict.ids)}: 相手の候補が複数ある。人へ渡す")
    old = _own_checkins(results, pr, o.self_id)
    lines = [_do("delete_trigger", {"trigger_id": t["id"]}) for t in old]
    lines.append("none" if verdict.kind == "none" else _do("create_trigger", _poke_args(pr, role, verdict.ids[0], now)))
    return Plan((*lines, *_checkin(pr, 1, now)))


def end(results: Results, pr: int, self_id: str) -> Plan:
    old = _own_checkins(results, pr, self_id)
    return Plan(tuple(_do("delete_trigger", {"trigger_id": t["id"]}) for t in old) or ("nothing",))


def _name(call: transcript.Call) -> Name | None:
    return parse_name(str(call.input.get("name", "")))


def _last_checkin_step(sends: list[transcript.Call], pr: int) -> int:
    for call in reversed(sends):
        parsed = _name(call)
        if parsed and parsed.pr == pr and parsed.kind == "checkin" and parsed.step:
            return parsed.step
    raise Handoff("記録に自分のチェックイン（send_later の名前の段）が無い。`close` から始める")


def _round_pokes(record: list[str], pr: int) -> list[transcript.Call]:
    """今ラウンドのポーク。`close` が出すポークは直後の 1/4（段 1）の send_later の直前に並び、撃ち直しは 1/4 より後に並ぶ。
    1/4 の直前が別の呼び出し（前ラウンドの send_later など）なら、`close` はポークしなかった（`none`）。"""
    where = {json.loads(line).get("uuid"): i for i, line in enumerate(record) if line.strip()}
    calls = sorted((*transcript.calls(record, "send_later"), *transcript.calls(record, "create_trigger")), key=lambda c: where.get(c.uuid, -1))
    first = [i for i, c in enumerate(calls) if c.tool == "send_later" and (n := _name(c)) and n.pr == pr and n.step == 1]
    if not first:
        return []
    start = first[-1]

    def poke(call: transcript.Call) -> bool:
        n = _name(call)
        return call.tool == "create_trigger" and bool(n and n.pr == pr and n.kind == "poke")

    before = [calls[start - 1]] if start > 0 and poke(calls[start - 1]) else []
    return [*before, *(c for c in calls[start + 1:] if poke(c))]


def _asked(record: list[str], pr: int, partner: str) -> bool:
    """今ラウンド（最後の段 1 の `send_later` より後）に、相手へ「まだ待つべきか」を送ったか。"""
    where = {json.loads(line).get("uuid"): i for i, line in enumerate(record) if line.strip()}

    def at(call: transcript.Call) -> int:
        return where.get(call.uuid, -1)

    firsts = [at(c) for c in transcript.calls(record, "send_later") if (n := _name(c)) and n.pr == pr and n.step == 1]
    since = firsts[-1] if firsts else -1
    return any(at(c) > since and c.input.get("session_id") == partner for c in transcript.calls(record, "send_message"))


def wait(results: Results, record: list[str], pr: int, now: datetime, open_threads: int = 0) -> Plan:
    step = _last_checkin_step(transcript.calls(record, "send_later"), pr)
    pokes = _round_pokes(record, pr)
    if not pokes:  # 相手が居なくてポークが無い往復は、ラダーを進めるだけ
        return _advance(step, pr, now, [], open_threads, None, False)
    last = pokes[-1]
    found = _TRIGGER_ID.search(transcript.result_text(last.text))
    if not found:
        raise Handoff("最後のポークの結果から予約の id を読めない")
    need = Need("get_trigger", {"trigger_id": found.group(0)})
    body = results.get(need)
    if body is None:
        raise Ask([need])
    assert isinstance(body, results_mod.TriggerDetail)
    if body.ended_reason == "auto_disabled_session_gone":
        return Plan(("give-up partner-gone",))
    failed = body.last_run.get("status") == "FAILED"
    if failed and len(pokes) >= 2:
        return Plan(("give-up delivery-failed",))
    retry = [_do("create_trigger", {**last.input, "run_once_at": _utc(now + POKE_DELAY)})] if failed else []
    partner = str(last.input.get("persistent_session_id", "")) or None
    return _advance(step, pr, now, retry, open_threads, partner, bool(partner) and _asked(record, pr, partner))


def _advance(step: int, pr: int, now: datetime, before: list[str], open_threads: int, partner: str | None, asked: bool) -> Plan:
    if step >= len(LADDER):
        if open_threads > 0 and partner and asked:  # 確かめても答えが無い
            return Plan(("give-up unanswered",))
        if open_threads > 0 and partner:  # 未対応のスレッドが残るなら、黙って止まらず相手に確かめる
            ask = {"session_id": partner, "message": f"PR #{pr} に未対応のスレッドが {open_threads} 件残ったまま、チェックインを使い切った。まだ待つべきか返答がほしい。"}
            return Plan((_do("send_message", ask), *_checkin(pr, step, now)))
        return Plan(("give-up exhausted",))
    return Plan((*before, *_checkin(pr, step + 1, now)))


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh roundtrip", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["close", "wait", "end"])
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--role", choices=["fixer", "reviewer"], required=True, help="自分の役割")
    ap.add_argument("--issue", type=int, help="issue 番号（タグ issue-<番号>）")
    ap.add_argument("--head", help="PR の head ブランチ。`claude/issue-<番号>` より優先する（`counterpart` と同じ）。issue が無い PR は `--pr` のタグで引く")
    ap.add_argument("--self-id", default=default_self_id())
    ap.add_argument("--repo")
    ap.add_argument("--open-threads", type=int, default=0, help="`wait` 用。未対応のレビュー thread の数（段を使い切ったとき、1 以上なら相手に確かめる）")
    ap.add_argument("--cursor", help="記録の起点（直前の `rerun --cursor <uuid>` の値）")
    ap.add_argument("--now", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        self_id = require_self_id(args.self_id)
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else datetime.now(timezone.utc)
        results, _ = open_results([], [], None, args.cursor)
        if args.action == "close":
            if args.issue is None and not args.head:
                raise ValueError("close には --issue か --head が要る")
            target = Target(args.issue, None if args.issue is not None else args.pr, args.head or issue_branch(args.issue))  # `counterpart` と同じ規則
            o = Options(want="reviewer" if args.role == "fixer" else "fixer", target=target, repo=args.repo or default_repo(),
                        self_id=self_id, since=None, parent=None, child=None, auto=True)
            return drive(lambda r: close(r, o, args.pr, args.role, now), results)
        if args.action == "end":
            return drive(lambda r: end(r, args.pr, self_id), results)
        record = transcript.record(current_session_id()).read_text(encoding="utf-8").splitlines()
        return drive(lambda r: wait(r, record, args.pr, now, args.open_threads), results)
    except (ValueError, Handoff) as e:
        print(e, file=sys.stderr)
        return EXIT_HANDOFF
