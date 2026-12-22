#!/usr/bin/env python3
"""手順書が runbook を `runbook_section.py` の節引きで指している、という約束を確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。テキストを走査すること自体が目的なので、テストではなく CI のステップに置く（判断 0007）。

呼び手は、`runbook_section.py … runbook.md "…"` を 1 回以上書いている、`<根>/skills/` の下の .md。一覧は持たない。

終了コード: 0 = すべて満たす / 1 = 違反あり / 3 = 入力が読めない。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from doc_links import LINK, link_path
from pr_creation.__main__ import RULES_HEADING, RULES_RUNBOOK
from runbook_section import calls, duplicate_headings, lines, read_section, sections, span

STEP_NUMBER = re.compile(r"^\d+(?:-\d+[a-z]?)?\.\s")
WHOLE_READ = re.compile(r"通して読む|\d+\s*[〜~-]\s*\d+\s*行を読む")
REFERENCE = re.compile(r"手順\s*\d+|(?:→|->)\s*(?:\[|`?[\w./-]+\.md|#\d|手順|\d)|\]\(")


def paragraphs(text: str) -> list[tuple[int, str]]:
    """(開始行, 本文)。空行で区切る。フェンスの中の空行では切らず、空行の直後に始まるフェンスは直前の段落に含める。"""
    out: list[tuple[int, list[str]]] = []
    for no, raw, fenced in lines(text):
        line = raw.rstrip("\r\n")
        if fenced:
            if not out:
                out.append((no, []))
            out[-1][1].append(line)
        elif line.strip():
            if not out or out[-1][1] == [] or out[-1][1][-1] == "":
                out.append((no, []))
            out[-1][1].append(line)
        elif out and out[-1][1] and out[-1][1][-1] != "":
            out[-1][1].append("")
    return [(no, "\n".join(body)) for no, body in out]


def target(root: Path, caller: Path, written: str) -> Path:
    """呼び出しに書かれた runbook のパスを解く。`<base>` は呼び手のスキルの base directory、`<根>` はプラグインの根。"""
    base = root / "skills" / caller.relative_to(root / "skills").parts[0]
    return Path(os.path.normpath(base / written.replace("<base>", str(base)).replace("<根>", str(root))))


def points_at_runbook(root: Path, document: Path, text: str) -> bool:
    """`text` に、`runbook.md` という文書へのリンクがあるか。ファイル内のアンカーだけのリンクは数えない。"""
    targets = (m.group(1) for m in LINK.finditer(text) if m.group(1))
    return any((path := link_path(root, document, t)) is not None and path.name == "runbook.md" for t in targets)


def uncalled(runbook: Path, called: set[str]) -> list[str]:
    """手順番号つきの節のうち、どの呼び出しからも引かれないもの。親の節を引けば子の節も引かれたことになる。本文が「→ …」の 1 行だけの節は見ない。"""
    found = sections(runbook)
    reached: set[int] = set()
    for i, (_level, title, _line, _body) in enumerate(found):
        if title in called:
            reached.update(span(found, i))
    problems = []
    for i, (_level, title, _line, body) in enumerate(found):
        text = [x.strip() for x in body if x.strip()]
        pointer_only = len(text) == 1 and text[0].startswith("→")
        if STEP_NUMBER.match(title) and i not in reached and not pointer_only:
            problems.append(f"{runbook}: 節「{title}」が、どの呼び出しからも引かれていない")
    return problems


def check_section_calls(root: Path) -> list[str]:
    """節引きの約束: 呼び出しの見出しの実在、runbook を指す段落の呼び出し、通し読みの指示、引かれない節、同名の見出し。

    引かれない節と同名の見出しは、呼び出しのある runbook と、hook が節を引く runbook（`RULES_RUNBOOK`。呼び出しが全部消えても見る）で確かめる。
    """
    problems = []
    skills = root / "skills"
    called: dict[Path, set[str]] = {}
    if (root / RULES_RUNBOOK).is_file():
        called[root / RULES_RUNBOOK] = set()
    for document in sorted(skills.rglob("*.md")):
        text = document.read_text(encoding="utf-8")
        if not calls(text):
            continue
        for no, para in paragraphs(text):
            if not calls(para) and points_at_runbook(root, document, para):
                problems.append(f"{document}:{no}: runbook を指す段落に runbook_section.py の呼び出しが無い")
            for written, heading in calls(para):
                runbook = target(root, document, written)
                if not runbook.is_file():
                    problems.append(f"{document}:{no}: 呼び出しの指す runbook が無い（{written} → {runbook}）")
                    continue
                called.setdefault(runbook, set()).add(heading)
                if not read_section(runbook, heading).strip():
                    problems.append(f"{document}:{no}: runbook に見出し「{heading}」が無い")
        for m in WHOLE_READ.finditer(text):
            problems.append(f"{document}: 通し読み・行範囲読みの指示が残っている:「{m.group(0)}」")
    for runbook, headings in sorted(called.items()):
        problems += uncalled(runbook, headings)
        problems += [f"{runbook}: 見出し「{h}」が複数ある。`runbook_section.py` は最初の 1 つしか引けない" for h in duplicate_headings(runbook)]
    return problems


def check_injected_rules(root: Path) -> list[str]:
    """節引きの約束とは別の約束: hook が差し込む節が、単体で読めるか（#250）。

    その節は、runbook を読む前の別セッションへ平文で差し込まれる。受け手にはどの文書か分からないので、
    「手順 N」・「→ 参照」（`→` のあとに `[`・`.md`・`#N`・「手順」・数字が続く形）・Markdown リンクがあれば落とす。動作の流れを並べる「A → B → C」は参照ではない。
    """
    runbook = root / RULES_RUNBOOK
    section = read_section(runbook, RULES_HEADING)
    if not section.strip():
        raise OSError(f"{runbook} に「{RULES_HEADING}」の節が無い")
    return [f"{runbook}「{RULES_HEADING}」に、単体で読めない参照「{m.group(0)}」がある。差し込み先ではどの文書か分からない" for m in REFERENCE.finditer(section)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin-root", required=True, type=Path)
    args = parser.parse_args()
    root = args.plugin_root.resolve()
    problems, unreadable = [], []
    for check in (check_section_calls, check_injected_rules):  # 片方が読めなくても、もう片方の違反は出す
        try:
            problems += check(root)
        except (OSError, UnicodeDecodeError) as e:
            unreadable.append(f"読めない: {e}")
    for p in problems + unreadable:
        print(p, file=sys.stderr)
    if unreadable:
        return 3
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
