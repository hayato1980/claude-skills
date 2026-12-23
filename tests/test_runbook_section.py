"""runbook_section.read_section: 見出しから、次の同じ階層以上の見出しまでを読む。"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import PLUGIN

from runbook_section import calls, duplicate_headings, lines, main, read_section, sections, span

RUNBOOK = PLUGIN / "skills" / "review-dialogue" / "runbook.md"


def fenced_flags(text: str) -> list[bool]:
    return [fenced for _no, _body, fenced in lines(text)]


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


def test_見出しが見つからないときは標準エラーにその旨と文書の見出しの一覧を出して_1_で終わる(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = doc(tmp_path, "# T\n## A —— 甲\n```\n## 偽\n```\n### A-1\n下位\n## B\n別\n")
    assert main(["runbook_section.py", str(path), "A — 甲"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    first, *headings = err.splitlines()
    assert "見つからない" in first and "A — 甲" in first and str(path) in first
    assert headings == ["T", "A —— 甲", "A-1", "B"]


def test_見出しはあるが本文が空の節は_見つからないとは言わず_1_で終わる(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = doc(tmp_path, "## A\n## B\n別\n")
    assert main(["runbook_section.py", str(path), "A"]) == 1
    assert capsys.readouterr() == ("", "")


def test_実物のrunbookに最低限の節があり空でない() -> None:
    assert read_section(RUNBOOK, "hook が差し込む最低限").strip() != ""


def test_lines_は行番号と本文と_fenced_を行ごとに返す() -> None:
    assert lines("前\n```\n中\n```\n後\n") == [
        (1, "前\n", False),
        (2, "```\n", True),
        (3, "中\n", True),
        (4, "```\n", True),
        (5, "後\n", False),
    ]


def test_lines_は末尾の改行が無い最後の行もそのまま返す() -> None:
    assert lines("a\nb") == [(1, "a\n", False), (2, "b", False)]


def test_lines_は空の文書に行を返さない() -> None:
    assert lines("") == []


def test_lines_はチルダのフェンスも開閉する() -> None:
    assert fenced_flags("~~~\n中\n~~~\n外\n") == [True, True, True, False]


def test_lines_は違う文字のフェンスでは閉じない() -> None:
    assert fenced_flags("```\n~~~\n中\n```\n外\n") == [True, True, True, True, False]
    assert fenced_flags("~~~\n```\n中\n~~~\n外\n") == [True, True, True, True, False]


def test_lines_は開きより短いフェンスでは閉じず同じ長さか長いフェンスで閉じる() -> None:
    assert fenced_flags("````\n```\n中\n````\n外\n") == [True, True, True, True, False]
    assert fenced_flags("```\n中\n`````\n外\n") == [True, True, True, False]


def test_lines_はインデント_0_から_3_のフェンスを認め_4_以上は認めない() -> None:
    for indent in ("", " ", "  ", "   "):
        assert fenced_flags(f"{indent}```\n中\n{indent}```\n外\n") == [True, True, True, False]
    assert fenced_flags("    ```\n外\n") == [False, False]


def test_lines_は閉じ忘れたフェンスを末尾まで囲みの中として扱う() -> None:
    assert fenced_flags("外\n```\n中\nまだ中\n") == [False, True, True, True]


def test_lines_は開きの行に付いた言語名を許す() -> None:
    assert fenced_flags("```python\n中\n```\n外\n") == [True, True, True, False]


def test_lines_は改行の_n_だけで行を割り_form_feed_や_u2028_では割らない() -> None:
    assert lines("a\x0cb\u2028c\x85d\n```\ne\n") == [
        (1, "a\x0cb\u2028c\x85d\n", False),
        (2, "```\n", True),
        (3, "e\n", True),
    ]


def test_lines_は_crlf_の改行を行末に残す() -> None:
    assert lines("a\r\nb\r\n") == [(1, "a\r\n", False), (2, "b\r\n", False)]


def test_calls_は_runbook_を引く呼び出しのパスと見出しを出現順に返す() -> None:
    text = (
        '`<根>/scripts/runbook_section.py <base>/runbook.md "1. 一つ目"` を引く。\n'
        '```bash\n<根>/scripts/runbook_section.py ./runbook.md "親"\n```\n'
    )
    assert calls(text) == [("<base>/runbook.md", "1. 一つ目"), ("./runbook.md", "親")]


def test_calls_は_runbook_以外の文書への呼び出しと呼び出しの無い文書に何も返さない() -> None:
    assert calls('runbook_section.py <base>/other.md "A"\n') == []
    assert calls("runbook_section.py には触れない\n") == []


def test_span_は見出しと下位の見出しの添字を返し_同じ階層以上で終わる(tmp_path: Path) -> None:
    found = sections(doc(tmp_path, "# T\n## A\n### A-1\n#### A-1-1\n### A-2\n## B\n"))
    titles = [title for _level, title, _line, _body in found]
    assert titles == ["T", "A", "A-1", "A-1-1", "A-2", "B"]
    assert span(found, titles.index("A")) == range(1, 5)
    assert span(found, titles.index("A-1")) == range(2, 4)
    assert span(found, titles.index("B")) == range(5, 6)
    assert span(found, titles.index("T")) == range(0, 6)


def test_duplicate_headings_は階層を問わず同名の見出しを一度ずつ返す(tmp_path: Path) -> None:
    path = doc(tmp_path, "## A\n本文\n### B\n## C\n### B\n## A\n### B\n")
    assert duplicate_headings(path) == ["A", "B"]


def test_duplicate_headings_は同名が無ければ空でフェンス内の見出し風の行は数えない(tmp_path: Path) -> None:
    assert duplicate_headings(doc(tmp_path, "## A\n```\n## A\n```\n## B\n")) == []
