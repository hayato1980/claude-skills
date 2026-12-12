"""往復の予約の名前の規則（review-dialogue の runbook が出す名前、`self-archive` が照合する名前の唯一の定義）。

ポーク: `[往復] PR #N → <相手の役割>`。チェックイン: `[往復] PR #N チェックイン <段>/<総数>`（段は待ちのラダーの位置）。
段の無い `[往復] PR #N チェックイン` は旧形式。動いているセッションが張った予約のため、往復として認め続ける。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from typing import Literal

LADDER = (5, 10, 20, 40)  # 待ちの間隔（分）。相手が黙っている間だけ進む

_PREFIX = "[往復]"
_HEAD = re.escape(_PREFIX) + r" PR #(\d+)"
_POKE = re.compile(_HEAD + r" → (.+)")
_CHECKIN = re.compile(_HEAD + r" チェックイン(?: (\d+)/(\d+))?")


@dataclass(frozen=True)
class Name:
    pr: int
    kind: Literal["poke", "checkin"]
    partner_role: str | None = None
    step: int | None = None  # 旧形式のチェックインは None


def poke_name(pr: int, partner_role: str) -> str:
    return f"{_PREFIX} PR #{pr} → {partner_role}"


def checkin_name(pr: int, step: int) -> str:
    if not 1 <= step <= len(LADDER):
        raise ValueError(f"段は 1〜{len(LADDER)}: {step}")
    return f"{_PREFIX} PR #{pr} チェックイン {step}/{len(LADDER)}"


def parse_name(name: str) -> Name | None:
    if m := _POKE.fullmatch(name):
        return Name(int(m[1]), "poke", partner_role=m[2])
    if m := _CHECKIN.fullmatch(name):
        return Name(int(m[1]), "checkin", step=int(m[2]) if m[2] else None)
    return None


def is_roundtrip(name: str, pr: int) -> bool:
    parsed = parse_name(name)
    return parsed is not None and parsed.pr == pr


def is_own_checkin(trigger: dict, pr: int, self_id: str) -> bool:
    """自分宛て・有効・この PR の往復のチェックイン（`roundtrip` が張り直す・消す対象。ポークは自分宛てではない）。"""
    parsed = parse_name(trigger.get("name", ""))
    return bool(trigger.get("enabled") and trigger.get("persistent_session_id") == self_id and parsed and parsed.pr == pr and parsed.kind == "checkin")


def next_step(prev: str | None, *, replied: bool) -> int:
    """次のチェックインの段。前回の名前（無ければ初回）と、相手が返したかから決める。ラダーを使い切ったら ValueError。"""
    if prev is None or replied:
        return 1
    parsed = parse_name(prev)
    if parsed is None or parsed.kind != "checkin":
        raise ValueError(f"前回のチェックインの名前ではない: {prev}")
    if parsed.step is None:
        return 1  # 旧形式は位置が分からない
    if parsed.step >= len(LADDER):
        raise ValueError(f"ラダーを使い切った（{parsed.step}/{len(LADDER)}）。相手が来ないときの手順へ")
    return parsed.step + 1


def run(argv: list[str]) -> int:
    """名前の規則を出す。`poke --pr N --partner <役割>` / `checkin --pr N (--step k | --first | --prev <前回の名前> [--replied])` / `delay --step k`（待つ分）/ `match --pr N <名前>`（`roundtrip` か `other`）。"""
    ap = argparse.ArgumentParser(prog="session_closeout.sh trigger-name", description=run.__doc__)
    ap.add_argument("kind", choices=["poke", "checkin", "delay", "match"])
    ap.add_argument("name", nargs="?", help="match: 調べる予約の名前")
    ap.add_argument("--pr", type=int)
    ap.add_argument("--partner", help="poke の相手の役割（例: レビュー側）")
    ap.add_argument("--step", type=int, help=f"段（1〜{len(LADDER)}）")
    ap.add_argument("--first", action="store_true", help="checkin: 初回（段 1）")
    ap.add_argument("--prev", help="checkin: 前回のチェックインの名前。次の段を決める")
    ap.add_argument("--replied", action="store_true", help="checkin: 相手が返した（段 1 に戻す）")
    args = ap.parse_args(argv)
    try:
        if args.kind == "delay":
            if args.step is None or not 1 <= args.step <= len(LADDER):
                raise ValueError(f"delay には --step（1〜{len(LADDER)}）が要る")
            print(LADDER[args.step - 1])
            return 0
        if args.pr is None:
            raise ValueError(f"{args.kind} には --pr が要る")
        if args.kind == "match":
            if args.name is None:
                raise ValueError("match には名前が要る")
            print("roundtrip" if is_roundtrip(args.name, args.pr) else "other")
            return 0
        if args.kind == "poke":
            if not args.partner:
                raise ValueError("poke には --partner が要る")
            name = poke_name(args.pr, args.partner)
        else:
            if args.step is not None:
                step = args.step
            elif args.first or args.prev:
                step = next_step(args.prev, replied=args.replied)
            else:
                raise ValueError("checkin には --step・--first・--prev のどれかが要る")
            name = checkin_name(args.pr, step)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(name)
    return 0
