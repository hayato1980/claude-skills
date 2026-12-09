"""runbook_section.read_section: 見出しから、次の同じ階層以上の見出しまでを読む。"""

from __future__ import annotations

import sys
from pathlib import Path

from conftest import PLUGIN, SCRIPTS

sys.path.insert(0, str(SCRIPTS))

from runbook_section import read_section

RUNBOOK = PLUGIN / "skills" / "review-dialogue" / "runbook.md"


def doc(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "doc.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_節は次の同じ階層の見出しの手前で終わる(tmp_path: Path) -> None:
    path = doc(tmp_path, "## A\nA の本文\n## B\nB の本文\n")
    assert read_section(path, "A") == "A の本文\n"


def test_下位の見出しは節に含まれる(tmp_path: Path) -> None:
    path = doc(tmp_path, "## A\n本文\n### A-1\n下位\n## B\n別\n")
    assert read_section(path, "A") == "本文\n### A-1\n下位\n"


def test_上位の見出しでも終わる(tmp_path: Path) -> None:
    path = doc(tmp_path, "# T\n## A\n### A-1\n下位\n# U\n別\n")
    assert read_section(path, "A-1") == "下位\n"


def test_最後の節は末尾まで(tmp_path: Path) -> None:
    path = doc(tmp_path, "## A\n本文\n")
    assert read_section(path, "A") == "本文\n"


def test_フェンス内の見出し風の行では終わらない(tmp_path: Path) -> None:
    path = doc(tmp_path, "## A\n```\n## 偽\n```\n続き\n## B\n")
    assert read_section(path, "A") == "```\n## 偽\n```\n続き\n"


def test_見出しが無ければ空(tmp_path: Path) -> None:
    assert read_section(doc(tmp_path, "## A\n本文\n"), "無い") == ""


def test_実物のrunbookに最低限の節があり空でない() -> None:
    assert read_section(RUNBOOK, "hook が差し込む最低限").strip() != ""
