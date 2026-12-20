"""`roundtrip close|wait|end`: 往復（レビュー側と修正側のやり取り）の閉じ方と待ちの判定。規則の置き場（判断 0002）。

標準出力の行頭の語（呼び足しの `call` / `rerun` は loop.py と同じ。**`call` は読む・結果を見て再実行、`do` は書く・実行して終わり**）:
`do <tool> <json>`（`delete_trigger` / `create_trigger` / `send_later` / `send_message` を、出た順に、そのまま呼ぶ）/ `next-checkin <UTC 時刻>` /
`hold owner-merge`（`wait --owner-merge-pending`。オーナーのマージ待ちで次を張らない）/ `warn <予約 id> <理由>`（`end` が拾えない、名前が規則の外で起動前の予約。往復のものなら手で消す）/ `none`（相手が居ないのでポークは無し）/ `give-up partner-gone|delivery-failed|exhausted|unanswered`（人へ渡す）/ `nothing <理由>`（`end` で消すものが無い。行頭の語は `nothing`）。
修正側のこの PR で最初の `close`（記録に段 1 の `send_later` が無い）は、相手を探さず `none`（起動直後のレビュー側へ空のポークを張らない）。`close` は常に段 1（1/4）でチェックインを張る（相手が返したときに 5 分へ戻る規則を構造で保証する）。`close --no-poke` はポークを張らず段 1 だけ張り直す（相手の返答を受けて待つとき）。`ambiguous` は `handoff` で終了コード 1。
修正側の `wait` は、段を使い切ったとき PR の未対応スレッド（`resolved=false`、承認依頼スレッドを除く。レビュー側の番も数える）を自分で数える（`--open-threads <数>` を渡せばそれを使い、取得しない）。残っていれば相手に `send_message` で確かめ（`do send_message`）、確認後の 1 段でも進まなければ `give-up unanswered`。`wait` は自分の記録の最後の `send_later`（名前の段）と最後のポーク、`get_trigger` の `last_run` / `ended_reason` から次を決める。
`close` / `end` が消す自分のチェックインは、記録の `send_later` の結果の予約 id から引く（`list_triggers` は呼ばない。#196）。
`run_once_at` は +2 分（スケジューラは最大 60 秒遅れる）。拒否されたら `close` を再実行する。
終了コード: 0 = 判定 / 2 = 呼び足し（loop.py）/ 1 = 人へ渡す。
標準エラーに、状態ごとの次の動きを `次:` で始まる行で出す（標準出力の行頭の語・終了コードとは独立）。
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from typing import Any

from . import results as results_mod
from . import transcript
from .counterpart import Options, Target
from .counterpart import independent_needs, solve as solve_counterpart
from .environment import current_session_id
from .threads import FetchThreads, count_open
from .launch import Env, declare_common, launch
from .loop import ROUNDTRIP_STEPS, STEP_PREFIX, Ask, Handoff, Need, Results, Solve, TranscriptResults, gather, steps_for
from .triggers import LADDER, Name, checkin_name, parse_name, poke_name

POKE_DELAY = timedelta(minutes=2)
PARTNER_ROLE = {"fixer": "レビュー側", "reviewer": "修正側"}


@dataclass(frozen=True)
class Plan:
    """実行する行の列（`do` / `next-checkin` / 判定）。"""

    lines: tuple[str, ...]

    def line(self) -> str:
        return "\n".join(self.lines)

    def next_steps(self) -> tuple[str, ...]:
        return steps_for(ROUNDTRIP_STEPS, (line.split(" ", 1)[0] for line in self.lines))


def _do(tool: str, args: dict[str, Any]) -> str:
    return f"do {tool} {json.dumps(args, ensure_ascii=False, separators=(',', ':'))}"


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trigger_id(call: transcript.Call) -> str | None:
    return results_mod.read_trigger_id(transcript.result_text(call.text))


@dataclass(frozen=True)
class NoCheckin:
    """消す自分のチェックインが無い。`why` は人が手で消すときの手がかり。"""

    why: str


def _deleted_ids(record: transcript.Record) -> set[str]:
    return {str(c.input.get("trigger_id")) for c in record.calls("delete_trigger") if not c.is_error}


def _own_checkin(record: transcript.Record, pr: int) -> str | NoCheckin:
    """消す自分のチェックインの予約 id。記録のこの PR の最後の `send_later`（チェックイン）だけを見る（`list_triggers` は引かない。#196）。
    未起動でありうるのは最後の 1 本だけ: `close` は張り直す前に消し、`wait` は前の段が起動してから次を張る。
    結果から id を読めないときは、消し漏らして後で起動しえるので人へ渡す。"""
    sends = [c for c in record.calls("send_later") if not c.is_error and (n := _name(c)) and n.pr == pr and n.kind == "checkin"]
    if not sends:
        return NoCheckin(f"記録に PR #{pr} のチェックイン（send_later）が無い。名前が往復の規則（`trigger-name checkin` が出す形）の外の予約は拾えない")
    tid = _trigger_id(sends[-1])
    if tid is None:
        raise Handoff("最後のチェックイン（send_later）の結果から予約の id を読めない。消し漏らして後で起動しえるので、人へ渡す")
    if tid in _deleted_ids(record):
        return NoCheckin(f"記録の最後のチェックイン {tid} は delete_trigger 済み")
    return tid


def _checkin(pr: int, role: str, step: int, now: datetime) -> list[str]:
    message = (f"PR #{pr} のレビュー往復のチェックイン（{step}/{len(LADDER)}）。review-dialogue スキルの runbook の自分の手順を実行し、"
               f"相手が黙っているなら `roundtrip wait --pr {pr} --role {role}` で次を決めよ。")
    return [_do("send_later", {"delay_minutes": LADDER[step - 1], "message": message, "name": checkin_name(pr, step)}),
            f"next-checkin {_utc(now + timedelta(minutes=LADDER[step - 1]))}"]


def _poke_args(pr: int, role: str, partner_id: str, now: datetime) -> dict[str, Any]:
    return {"name": poke_name(pr, PARTNER_ROLE[role]), "persistent_session_id": partner_id, "run_once_at": _utc(now + POKE_DELAY),
            "initiation": "own_followup",
            "prompt": f"PR #{pr} のレビュー往復で相手がラウンドを終えた。review-dialogue スキルの runbook の自分の手順を実行せよ。"}


def close(results: Results, record: transcript.Record, o: Options | None, pr: int, role: str, now: datetime) -> Plan:
    """`o` が None ならポークを張らず、段 1 のチェックインだけ張り直す（`--no-poke`）。"""
    if o is None:
        return Plan((*_delete_own_checkin(record, pr), *_checkin(pr, role, 1, now)))
    if role == "fixer" and _first_close(record, pr):
        # レビュー側は起動直後で、R1 を投稿したあとに自分のポークを張る。今張ると行き違って空の起床が出る。
        return Plan(("none", *_checkin(pr, role, 1, now)))
    gather(results, independent_needs(results, o))  # 互いに独立な呼び足しは 1 回の出力にまとめる（#204）
    verdict = solve_counterpart(results, o)
    if verdict.kind == "ambiguous":
        raise Handoff(f"handoff ambiguous {','.join(verdict.ids)}: 相手の候補が複数ある。人へ渡す")
    lines = list(_delete_own_checkin(record, pr))
    lines.append("none" if verdict.kind == "none" else _do("create_trigger", _poke_args(pr, role, verdict.ids[0], now)))
    return Plan((*lines, *_checkin(pr, role, 1, now)))


def _delete_own_checkin(record: transcript.Record, pr: int) -> tuple[str, ...]:
    tid = _own_checkin(record, pr)
    return () if isinstance(tid, NoCheckin) else (_do("delete_trigger", {"trigger_id": tid}),)


def _outside_rule(record: transcript.Record, now: datetime) -> list[str]:
    """名前が往復の規則の外で、記録の中で消されていない、まだ起動していない `send_later` の警告。`end` は名前の規則でしか自分の予約を探さないので拾えず、アーカイブ後に届く。
    起動時刻（結果の `fire_at`）が今より前なら起動済みで届かないので出さない。読めないときは出す。"""
    deleted = _deleted_ids(record)
    out: list[str] = []
    for c in record.calls("send_later"):
        name = str(c.input.get("name", ""))
        try:
            text = transcript.result_text(c.text)
        except ValueError:  # 往復と無関係かもしれない予約の結果が読めなくても、`end` 全体は止めない
            text = ""
        tid = results_mod.read_trigger_id(text)
        fire_at = results_mod.read_fire_at(text)
        if c.is_error or parse_name(name) or tid in deleted or (fire_at is not None and fire_at <= now):
            continue
        out.append(f"warn {tid or '(id を読めない)'} 名前（{name or '無し'}）が往復の規則の外で `end` は拾えない。往復の予約なら `delete_trigger` で手で消す（往復と無関係なら無視してよい）")
    return out


def end(record: transcript.Record, pr: int, now: datetime) -> Plan:
    own = _own_checkin(record, pr)
    head = (f"nothing {own.why}",) if isinstance(own, NoCheckin) else (_do("delete_trigger", {"trigger_id": own}),)
    return Plan((*head, *_outside_rule(record, now)))


def _name(call: transcript.Call) -> Name | None:
    return parse_name(str(call.input.get("name", "")))


def _last_checkin_step(sends: list[transcript.Call], pr: int) -> int:
    for call in reversed(sends):
        parsed = _name(call)
        if parsed and parsed.pr == pr and parsed.kind == "checkin" and parsed.step:
            return parsed.step
    raise Handoff("記録に自分のチェックイン（send_later の名前の段）が無い", step=f"{STEP_PREFIX} `roundtrip close` から始める（人へは渡さない）")


def _round_start(record: transcript.Record, pr: int) -> int:
    """今ラウンドの起点: 記録の最後の段 1 の `send_later` の位置（無ければ -1）。`_round_pokes` と `_sent_confirmation` が共有する。"""
    firsts = [c.line for c in record.calls("send_later") if (n := _name(c)) and n.pr == pr and n.step == 1]
    return firsts[-1] if firsts else -1


def _first_close(record: transcript.Record, pr: int) -> bool:
    """この PR で最初の `close` か（記録に、この PR の段 1 の `send_later` がまだ無い）。"""
    return _round_start(record, pr) < 0


def _round_pokes(record: transcript.Record, pr: int) -> list[transcript.Call]:
    """今ラウンドのポーク。`close` が出すポークは直後の 1/4（段 1）の send_later の直前に並び、撃ち直しは 1/4 より後に並ぶ。
    1/4 の直前が別の呼び出し（前ラウンドの send_later など）なら、`close` はポークしなかった（`none`）。"""
    calls = sorted((*record.calls("send_later"), *record.calls("create_trigger")), key=lambda c: c.line)
    first = [i for i, c in enumerate(calls) if c.tool == "send_later" and (n := _name(c)) and n.pr == pr and n.step == 1]
    if not first:
        return []
    start = first[-1]

    def poke(call: transcript.Call) -> bool:
        n = _name(call)
        return call.tool == "create_trigger" and bool(n and n.pr == pr and n.kind == "poke")

    before = [calls[start - 1]] if start > 0 and poke(calls[start - 1]) else []
    return [*before, *(c for c in calls[start + 1:] if poke(c))]


def _sent_confirmation(record: transcript.Record, pr: int, partner: str) -> bool:
    """今ラウンドに、相手宛ての `send_message`（段を使い切ったときの「まだ待つべきか」）を送ったか。宛先だけで見る（この往復で修正側が相手へ送る `send_message` はこれだけ）。"""
    since = _round_start(record, pr)
    return any(c.line > since and c.input.get("session_id") == partner for c in record.calls("send_message"))


def _hold_owner_merge(record: transcript.Record, pr: int) -> Plan:
    """オーナーのマージ待ち: 次の段を張らず、自分の最後のチェックインを消して待機を示す（起きるのは購読の merged イベント）。"""
    return Plan((*_delete_own_checkin(record, pr), "hold owner-merge"))


def wait(results: Results, record: transcript.Record, pr: int, role: str, now: datetime, count_open_threads: Callable[[], int]) -> Plan:
    step = _last_checkin_step(record.calls("send_later"), pr)
    pokes = _round_pokes(record, pr)
    if not pokes:  # 相手が居なくてポークが無い往復は、ラダーを進めるだけ
        return _advance(pr, role, step, now, [], _exhausted(count_open_threads, None, False, pr, role))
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
    return _advance(pr, role, step, now, retry, _exhausted(count_open_threads, partner, confirmed, pr, role))


def _ask_args(pr: int, partner: str, open_threads: int) -> dict[str, Any]:
    return {"session_id": partner, "message": f"PR #{pr} に未対応のスレッドが {open_threads} 件残ったまま、チェックインを使い切った。まだ待つべきか返答がほしい。"}


def _exhausted(count_open_threads: Callable[[], int], partner: str | None, confirmed: bool, pr: int, role: str) -> Callable[[int, datetime], Plan]:
    """段を使い切ったときの判定: 確認する / 確認後も進まない（unanswered） / 従来どおり exhausted。未対応の数は、ここ（段を使い切ったとき）で初めて数える。"""
    def decide(step: int, now: datetime) -> Plan:
        count = count_open_threads() if partner else 0
        if not partner or count == 0:
            return Plan(("give-up exhausted",))
        if confirmed:
            return Plan(("give-up unanswered",))
        return Plan((_do("send_message", _ask_args(pr, partner, count)), *_checkin(pr, role, step, now)))
    return decide


def _advance(pr: int, role: str, step: int, now: datetime, before: list[str], exhausted: Callable[[int, datetime], Plan]) -> Plan:
    if step >= len(LADDER):
        return exhausted(step, now)
    return Plan((*before, *_checkin(pr, role, step + 1, now)))


def run(argv: list[str], make_fetch: Callable[[str], FetchThreads]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh roundtrip", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["close", "wait", "end"])
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--role", choices=["fixer", "reviewer"], required=True, help="自分の役割")
    ap.add_argument("--issue", type=int, help="issue 番号（タグ issue-<番号>）")
    ap.add_argument("--head", help="PR の head ブランチ。`claude/issue-<番号>` より優先する（`counterpart` と同じ）。issue が無い PR は `--pr` のタグで引く")
    ap.add_argument("--open-threads", type=int, default=None, help="`wait` 用。未対応のレビュー thread の数（段を使い切ったとき、1 以上なら相手に確かめる）。付けなければ `wait` が PR のスレッドから自分で数える（`resolved=false` で承認依頼スレッドを除く）")
    ap.add_argument("--owner-merge-pending", action="store_true", help="`wait` を修正側で呼ぶときだけ。PR に `needs-owner-merge` が付き、未対応のスレッドが無い（承認依頼スレッドを除く）とき付ける。次の段を張らず、最後のチェックインを消して待つ")
    ap.add_argument("--no-poke", action="store_true", help="`close` 用。ポークを張らず段 1 のチェックインだけ張り直す（相手の返答を受けて待つとき）")
    ap.add_argument("--now", help=argparse.SUPPRESS)
    declare_common(ap)
    args = ap.parse_args(argv)

    def setup(env: Env) -> tuple[Results, Solve]:
        self_id = env.required_self_id
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else datetime.now(timezone.utc)
        record = transcript.Record.read(current_session_id())
        results = TranscriptResults.from_record(record, args.cursor)
        if args.open_threads and (args.action != "wait" or args.role != "fixer"):
            raise ValueError("--open-threads は `wait` を修正側（--role fixer）で呼ぶときだけ付ける")
        if args.owner_merge_pending and (args.action != "wait" or args.role != "fixer" or args.open_threads):
            raise ValueError("--owner-merge-pending は `wait` を修正側（--role fixer）で、--open-threads なしで呼ぶときだけ付ける（未対応のスレッドが無い、承認依頼スレッドを除く）")
        if args.action == "close" and args.no_poke:
            return results, lambda r: close(r, record, None, args.pr, args.role, now)
        if args.action == "close":
            o = Options(want="reviewer" if args.role == "fixer" else "fixer", target=Target.of(args.issue, args.pr, args.head),
                        repo=env.repo, self_id=self_id, auto=True)
            return results, lambda r: close(r, record, o, args.pr, args.role, now)
        if args.action == "end":
            return results, lambda r: end(record, args.pr, now)
        if args.owner_merge_pending:
            return results, lambda r: _hold_owner_merge(record, args.pr)
        def count_open_threads() -> int:
            if args.role == "reviewer":
                return 0  # レビュー側は数えない（`--open-threads` も付けられない）
            if args.open_threads is not None:
                return args.open_threads
            return count_open(make_fetch(env.repo)(args.pr))

        return results, lambda r: wait(r, record, args.pr, args.role, now, count_open_threads)

    return launch(args, setup, with_next_steps=True)
