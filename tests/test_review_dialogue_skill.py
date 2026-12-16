"""review-dialogue/SKILL.md は runbook を、通し読みではなく runbook_section.py で節ごとに引く形で指す。"""

from __future__ import annotations

import re
import sys

from conftest import PLUGIN, SCRIPTS

sys.path.insert(0, str(SCRIPTS))

from runbook_section import read_section

SKILL_DIR = PLUGIN / "skills" / "review-dialogue"
SKILL = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
RUNBOOK = SKILL_DIR / "runbook.md"

CALL = re.compile(r'runbook_section\.py\s+\S*runbook\.md\s+"([^"]+)"')


def steps() -> dict[str, str]:
    """`### N. 題` ごとの本文。"""
    parts = re.split(r"^### (\d+\. .*)$", SKILL, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def test_runbook_を参照する手順は_runbook_section_で節を引く() -> None:
    bare = [title for title, body in steps().items() if "runbook" in body and not CALL.search(body)]
    assert bare == []


def test_引く見出しは_runbook_に実在する() -> None:
    headings = [h for body in steps().values() for h in CALL.findall(body)]
    assert headings
    assert [h for h in headings if not read_section(RUNBOOK, h).strip()] == []


def test_通し読みや行範囲の指示が残っていない() -> None:
    assert not re.search(r"通して読む|\d+\s*[〜~-]\s*\d+\s*行を読む", SKILL)
