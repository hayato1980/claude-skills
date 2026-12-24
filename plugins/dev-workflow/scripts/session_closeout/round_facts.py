"""往復の自分の側のラウンドの事実（今の段・ポーク・未消化のチェックイン・送った確認。`end` が拾えない予約も）を、セッションの記録から 1 度だけ引く。

規則は 1 つ: 失敗した呼び出し（`is_error`）は無かったことにする。`roundtrip` の `close` / `wait` / `end` は、記録の読みをすべてここに任せる（判断 0008）。
呼び出し（`transcript.Call`）は外へ出さず、予約の id・削除済み・起動済みもここで判定する。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from . import results as results_mod
from . import transcript
from .bundles import parse_timestamp
from .loop import STEP_PREFIX, Handoff
from .triggers import Name, parse_name


def _name_of(call: transcript.Call) -> Name | None:
    return parse_name(str(call.input.get("name", "")))


def _trigger_id(call: transcript.Call) -> str | None:
    return results_mod.read_trigger_id(transcript.result_text(call.text))


@dataclass(frozen=True)
class NoCheckin:
    """消す自分のチェックインが無い。`why` は人が手で消すときの手がかり。"""

    why: str


@dataclass(frozen=True)
class Poke:
    """成功したポーク 1 本。予約 id は保存された結果を読むので、要るときだけ読む。"""

    _call: transcript.Call

    def trigger_id(self) -> str:
        tid = _trigger_id(self._call)
        if not tid:
            raise Handoff("ポークの結果から予約の id を読めない")
        return tid

    @property
    def partner(self) -> str | None:
        return str(self._call.input.get("persistent_session_id", "")) or None

    @property
    def prompt(self) -> str:
        return str(self._call.input.get("prompt", ""))

    @property
    def run_at(self) -> datetime:
        """起動時刻。呼び出しの `run_once_at`。"""
        return parse_timestamp(str(self._call.input["run_once_at"]))

    def retry_args(self, run_once_at: str) -> dict[str, Any]:
        """撃ち直す `create_trigger` の引数。起動時刻だけ差し替える。"""
        return {**self._call.input, "run_once_at": run_once_at}


@dataclass(frozen=True)
class Reminder:
    """`end` が名前で拾えない予約。`trigger_id` は結果から読めなければ None。"""

    trigger_id: str | None
    name: str


@dataclass(frozen=True)
class RoundFacts:
    pr: int
    last_poke: Poke | None  # 最後の `close` 以後の成功したポークの最後
    poke_count: int  # 最後の `close` 以後の成功したポークの数
    _checkins: tuple[transcript.Call, ...]  # この PR の成功した `send_later`（チェックイン）。記録の順
    _start: int  # 最後の段 1 のチェックインの位置（無ければ -1）
    _prompts_since_checkin: tuple[str, ...]  # 最後のチェックインより後の、成功したポークの本文
    _deleted: frozenset[str]  # 消した（`delete_trigger` が成功した）予約の id
    _messages: tuple[transcript.Call, ...]  # 成功した `send_message`
    _outside_rule: tuple[transcript.Call, ...]  # 名前が往復の規則の外の、成功した `send_later`
    _pokes: tuple[transcript.Call, ...]  # この PR の成功したポーク（全ラウンド分）。記録の順

    @classmethod
    def read(cls, record: transcript.Record, pr: int) -> RoundFacts:
        sends = [c for c in record.calls("send_later") if not c.is_error]
        triggers = [c for c in record.calls("create_trigger") if not c.is_error]
        named = [(c, n) for c in sends if (n := _name_of(c)) and n.pr == pr and n.kind == "checkin"]
        checkins = tuple(c for c, _ in named)
        firsts = [c.line for c, n in named if n.step == 1]
        last_checkin = checkins[-1].line if checkins else -1
        every_poke = tuple(c for c in triggers if _is_poke(c, pr))
        since = tuple(Poke(c).prompt for c in every_poke if c.line > last_checkin)
        deleted = frozenset(str(c.input.get("trigger_id")) for c in record.calls("delete_trigger") if not c.is_error)
        messages = tuple(c for c in record.calls("send_message") if not c.is_error)
        outside = tuple(c for c in sends if _name_of(c) is None)
        pokes = _round_pokes(sends, triggers, pr)
        return cls(pr, Poke(pokes[-1]) if pokes else None, len(pokes), checkins, firsts[-1] if firsts else -1, since, deleted, messages,
                   outside, every_poke)

    def poke_pending(self, prompt: str | None = None) -> bool:
        """最後のチェックインより後に、成功したポークがある（ポークまで張って止まった）。`prompt` を渡せば、本文が同じポークだけを数える。"""
        return any(prompt is None or p == prompt for p in self._prompts_since_checkin)

    def unfired_poke_ids(self, prompt: str, now: datetime) -> tuple[str, ...]:
        """本文が `prompt` で、記録の中で消されていない、まだ起動していないポークの予約 id。"""
        ids = (p.trigger_id() for p in map(Poke, self._pokes) if p.prompt == prompt and p.run_at > now)
        return tuple(tid for tid in ids if tid not in self._deleted)

    def pending_outside_rule(self, now: datetime) -> tuple[Reminder, ...]:
        """名前が往復の規則の外で、記録の中で消されていない、まだ起動していない `send_later`。`end` は名前の規則でしか自分の予約を探さないので拾えず、アーカイブ後に届く。
        起動時刻（結果の `fire_at`）が今より前なら起動済みで届かないので除く。読めないときは残す。"""
        out: list[Reminder] = []
        for c in self._outside_rule:
            try:
                text = transcript.result_text(c.text)
            except (ValueError, OSError):  # 往復と無関係かもしれない予約の結果が読めなくても、`end` 全体は止めない
                text = ""
            tid = results_mod.read_trigger_id(text)
            fire_at = results_mod.read_fire_at(text)
            if tid in self._deleted or (fire_at is not None and fire_at <= now):
                continue
            out.append(Reminder(tid, str(c.input.get("name", ""))))
        return tuple(out)

    @property
    def first_close(self) -> bool:
        """この PR で最初の `close` か（記録に、この PR の段 1 のチェックインがまだ無い）。"""
        return self._start < 0

    def sent_confirmation(self, partner: str, start_request: str) -> bool:
        """最後の `close` 以後に、相手宛ての `send_message`（段を使い切ったときの「まだ待つべきか」）を送ったか。
        この往復で修正側が相手へ送る `send_message` は、これと起動の依頼（本文が `start_request`）だけなので、宛先で見て依頼を除く。"""
        return any(c.line > self._start and c.input.get("session_id") == partner and c.input.get("message") != start_request
                   for c in self._messages)

    def sent_message(self, message: str) -> bool:
        """本文が `message` の `send_message` を、記録の中で送ったことがある（往復を通して見る。ラウンドや宛先では区切らない）。"""
        return any(c.input.get("message") == message for c in self._messages)

    def message_pending(self, message: str) -> bool:
        """最後のチェックインより後に、本文が `message` の `send_message` がある（送ったあと、チェックインを張れずに止まった）。"""
        last = self._checkins[-1].line if self._checkins else -1
        return any(c.line > last and c.input.get("message") == message for c in self._messages)

    def checkins_since_close(self, message: str) -> int:
        """最後の `close`（段 1 のチェックイン）以後の、本文が `message` のチェックインの数。"""
        return sum(1 for c in self._checkins if c.line >= self._start and c.input.get("message") == message)

    def own_checkin(self) -> str | NoCheckin:
        """消す自分のチェックインの予約 id。この PR の最後のチェックインだけを見る（`list_triggers` は引かない）。
        未起動でありうるのは最後の 1 本だけ: `close` は張り直す前に消し、`wait` は前の段が起動してから次を張る。
        結果から id を読めないときは、消し漏らして後で起動しえるので人へ渡す。"""
        if not self._checkins:
            return NoCheckin(f"記録に PR #{self.pr} のチェックイン（send_later）が無い。名前が往復の規則（`triggers.checkin_name` の形）の外の予約は拾えない")
        tid = _trigger_id(self._checkins[-1])
        if tid is None:
            raise Handoff("最後のチェックイン（send_later）の結果から予約の id を読めない。消し漏らして後で起動しえるので、人へ渡す")
        if tid in self._deleted:
            return NoCheckin(f"記録の最後のチェックイン {tid} は delete_trigger 済み")
        return tid

    def last_step(self) -> int:
        """最後のチェックインの段。段の無い旧形式は飛ばす。無ければ、人へ渡さず `close` から始めるよう言う。"""
        for call in reversed(self._checkins):
            parsed = _name_of(call)
            if parsed and parsed.step:
                return parsed.step
        raise Handoff("記録に自分のチェックイン（send_later の名前の段）が無い", step=f"{STEP_PREFIX} `roundtrip close` から始める（人へは渡さない）")


def _round_pokes(sends: list[transcript.Call], triggers: list[transcript.Call], pr: int) -> tuple[transcript.Call, ...]:
    """最後の `close` 以後のポーク。`close` が出すポークは直後の 1/4（段 1）の send_later の直前に並び、撃ち直しは 1/4 より後に並ぶ。
    1/4 の直前が別の呼び出し（前ラウンドの send_later など）なら、`close` はポークしなかった（`none`）。"""
    calls = sorted((*sends, *triggers), key=lambda c: c.line)
    first = [i for i, c in enumerate(calls) if c.tool == "send_later" and (n := _name_of(c)) and n.pr == pr and n.step == 1]
    if not first:
        return ()
    start = first[-1]

    before = [calls[start - 1]] if start > 0 and _is_poke(calls[start - 1], pr) else []
    return (*before, *(c for c in calls[start + 1:] if _is_poke(c, pr)))


def _is_poke(call: transcript.Call, pr: int) -> bool:
    n = _name_of(call)
    return call.tool == "create_trigger" and bool(n and n.pr == pr and n.kind == "poke")
