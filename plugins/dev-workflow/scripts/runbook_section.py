#!/usr/bin/env python3
"""markdown の節を読む。見出しから、次の同じ階層以上の見出しまで（フェンス内の行は見出しにしない）。
`agent_doc.sh`（利用側 `docs/agents/*.md` の `##` 節の箇条書き用）とは別の規則で、runbook の任意階層の節を本文ごと返す。
フェンスの開閉は `lines` が持ち、`agent_doc.sh`・`.github/actions/check-agent-headings/check_agent_headings.py` も同じ規則で読む。

使い方: runbook_section.py <markdown> <見出しの文言>   （節の本文を標準出力へ。見つからなければ何も出さず 1 で終わる）
        runbook_section.py --outside-fences <markdown>   （フェンスの外の行だけを、バイトのまま標準出力へ。`agent_doc.sh` が使う）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_LINE = re.compile(r"[^\n]*\n|[^\n]+")


def lines(text: str) -> list[tuple[int, str, bool]]:
    """(行番号, 本文, フェンスの中か)。行番号は 1 始まり。行は `\\n` だけで割り（`\\x0c`・`\\u2028` などでは割らない）、本文は改行を残す。開く行・閉じる行も「中」に数える。閉じ忘れは末尾まで中。
    フェンスは、同じ文字（`` ` `` か `~`）で 3 つ以上、インデント 0〜3 の行で開き、同じ文字で開きと同じかより長い行で閉じる。"""
    out: list[tuple[int, str, bool]] = []
    fence = ""
    for no, line in enumerate(_LINE.findall(text), 1):
        marker = _FENCE.match(line)
        if fence:
            if marker and marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence):
                fence = ""
            out.append((no, line, True))
        elif marker:
            fence = marker.group(1)
            out.append((no, line, True))
        else:
            out.append((no, line, False))
    return out


def sections(path: Path) -> list[tuple[int, str, str, list[str]]]:
    """(階層, 見出しの文言, 見出しの行, 本文の行)。本文は次の見出し（階層を問わない）の手前まで。フェンス内の行は見出しにしない。"""
    out: list[tuple[int, str, str, list[str]]] = []
    for _no, line, fenced in lines(path.read_text(encoding="utf-8")):
        if not fenced and (m := HEADING.match(line)):
            out.append((len(m.group(1)), m.group(2), line, []))
        elif out:
            out[-1][3].append(line)
    return out


def read_section(path: Path, heading: str) -> str:
    """`heading` と文言が一致する最初の見出しの次の行から、同階層以上の次の見出しの手前までを返す。無ければ空文字。"""
    found = sections(path)
    for i, (level, title, _line, body) in enumerate(found):
        if title != heading:
            continue
        text = list(body)
        for sub_level, _sub_title, sub_line, sub_body in found[i + 1 :]:
            if sub_level <= level:
                break
            text += [sub_line, *sub_body]
        return "".join(text)
    return ""


def outside_fences(raw: bytes) -> bytes:
    """フェンスの外の行だけを、バイトのまま返す（CR も不正な UTF-8 も変えない。行は `lines` の割り方と同じ）。"""
    text = raw.decode("utf-8", errors="surrogateescape")
    return "".join(line for _no, line, fenced in lines(text) if not fenced).encode("utf-8", errors="surrogateescape")


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--outside-fences":
        sys.stdout.buffer.write(outside_fences(Path(argv[2]).read_bytes()))
        return 0
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    text = read_section(Path(argv[1]), argv[2])
    sys.stdout.write(text)
    return 0 if text.strip() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
