"""`roundtrip close|wait|end`: 往復（レビュー側と修正側のやり取り）の閉じ方と待ちの判定。規則の置き場（判断 0002）。

標準出力の行頭の語（呼び足しの `call` / `rerun` は loop.py と同じ。**`call` は読む・結果を見て再実行、`do` は書く・実行して終わり**）:
`do <tool> <json>`（`delete_trigger` / `create_trigger` / `send_later` / `send_message` を、出た順に、そのまま呼ぶ）/ `next-checkin <UTC 時刻>` /
`none`（相手が居ないのでポークは無し）/ `give-up partner-gone|delivery-failed|exhausted|unanswered`（人へ渡す）/ `nothing`（`end` で消すものが無い）。
`close` は常に段 1（1/4）でチェックインを張る（相手が返したときに 5 分へ戻る規則を構造で保証する）。`close --no-poke` はポークを張らず段 1 だけ張り直す（相手の返答を受けて待つとき）。`ambiguous` は `handoff` で終了コード 1。
`wait --open-threads <数>` は修正側用: 段を使い切って未対応スレッドが残れば相手に `send_message` で確かめ（`do send_message`）、確認後の 1 段でも進まなければ `give-up unanswered`。`wait` は自分の記録の最後の `send_later`（名前の段）と最後のポーク、`get_trigger` の `last_run` / `ended_reason` から次を決める。
`close` / `end` が消す自分のチェックインは、記録の `send_later` の結果の予約 id から引く（`list_triggers` は呼ばない。#196）。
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
from collections.abc import Callable
from typing import Any

from . import results as results_mod
from . import transcript
from .bundles import issue_branch
from .counterpart import Options, Target
from .counterpart import independent_needs, solve as solve_counterpart
from .environment import default_repo, default_self_id
from .loop import EXIT_HANDOFF, Ask, Handoff, Need, Results, current_session_id, drive, gather, open_results, require_self_id
from .triggers import LADDER, Name, checkin_name, parse_name, poke_name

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


def _trigger_id(call: transcript.Call) -> str | None:
    found = _TRIGGER_ID.search(transcript.result_text(call.text))
    return found.group(0) if found else None


def _own_checkin_ids(record: list[str], pr: int) -> list[str]:
    """消す自分のチェックインの予約 id。記録のこの PR の最後の `send_later`（チェックイン）だけ（`list_triggers` は引かない。#196）。
    未起動でありうるのは最後の 1 本だけ: `close` は張り直す前に消し、`wait` は前の段が起動してから次を張る。
    結果から id を読めないときは、消し漏らして後で起動しえるので人へ渡す。"""
    sends = [c for c in transcript.calls(record, "send_later") if not c.is_error and (n := _name(c)) and n.pr == pr and n.kind == "checkin"]
    if not sends:
        return []
    tid = _trigger_id(sends[-1])
    if tid is None:
        raise Handoff("最後のチェックイン（send_later）の結果から予約の id を読めない。消し漏らして後で起動しえるので、人へ渡す")
    deleted = {str(c.input.get("trigger_id")) for c in transcript.calls(record, "delete_trigger") if not c.is_error}
    return [] if tid in deleted else [tid]


def _checkin(pr: int, role: str, step: int, now: datetime) -> list[str]:
    message = (f"PR #{pr} のレビュー往復のチェックイン（{step}/{len(LADDER)}）。review-dialogue スキルの runbook の自分の手順を実行し、"
               f"相手が黙っているなら `roundtrip wait --pr {pr} --role {role}` で次を決めよ。")
    return [_do("send_later", {"delay_minutes": LADDER[step - 1], "message": message, "name": checkin_name(pr, step)}),
            f"next-checkin {_utc(now + timedelta(minutes=LADDER[step - 1]))}"]


def _poke_args(pr: int, role: str, partner_id: str, now: datetime) -> dict[str, Any]:
    return {"name": poke_name(pr, PARTNER_ROLE[role]), "persistent_session_id": partner_id, "run_once_at": _utc(now + POKE_DELAY),
            "initiation": "own_followup",
            "prompt": f"PR #{pr} のレビュー往復で相手がラウンドを終えた。review-dialogue スキルの runbook の自分の手順を実行せよ。"}


def close(results: Results, record: list[str], o: Options | None, pr: int, role: str, now: datetime) -> Plan:
    """`o` が None ならポークを張らず、段 1 のチェックインだけ張り直す（`--no-poke`）。"""
    if o is None:
        return Plan((*(_do("delete_trigger", {"trigger_id": t}) for t in _own_checkin_ids(record, pr)), *_checkin(pr, role, 1, now)))
    gather(results, independent_needs(results, o))  # 互いに独立な呼び足しは 1 回の出力にまとめる（#204）
    verdict = solve_counterpart(results, o)
    if verdict.kind == "ambiguous":
        raise Handoff(f"handoff ambiguous {','.join(verdict.ids)}: 相手の候補が複数ある。人へ渡す")
    lines = [_do("delete_trigger", {"trigger_id": t}) for t in _own_checkin_ids(record, pr)]
    lines.append("none" if verdict.kind == "none" else _do("create_trigger", _poke_args(pr, role, verdict.ids[0], now)))
    return Plan((*lines, *_checkin(pr, role, 1, now)))


def end(record: list[str], pr: int) -> Plan:
    return Plan(tuple(_do("delete_trigger", {"trigger_id": t}) for t in _own_checkin_ids(record, pr)) or ("nothing",))


def _name(call: transcript.Call) -> Name | None:
    return parse_name(str(call.input.get("name", "")))


def _last_checkin_step(sends: list[transcript.Call], pr: int) -> int:
    for call in reversed(sends):
        parsed = _name(call)
        if parsed and parsed.pr == pr and parsed.kind == "checkin" and parsed.step:
            return parsed.step
    raise Handoff("記録に自分のチェックイン（send_later の名前の段）が無い。`close` から始める")


def _order(record: list[str]) -> dict[Any, int]:
    return {json.loads(line).get("uuid"): i for i, line in enumerate(record) if line.strip()}


def _round_start(record: list[str], pr: int) -> int:
    """今ラウンドの起点: 記録の最後の段 1 の `send_later` の位置（無ければ -1）。`_round_pokes` と `_sent_confirmation` が共有する。"""
    where = _order(record)
    firsts = [where.get(c.uuid, -1) for c in transcript.calls(record, "send_later") if (n := _name(c)) and n.pr == pr and n.step == 1]
    return firsts[-1] if firsts else -1


def _round_pokes(record: list[str], pr: int) -> list[transcript.Call]:
    """今ラウンドのポーク。`close` が出すポークは直後の 1/4（段 1）の send_later の直前に並び、撃ち直しは 1/4 より後に並ぶ。
    1/4 の直前が別の呼び出し（前ラウンドの send_later など）なら、`close` はポークしなかった（`none`）。"""
    where = _order(record)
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


def _sent_confirmation(record: list[str], pr: int, partner: str) -> bool:
    """今ラウンドに、相手宛ての `send_message`（段を使い切ったときの「まだ待つべきか」）を送ったか。宛先だけで見る（この往復で修正側が相手へ送る `send_message` はこれだけ）。"""
    where = _order(record)
    since = _round_start(record, pr)
    return any(where.get(c.uuid, -1) > since and c.input.get("session_id") == partner for c in transcript.calls(record, "send_message"))


def wait(results: Results, record: list[str], pr: int, role: str, now: datetime, open_threads: int = 0) -> Plan:
    step = _last_checkin_step(transcript.calls(record, "send_later"), pr)
    pokes = _round_pokes(record, pr)
    if not pokes:  # 相手が居なくてポークが無い往復は、ラダーを進めるだけ
        return _advance(step, pr, role, now, [], _exhausted(open_threads, None, False, pr, role))
    last = pokes[-1]
    trigger_id = _trigger_id(last)
    if not trigger_id:
        raise Handoff("最後のポークの結果から予約の id を読めない")
    need = Need("get_trigger", {"trigger_id": trigger_id})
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
    confirmed = bool(partner) and _sent_confirmation(record, pr, partner or "")
    return _advance(step, pr, role, now, retry, _exhausted(open_threads, partner, confirmed, pr, role))


def _ask_args(pr: int, partner: str, open_threads: int) -> dict[str, Any]:
    return {"session_id": partner, "message": f"PR #{pr} に未対応のスレッドが {open_threads} 件残ったまま、チェックインを使い切った。まだ待つべきか返答がほしい。"}


def _exhausted(open_threads: int, partner: str | None, confirmed: bool, pr: int, role: str) -> Callable[[int, datetime], Plan]:
    """段を使い切ったときの判定: 確認する / 確認後も進まない（unanswered） / 従来どおり exhausted。"""
    def decide(step: int, now: datetime) -> Plan:
        if open_threads > 0 and partner and confirmed:
            return Plan(("give-up unanswered",))
        if open_threads > 0 and partner:
            return Plan((_do("send_message", _ask_args(pr, partner, open_threads)), *_checkin(pr, role, step, now)))
        return Plan(("give-up exhausted",))
    return decide


def _advance(step: int, pr: int, role: str, now: datetime, before: list[str], exhausted: Callable[[int, datetime], Plan]) -> Plan:
    if step >= len(LADDER):
        return exhausted(step, now)
    return Plan((*before, *_checkin(pr, role, step + 1, now)))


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
    ap.add_argument("--no-poke", action="store_true", help="`close` 用。ポークを張らず段 1 のチェックインだけ張り直す（相手の返答を受けて待つとき）")
    ap.add_argument("--cursor", help="記録の起点（直前の `rerun --cursor <uuid>` の値）")
    ap.add_argument("--now", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        self_id = require_self_id(args.self_id)
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else datetime.now(timezone.utc)
        results, _ = open_results([], [], None, args.cursor)
        if args.open_threads and (args.action != "wait" or args.role != "fixer"):
            raise ValueError("--open-threads は `wait` を修正側（--role fixer）で呼ぶときだけ付ける")
        record = transcript.record(current_session_id()).read_text(encoding="utf-8").splitlines()
        if args.action == "close" and args.no_poke:
            return drive(lambda r: close(r, record, None, args.pr, args.role, now), results)
        if args.action == "close":
            if args.issue is None and not args.head:
                raise ValueError("close には --issue か --head が要る")
            target = Target(args.issue, None if args.issue is not None else args.pr, args.head or issue_branch(args.issue))  # `counterpart` と同じ規則
            o = Options(want="reviewer" if args.role == "fixer" else "fixer", target=target, repo=args.repo or default_repo(),
                        self_id=self_id, since=None, parent=None, child=None, auto=True)
            return drive(lambda r: close(r, record, o, args.pr, args.role, now), results)
        if args.action == "end":
            return drive(lambda r: end(record, args.pr), results)
        return drive(lambda r: wait(r, record, args.pr, args.role, now, args.open_threads), results)
    except (ValueError, Handoff) as e:
        print(e, file=sys.stderr)
        return EXIT_HANDOFF
