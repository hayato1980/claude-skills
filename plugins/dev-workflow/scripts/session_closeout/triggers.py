"""往復の予約の名前の規則（review-dialogue の runbook が出す名前、`self-archive` が照合する名前の唯一の定義）。

ポーク: `[往復] PR #N → <相手の役割>`。チェックイン: `[往復] PR #N チェックイン <段>/<総数>`（段は待ちのラダーの位置）。
段の無い `[往復] PR #N チェックイン` は旧形式。動いているセッションが張った予約のため、往復として認め続ける。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

LADDER = (5, 10, 20, 40)  # 待ちの間隔（分）。相手が黙っている間だけ進む

_PREFIX = "[往復]"
_POKE = re.compile(r"\[往復\] PR #(\d+) → (.+)")
_CHECKIN = re.compile(r"\[往復\] PR #(\d+) チェックイン(?: (\d+)/(\d+))?")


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


def run(argv: list[str]) -> int:
    """`trigger-name poke --pr N --partner <役割>` / `trigger-name checkin --pr N --step k`: 名前だけを標準出力へ。"""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="session_closeout.sh trigger-name", description=run.__doc__)
    ap.add_argument("kind", choices=["poke", "checkin"])
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--partner", help="poke の相手の役割（例: レビュー側）")
    ap.add_argument("--step", type=int, help=f"checkin の段（1〜{len(LADDER)}）")
    args = ap.parse_args(argv)
    try:
        if args.kind == "poke":
            if not args.partner:
                raise ValueError("poke には --partner が要る")
            name = poke_name(args.pr, args.partner)
        else:
            if args.step is None:
                raise ValueError("checkin には --step が要る")
            name = checkin_name(args.pr, args.step)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(name)
    return 0
