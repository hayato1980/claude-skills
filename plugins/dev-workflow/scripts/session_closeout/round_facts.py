"""往復の今ラウンドの事実（今の段・ポーク・未消化のチェックイン・送った確認・消した予約。`end` が警告する規則の外の予約も）を、セッションの記録から 1 度だけ引く。

規則は 1 つ: 失敗した呼び出し（`is_error`）は無かったことにする。`roundtrip` の `close` / `wait` / `end` は、記録の読みをすべてここに任せる（判断 0008）。
"""

from __future__ import annotations

from dataclasses import dataclass

from . import results as results_mod
from . import transcript
from .loop import STEP_PREFIX, Handoff
from .triggers import Name, parse_name


def name_of(call: transcript.Call) -> Name | None:
    return parse_name(str(call.input.get("name", "")))


def trigger_id(call: transcript.Call) -> str | None:
    return results_mod.read_trigger_id(transcript.result_text(call.text))


@dataclass(frozen=True)
class NoCheckin:
    """消す自分のチェックインが無い。`why` は人が手で消すときの手がかり。"""

    why: str


@dataclass(frozen=True)
class RoundFacts:
    pr: int
    checkins: tuple[transcript.Call, ...]  # この PR の成功した `send_later`（チェックイン）。記録の順
    start: int  # 今ラウンドの起点: 最後の段 1 のチェックインの位置（無ければ -1）
    pokes: tuple[transcript.Call, ...]  # 今ラウンドの成功したポーク
    pending_poke: bool  # 最後のチェックインより後に、成功したポークがある（`close` が途中で止まった）
    deleted: frozenset[str]  # 消した（`delete_trigger` が成功した）予約の id
    messages: tuple[transcript.Call, ...]  # 成功した `send_message`
    outside_rule: tuple[transcript.Call, ...]  # 名前が往復の規則の外の、成功した `send_later`（`end` が警告する）

    @classmethod
    def read(cls, record: transcript.Record, pr: int) -> RoundFacts:
        sends = [c for c in record.calls("send_later") if not c.is_error]
        triggers = [c for c in record.calls("create_trigger") if not c.is_error]
        named = [(c, n) for c in sends if (n := name_of(c)) and n.pr == pr and n.kind == "checkin"]
        checkins = tuple(c for c, _ in named)
        firsts = [c.line for c, n in named if n.step == 1]
        last_checkin = checkins[-1].line if checkins else -1
        pending = any(_is_poke(c, pr) and c.line > last_checkin for c in triggers)
        deleted = frozenset(str(c.input.get("trigger_id")) for c in record.calls("delete_trigger") if not c.is_error)
        messages = tuple(c for c in record.calls("send_message") if not c.is_error)
        outside = tuple(c for c in sends if name_of(c) is None)
        return cls(pr, checkins, firsts[-1] if firsts else -1, _round_pokes(sends, triggers, pr), pending, deleted, messages, outside)

    @property
    def first_close(self) -> bool:
        """この PR で最初の `close` か（記録に、この PR の段 1 のチェックインがまだ無い）。"""
        return self.start < 0

    def sent_confirmation(self, partner: str) -> bool:
        """今ラウンドに、相手宛ての `send_message`（段を使い切ったときの「まだ待つべきか」）を送ったか。宛先だけで見る（この往復で修正側が相手へ送る `send_message` はこれだけ）。"""
        return any(c.line > self.start and c.input.get("session_id") == partner for c in self.messages)

    def own_checkin(self) -> str | NoCheckin:
        """消す自分のチェックインの予約 id。この PR の最後のチェックインだけを見る（`list_triggers` は引かない）。
        未起動でありうるのは最後の 1 本だけ: `close` は張り直す前に消し、`wait` は前の段が起動してから次を張る。
        結果から id を読めないときは、消し漏らして後で起動しえるので人へ渡す。"""
        if not self.checkins:
            return NoCheckin(f"記録に PR #{self.pr} のチェックイン（send_later）が無い。名前が往復の規則（`trigger-name checkin` が出す形）の外の予約は拾えない")
        tid = trigger_id(self.checkins[-1])
        if tid is None:
            raise Handoff("最後のチェックイン（send_later）の結果から予約の id を読めない。消し漏らして後で起動しえるので、人へ渡す")
        if tid in self.deleted:
            return NoCheckin(f"記録の最後のチェックイン {tid} は delete_trigger 済み")
        return tid

    def last_step(self) -> int:
        """最後のチェックインの段。段の無い旧形式は飛ばす。無ければ、人へ渡さず `close` から始めるよう言う。"""
        for call in reversed(self.checkins):
            parsed = name_of(call)
            if parsed and parsed.step:
                return parsed.step
        raise Handoff("記録に自分のチェックイン（send_later の名前の段）が無い", step=f"{STEP_PREFIX} `roundtrip close` から始める（人へは渡さない）")


def _round_pokes(sends: list[transcript.Call], triggers: list[transcript.Call], pr: int) -> tuple[transcript.Call, ...]:
    """今ラウンドのポーク。`close` が出すポークは直後の 1/4（段 1）の send_later の直前に並び、撃ち直しは 1/4 より後に並ぶ。
    1/4 の直前が別の呼び出し（前ラウンドの send_later など）なら、`close` はポークしなかった（`none`）。"""
    calls = sorted((*sends, *triggers), key=lambda c: c.line)
    first = [i for i, c in enumerate(calls) if c.tool == "send_later" and (n := name_of(c)) and n.pr == pr and n.step == 1]
    if not first:
        return ()
    start = first[-1]

    before = [calls[start - 1]] if start > 0 and _is_poke(calls[start - 1], pr) else []
    return (*before, *(c for c in calls[start + 1:] if _is_poke(c, pr)))


def _is_poke(call: transcript.Call, pr: int) -> bool:
    n = name_of(call)
    return call.tool == "create_trigger" and bool(n and n.pr == pr and n.kind == "poke")
