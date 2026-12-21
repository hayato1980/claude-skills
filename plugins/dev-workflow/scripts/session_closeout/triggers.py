"""往復の予約の名前と段の規則（`roundtrip` が出す名前と段の前進、`self-archive` が照合する名前の唯一の定義）。

ポーク: `[往復] PR #N → <相手の役割>`。チェックイン: `[往復] PR #N チェックイン <段>/<総数>`（段は待ちのラダーの位置）。
段の無い `[往復] PR #N チェックイン` は旧形式。動いているセッションが張った予約のため、往復として認め続ける。
"""

from __future__ import annotations

import re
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


def advance(step: int) -> int | None:
    """次の段。ラダーを使い切っていれば None。ラウンドを閉じたら段 1 に戻るので、前進は `wait` だけが使う。"""
    return step + 1 if step < len(LADDER) else None
