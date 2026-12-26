"""`roundtrip close|wait|end`: 往復（レビュー側と修正側のやり取り）の閉じ方と待ちの判定。規則の置き場（判断 0002）。

標準出力の行頭の語（呼び足しの `call` / `rerun` は loop.py と同じ。**`call` は読む・結果を見て再実行、`do` は書く・実行して終わり**）:
`do <tool> <json>`（`delete_trigger` / `create_trigger` / `send_later` / `send_message` を、出た順に、そのまま呼ぶ）/ `next-checkin <UTC 時刻>` /
`hold owner-merge` / `hold owner`（修正側の `wait`。オーナー待ちで次を張らない）/ `conflict <説明>` / `unchecked <説明>`（修正側の `wait`。コンフリクトがある / 確かめられなかった）/ `warn <予約 id> <理由>`（`end` が拾えない、名前が規則の外で起動前の予約。往復のものなら手で消す）/ `none`（相手が居ないのでポークは無し）/ `give-up partner-gone|delivery-failed|exhausted|unanswered`（人へ渡す）/ `nothing <理由>`（`end` で消すものが無い。行頭の語は `nothing`）。
`end --merged`（レビュー側がマージを確かめたあと）は、`close` と同じ規則で修正側を引き、retro-closeout 宛てのポーク（`do create_trigger`）を出してから自分のチェックインを消す（`do delete_trigger`）。相手が居なければ `none`、複数なら `ambiguous` で終了コード 1。成功済みのマージ通知のポークは張り直さない（ラウンドのポークとは `prompt` で見分ける）。
レビュー側の `close` は、相手を引かず、ポークも張らない（修正側は PR の購読で起きる）。例外は、`--poke` を付けたときと、PR に修正側の `wait` が `hold` するラベル（`OWNER_WAIT_LABELS`）が付いているとき（読めないときも）。
修正側のこの PR で最初の `close`（記録に段 1 の `send_later` が無い）は、相手を探さず `none`（起動直後のレビュー側へ空のポークを張らない）。`close` は新しいポークを出すとき、自分がこの PR で張ったラウンドのポークのうち未起動のもの（`run_once_at` が今より後で、記録の中で消されていない）を先に消す（`do delete_trigger`）。起動済みのポークとマージ通知のポークは残す。`close` は常に段 1（1/4）でチェックインを張る（相手が返したときに 5 分へ戻る規則を構造で保証する）。`close --no-poke` はポークを張らず段 1 だけ張り直す（相手の返答を受けて待つとき）。`ambiguous` は `handoff` で終了コード 1。
修正側の `wait` は毎回 PR を 1 回だけ読み（オーナー待ち・コンフリクトの有無・head をこの 1 回から決める）、ラベルに `needs-owner-merge`（`hold owner-merge`）か `ready-for-human`（`hold owner`）が付いていて未対応スレッドが 0 なら、相手や段に関わらず hold する（`--owner-merge-pending` を渡せば何も読まずに `hold owner-merge`）。読めなければ警告して相手を待つ判定だけを出し、それが `give-up` になるときは終了コード 1（打ち切りにしない）。
相手を待つ判定を出す修正側の `wait` は、PR の `mergeable_state` が `dirty` なら `conflict …`、`unknown` は少し待って PR を 1 回だけ取り直してもそのままか、PR を読めなければ `unchecked …` を、最後の行（`next-checkin` / `give-up`）の前に足す（判定そのものは変えない。hold のときは、この行を出さず、取り直しもしない）。判定が失敗で人へ渡すときは、同じ行を標準エラーの理由に添え、`次:` も足す。
修正側の `wait` は、段を使い切ったとき PR の未対応スレッド（`resolved=false`、承認依頼スレッドを除く。レビュー側の番も数える）を自分で数える（`--open-threads <数>` を渡せばそれを使い、取得しない）。残っていれば相手に `send_message` で確かめ（`do send_message`）、確認後の 1 段でも進まなければ `give-up unanswered`。0 件なら、打ち切る前にレビュー側の状態を見る（相手は `counterpart` と同じ規則で引き直す。`--issue` / `--head` が無ければ PR の head から）: 未起動（PENDING）なら起動の依頼を `do send_message` で往復に 1 通だけ出して同じ段で待ち、動いていれば（RUNNING）同じ段で 2 回まで待ち直し、それ以外と相手を引けないときは `give-up exhausted`。`wait` は自分の記録の最後の `send_later`（名前の段）と最後のポーク、`get_trigger` の `last_run` / `ended_reason` から次を決める。
`close` / `end` が消す自分のチェックインは、記録の `send_later` の結果の予約 id から引く（`list_triggers` は呼ばない。#196）。
`run_once_at` は +2 分（スケジューラは最大 60 秒遅れる）。`do` 行が最初に失敗した行で止め、残りは呼ばずに同じサブコマンドを再実行する（拒否を含む）。失敗した呼び出しは記録の事実に数えず（`round_facts.py`）、成功済みのポークは張り直さない。失敗が常に最後の行になるので、`wait` が前の段を消さずに次の段を張る前提も崩れない。
終了コード: 0 = 判定 / 2 = 呼び足し（loop.py）/ 1 = 人へ渡す。
標準エラーに、状態ごとの次の動きを `次:` で始まる行で出す（標準出力の行頭の語・終了コードとは独立）。
"""

from __future__ import annotations

import argparse
import functools
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from typing import Any

from . import results as results_mod
from . import transcript
from .bundles import PENDING, RUNNING, issue_of
from .counterpart import Options, Target
from .counterpart import solve as solve_counterpart
from .environment import current_session_id
from .judge import PullRequest
from .port import GitHub
from .threads import count_open
from .launch import Env, declare_common, launch
from .listing import read_session_details
from .round_facts import NoCheckin, RoundFacts
from .loop import (FIRST_CLOSE_STEPS, HANDOFF_ERRORS, HANDOFF_STEP, ROUNDTRIP_STEPS, UNPOKED_REVIEWER_STEPS, Handoff, Need, Solve,
                   TranscriptResults, require, steps_for)
from .triggers import LADDER, advance, checkin_name, poke_name

# 相手（レビュー側）の session id を引く。引けなければ None。
FindReviewer = Callable[[TranscriptResults], str | None]
POKE_DELAY = timedelta(minutes=2)
PARTNER_ROLE = {"fixer": "レビュー側", "reviewer": "修正側"}
# PR のラベル → 修正側の `wait` がオーナー待ちと判定したときに出す行。両方付いていれば先の行。
OWNER_WAIT_LABELS = {"ready-for-human": "hold owner", "needs-owner-merge": "hold owner-merge"}  # 両方なら、待ちがマージに限らない方を出す
ROUND_PROMPT = "PR #{pr} のレビュー往復で相手がラウンドを終えた。review-dialogue スキルの runbook の自分の手順を実行せよ。"
# `mergeable_state` が `unknown`（GitHub が計算中）のときに、取り直す前に待つ秒数。
MERGEABLE_RECHECK_SECONDS = 20
MERGED_PROMPT = "PR #{pr} がマージされた。dev-workflow の retro-closeout スキルを実行せよ。"
# 未起動のレビュー側へ送る起動の依頼。指摘や変更の要約は載せない（判断 0002 の 7・8）。
START_REQUEST = "PR #{pr} のレビューを始めてほしい。"
# 動いているレビュー側を、段を使い切ったあとに待ち直す回数の上限（ラウンドごと）。1 回は最後の段の間隔で、止まったまま RUNNING の相手を待ち続けないためのもの。
RUNNING_RECHECKS = 2
# 未対応のスレッドを相手に確かめる `send_message` の結び。同じ相手へのほかの知らせと、これで見分ける。
QUESTION_TAIL = "チェックインを使い切った。まだ待つべきか返答がほしい。"


@dataclass(frozen=True)
class Plan:
    """実行する行の列（`do` / `next-checkin` / 判定）。"""

    lines: tuple[str, ...]
    steps: dict[str, str] = field(default_factory=lambda: ROUNDTRIP_STEPS)  # 行頭の語 → 次の動きの表

    def line(self) -> str:
        return "\n".join(self.lines)

    def next_steps(self) -> tuple[str, ...]:
        return steps_for(self.steps, (line.split(" ", 1)[0] for line in self.lines))


@dataclass(frozen=True)
class Side:
    """自分の側: 役割と、修正側が dispatch したレビュー側の id（`--child`）。チェックインの文面の `wait` の呼び方は、この 2 つから組む。"""

    role: str
    child: str | None = None

    def wait_command(self, pr: int) -> str:
        child = f" --child {self.child}" if self.child else ""
        return f"roundtrip wait --pr {pr} --role {self.role}{child}"


def _do(tool: str, args: dict[str, Any]) -> str:
    return f"do {tool} {json.dumps(args, ensure_ascii=False, separators=(',', ':'))}"


def _utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _checkin_head(pr: int, step: int, note: str) -> str:
    """文面の最初の文。`--child` の有無で変わらないので、同じ段の待ち直しはこれで数える。"""
    return f"PR #{pr} のレビュー往復のチェックイン（{step}/{len(LADDER)}{note}）。"


def _checkin_message(pr: int, me: Side, step: int, note: str = "") -> str:
    return (f"{_checkin_head(pr, step, note)}review-dialogue スキルの runbook の自分の手順を実行し、"
            f"相手が黙っているなら `{me.wait_command(pr)}` で次を決めよ。")


def _checkin(pr: int, me: Side, step: int, now: datetime, note: str = "") -> list[str]:
    message = _checkin_message(pr, me, step, note)
    return [_do("send_later", {"delay_minutes": LADDER[step - 1], "message": message, "name": checkin_name(pr, step)}),
            f"next-checkin {_utc(now + timedelta(minutes=LADDER[step - 1]))}"]


def _poke_args(pr: int, role: str, partner_id: str, now: datetime, prompt: str) -> dict[str, Any]:
    return {"name": poke_name(pr, PARTNER_ROLE[role]), "persistent_session_id": partner_id, "run_once_at": _utc(now + POKE_DELAY),
            "initiation": "own_followup", "prompt": prompt}


def _poke_line(results: TranscriptResults, o: Options, pr: int, role: str, now: datetime, prompt: str) -> str:
    """相手を引いてポークの `do` 行を返す（相手が居なければ `none`）。`close` と `end --merged` が共有する（相手の規則は counterpart.py）。"""
    verdict = solve_counterpart(results, o)
    if verdict.kind == "ambiguous":
        raise Handoff(f"handoff ambiguous {','.join(verdict.ids)}: 相手の候補が複数ある。人へ渡す")
    return "none" if verdict.kind == "none" else _do("create_trigger", _poke_args(pr, role, verdict.ids[0], now, prompt))


def close(results: TranscriptResults, facts: RoundFacts, o: Options | None, me: Side, now: datetime) -> Plan:
    """`o` が None ならポークを張らず、相手も引かずに、段 1 のチェックインだけ張り直す（`--no-poke` と、レビュー側の往復中の `close`）。"""
    pr = facts.pr
    if o is None:
        steps = UNPOKED_REVIEWER_STEPS if me.role == "reviewer" else ROUNDTRIP_STEPS
        return Plan((*_delete_own_checkin(facts), *_checkin(pr, me, 1, now)), steps=steps)
    if me.role == "fixer" and facts.first_close:
        # レビュー側は起動直後で、これから PR を読む。今ポークすると、することの無い起床が出る。
        return Plan(("none", *_checkin(pr, me, 1, now)), steps=FIRST_CLOSE_STEPS)
    if facts.poke_pending():  # 前の `close` はポークまで張って止まった。再実行で二重に張らない
        return Plan((*_delete_own_checkin(facts), *_checkin(pr, me, 1, now)))
    prompt = ROUND_PROMPT.format(pr=pr)
    poke = _poke_line(results, o, pr, me.role, now, prompt)
    # 起動前のポークが残ったまま新しいポークを張ると、相手が 2 度起きる。
    stale = () if poke == "none" else facts.unfired_poke_ids(prompt, now)
    return Plan((*_delete_own_checkin(facts), *(_do("delete_trigger", {"trigger_id": tid}) for tid in stale), poke, *_checkin(pr, me, 1, now)))


def _delete_own_checkin(facts: RoundFacts) -> tuple[str, ...]:
    tid = facts.own_checkin()
    return () if isinstance(tid, NoCheckin) else (_do("delete_trigger", {"trigger_id": tid}),)


def _outside_rule(facts: RoundFacts, now: datetime) -> list[str]:
    return [f"warn {r.trigger_id or '(id を読めない)'} 名前（{r.name or '無し'}）が往復の規則の外で `end` は拾えない。往復の予約なら `delete_trigger` で手で消す（往復と無関係なら無視してよい）"
            for r in facts.pending_outside_rule(now)]


def end(facts: RoundFacts, now: datetime) -> Plan:
    own = facts.own_checkin()
    head = (f"nothing {own.why}",) if isinstance(own, NoCheckin) else (_do("delete_trigger", {"trigger_id": own}),)
    return Plan((*head, *_outside_rule(facts, now)))


def end_merged(results: TranscriptResults, facts: RoundFacts, o: Options, now: datetime) -> Plan:
    """マージ後の閉じ方（レビュー側）: 修正側を retro-closeout でポークし、自分のチェックインを消す。"""
    pr = facts.pr
    prompt = MERGED_PROMPT.format(pr=pr)
    if facts.poke_pending(prompt):  # 前の `end --merged` はポークまで張って止まった。再実行で二重に張らない
        return end(facts, now)
    return Plan((_poke_line(results, o, pr, "reviewer", now, prompt), *end(facts, now).lines))


def _hold(facts: RoundFacts, line: str) -> Plan:
    """オーナー待ち: 次の段を張らず、自分の最後のチェックインを消して待機を示す（起きるのは購読の PR イベントと相手のポーク）。"""
    return Plan((*_delete_own_checkin(facts), line))


def _with_note(plan: Plan, note: str | None) -> Plan:
    """知らせの行を、最後の行（`next-checkin` / `give-up`）の前に足す。`do` 行の後ろなので、チェックインを張ってから知らせに取りかかれる。"""
    return plan if note is None else Plan((*plan.lines[:-1], note, plan.lines[-1]), steps=plan.steps)


def wait(results: TranscriptResults, facts: RoundFacts, me: Side, now: datetime, owner_hold: Callable[[], str | None],
         count_open_threads: Callable[[], int], find_reviewer: FindReviewer, conflict_note: Callable[[], str | None]) -> Plan:
    """オーナー待ちなら hold、でなければ相手を待つ判定（コンフリクトの知らせ付き）。オーナー待ちかを読めないときは、打ち切り（`give-up`）だけは出さずに失敗にする。
    失敗で人へ渡すときも、知らせは落とさない。"""
    hold, unreadable = None, None
    try:
        hold = owner_hold()
    except ValueError as e:
        unreadable = e
    if hold:
        return _hold(facts, hold)
    try:
        plan = _wait_partner(results, facts, me, now, count_open_threads, find_reviewer)
        if unreadable:
            if any(line.startswith("give-up") for line in plan.lines):  # オーナー待ちの PR を「相手が来ない」扱いにしない
                raise unreadable
            print(f"オーナー待ちかを確かめられないので、相手を待つ判定だけを出す: {unreadable}", file=sys.stderr)
    except HANDOFF_ERRORS as e:
        note = conflict_note()
        if note is None:
            raise
        step = e.step if isinstance(e, Handoff) else HANDOFF_STEP
        raise Handoff(f"{e}\n{note}", "\n".join((*steps_for(ROUNDTRIP_STEPS, [note.split(" ", 1)[0]]), step))) from e
    return _with_note(plan, conflict_note())


def _wait_partner(results: TranscriptResults, facts: RoundFacts, me: Side, now: datetime, count_open_threads: Callable[[], int],
                  find_reviewer: FindReviewer) -> Plan:
    pr = facts.pr
    step = facts.last_step()
    last = facts.last_poke
    if last is None:  # 最後の `close` でポークしていない（レビュー側の普段の形・`--no-poke`・相手が居ない）。ラダーを進めるだけ
        return _advance(pr, me, step, now, [], _exhausted(results, facts, count_open_threads, find_reviewer, None, False, me))
    body = require(results, Need("get_trigger", {"trigger_id": last.trigger_id()}), results_mod.TriggerDetail)
    if body.ended_reason == "auto_disabled_session_gone":
        return Plan(("give-up partner-gone",))
    failed = body.last_run.get("status") == "FAILED"
    if failed and facts.poke_count >= 2:
        return Plan(("give-up delivery-failed",))
    retry = [_do("create_trigger", last.retry_args(_utc(now + POKE_DELAY)))] if failed else []
    partner = last.partner
    confirmed = bool(partner) and facts.sent_confirmation(partner or "", QUESTION_TAIL)
    return _advance(pr, me, step, now, retry, _exhausted(results, facts, count_open_threads, find_reviewer, partner, confirmed, me))


def _ask_args(pr: int, partner: str, open_threads: int) -> dict[str, Any]:
    return {"session_id": partner, "message": f"PR #{pr} に未対応のスレッドが {open_threads} 件残ったまま、{QUESTION_TAIL}"}


def _before_giving_up(results: TranscriptResults, facts: RoundFacts, partner: str, me: Side, step: int, now: datetime) -> Plan:
    """未対応のスレッドが無いまま段を使い切った修正側が、打ち切る前にレビュー側の状態を見る（判断 0002 の 8）。"""
    pr = facts.pr
    request = START_REQUEST.format(pr=pr)
    if facts.message_pending(request):  # 前の `wait` は依頼を送って止まった。待たずに打ち切らない
        return Plan(tuple(_checkin(pr, me, step, now)))
    status = read_session_details(results, [partner], None)[partner].status  # 読むのは status だけで、source は使わない
    if status == PENDING and not facts.sent_message(request):
        return Plan((_do("send_message", {"session_id": partner, "message": request}), *_checkin(pr, me, step, now)))
    recheck = "、相手が動いているので待ち直し"
    if status == RUNNING and facts.checkins_since_close(_checkin_head(pr, step, recheck)) < RUNNING_RECHECKS:
        return Plan(tuple(_checkin(pr, me, step, now, recheck)))
    return Plan(("give-up exhausted",))


def _exhausted(results: TranscriptResults, facts: RoundFacts, count_open_threads: Callable[[], int], find_reviewer: FindReviewer,
               partner: str | None, confirmed: bool, me: Side) -> Callable[[int, datetime], Plan]:
    """段を使い切ったときの判定。レビュー側は打ち切る。修正側は、未対応のスレッドが 0 件ならレビュー側の状態を見て決め、
    残っていれば確認する / 確認後も進まない（unanswered） / 確認の宛先が無ければ exhausted。未対応の数は、ここ（段を使い切ったとき）で初めて数える。"""
    def decide(step: int, now: datetime) -> Plan:
        if me.role == "reviewer":
            return Plan(("give-up exhausted",))
        count = count_open_threads()
        if count == 0:
            reviewer = find_reviewer(results)  # ポークの宛先は使わない。相手が入れ替わっていることがある
            return _before_giving_up(results, facts, reviewer, me, step, now) if reviewer else Plan(("give-up exhausted",))
        if not partner:
            return Plan(("give-up exhausted",))
        if confirmed:
            return Plan(("give-up unanswered",))
        return Plan((_do("send_message", _ask_args(facts.pr, partner, count)), *_checkin(facts.pr, me, step, now)))
    return decide


def _advance(pr: int, me: Side, step: int, now: datetime, before: list[str], exhausted: Callable[[int, datetime], Plan]) -> Plan:
    nxt = advance(step)
    if nxt is None:
        return exhausted(step, now)
    return Plan((*before, *_checkin(pr, me, nxt, now)))


def run(argv: list[str], make_github: Callable[[str], GitHub]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh roundtrip", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["close", "wait", "end"])
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--role", choices=["fixer", "reviewer"], required=True, help="自分の役割")
    ap.add_argument("--issue", type=int, help="issue 番号（タグ issue-<番号>）")
    ap.add_argument("--head", help="PR の head ブランチ。`claude/issue-<番号>` より優先する（`counterpart` と同じ）。issue が無い PR は `--pr` のタグで引く")
    ap.add_argument("--child", help="`close` / `wait` を修正側で呼ぶときだけ。自分が dispatch したレビュー側の session id。先にこれだけを `get_session` で確かめ、相手なら自分の `get_session` も子の一覧も読まない（`counterpart --child` と同じ規則）。チェックインの文面の `wait` の呼び方にも載せる")
    ap.add_argument("--open-threads", type=int, default=None, help="`wait` 用。未対応のレビュー thread の数（0 で待ちのラベルが付いていればオーナー待ち。段を使い切ったとき 1 以上なら相手に確かめる）。付けなければ `wait` が PR のスレッドから自分で数える（`resolved=false` で承認依頼スレッドを除く）")
    ap.add_argument("--owner-merge-pending", action="store_true", help="`wait` を修正側で呼ぶときだけ。付けなくても `wait` がラベルとスレッドを読んで判定する。付ければ読まずに `hold owner-merge`（次の段を張らず、最後のチェックインを消して待つ）")
    ap.add_argument("--merged", action="store_true", help="`end` をレビュー側（--role reviewer）で、マージを確かめたあとに呼ぶときだけ。修正側を retro-closeout でポークし、自分のチェックインを消す")
    ap.add_argument("--no-poke", action="store_true", help="`close` 用。ポークを張らず段 1 のチェックインだけ張り直す（相手の返答を受けて待つとき）")
    ap.add_argument("--poke", action="store_true", help="`close` をレビュー側（--role reviewer）で呼ぶときだけ。修正側を引いてポークする。付けなくても、PR に `needs-owner-merge` か `ready-for-human` が付いていればポークする。どちらでもなければ段 1 のチェックインだけ張り直す（修正側は PR の購読で起きる）")
    ap.add_argument("--now", help=argparse.SUPPRESS)
    declare_common(ap)
    args = ap.parse_args(argv)

    def setup(env: Env) -> tuple[TranscriptResults, Solve]:
        self_id = env.required_self_id
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else datetime.now(timezone.utc)
        record = transcript.Record.read(current_session_id())
        results = TranscriptResults.from_record(record, args.cursor)
        facts = RoundFacts.read(record, args.pr)
        if args.open_threads and (args.action != "wait" or args.role != "fixer"):
            raise ValueError("--open-threads は `wait` を修正側（--role fixer）で呼ぶときだけ付ける")
        if args.owner_merge_pending and (args.action != "wait" or args.role != "fixer" or args.open_threads):
            raise ValueError("--owner-merge-pending は `wait` を修正側（--role fixer）で、--open-threads なしで呼ぶときだけ付ける（未対応のスレッドが無い、承認依頼スレッドを除く）")
        if args.child and (args.action == "end" or args.role != "fixer"):
            raise ValueError("--child は `close` / `wait` を修正側（--role fixer）で呼ぶときだけ付ける")
        if args.merged and (args.action != "end" or args.role != "reviewer"):
            raise ValueError("--merged は `end` をレビュー側（--role reviewer）で呼ぶときだけ付ける")
        if args.poke and (args.action != "close" or args.role != "reviewer" or args.no_poke):
            raise ValueError("--poke は `close` をレビュー側（--role reviewer）で、--no-poke なしで呼ぶときだけ付ける")
        me = Side(args.role, args.child)

        def options(want: str, issue: int | None = args.issue, head: str | None = args.head) -> Options:  # 相手を引く側（`close`・`end --merged`・`wait`）はここで組む。対象の指定が足りなければ ValueError（再実行なら Handoff）
            return Options(want=want, target=Target.of(issue, args.pr, head, rerun=args.cursor is not None), repo=env.repo, self_id=self_id, child=args.child)

        @functools.cache
        def first_read() -> PullRequest | ValueError:
            try:
                return make_github(env.repo).pull(args.pr)
            except ValueError as e:
                return e

        def read_pull() -> PullRequest:
            """この判定で使う PR の値。最初に要るときに 1 回だけ読み、読めなかったことも覚える（読み直すのは `conflict_note` の `unknown` だけ）。"""
            got = first_read()
            if isinstance(got, ValueError):
                raise got
            return got

        def fixer_may_hold() -> bool:
            """修正側が `wait` で `hold` してチェックインを消しうる PR か。読めなければ、起こし損ねない側に倒す。"""
            try:
                return not OWNER_WAIT_LABELS.keys().isdisjoint(read_pull().labels)
            except ValueError as e:
                print(f"PR のラベルを読めないので、ポークする: {e}", file=sys.stderr)
                return True

        if args.action == "close":
            poking = not args.no_poke and (args.role == "fixer" or args.poke or fixer_may_hold())
            o = options("reviewer" if args.role == "fixer" else "fixer") if poking else None
            return results, lambda r: close(r, facts, o, me, now)
        if args.action == "end" and args.merged:
            o = options("fixer")
            return results, lambda r: end_merged(r, facts, o, now)
        if args.action == "end":
            return results, lambda r: end(facts, now)
        if args.owner_merge_pending:
            return results, lambda r: _hold(facts, OWNER_WAIT_LABELS["needs-owner-merge"])

        @functools.cache
        def count_open_threads() -> int:
            if args.role == "reviewer":
                return 0  # レビュー側は数えない（`--open-threads` も付けられない）
            if args.open_threads is not None:
                return args.open_threads
            return count_open(make_github(env.repo).review_threads(args.pr))

        def owner_wait() -> str | None:
            """修正側がオーナー待ちなら出す行。待ちのラベルが無ければスレッドは読まない。"""
            if args.role != "fixer":
                return None
            labels = read_pull().labels
            line = next((line for label, line in OWNER_WAIT_LABELS.items() if label in labels), None)
            return line if line and count_open_threads() == 0 else None

        def find_reviewer(r: TranscriptResults) -> str | None:
            """相手の規則は counterpart.py。`--issue` / `--head` が無ければ（チェックインの文面の呼び方）、PR の head ブランチから対象を決める。"""
            issue, head = args.issue, args.head
            if issue is None and not head:
                head = read_pull().head
                issue = issue_of(head)
            verdict = solve_counterpart(r, options("reviewer", issue, head))
            if verdict.kind == "ambiguous":  # 打ち切りの出力は変えず、引けなかった理由だけを残す
                print(f"相手の候補が複数あるので、状態を見ない: {verdict.line()}", file=sys.stderr)
            return verdict.ids[0] if verdict.kind == "found" else None

        def conflict_note() -> str | None:
            """修正側の PR が main とコンフリクトしていれば出す行。GitHub はコンフリクトでは通知を出さないことがある。"""
            if args.role != "fixer":
                return None
            unchecked = f"unchecked PR #{args.pr} のコンフリクトの有無を確かめられなかった"
            try:
                state = read_pull().mergeable_state
                if state == "unknown":
                    time.sleep(MERGEABLE_RECHECK_SECONDS)
                    state = make_github(env.repo).pull(args.pr).mergeable_state
            except ValueError as e:  # 読めないだけで、相手を待つ判定は止めない
                print(f"mergeable_state を読めない: {e}", file=sys.stderr)
                return f"{unchecked}（読み取りに失敗）"
            if state == "dirty":
                return f"conflict PR #{args.pr} が main とコンフリクトしている（mergeable_state={state}）"
            return f"{unchecked}（mergeable_state={state}）" if state == "unknown" else None

        return results, lambda r: wait(r, facts, me, now, owner_wait, count_open_threads, find_reviewer, conflict_note)

    return launch(args, setup, with_verdict_steps=True)
