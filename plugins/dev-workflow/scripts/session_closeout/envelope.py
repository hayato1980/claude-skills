"""MCP の結果の封筒（`<other-session …>`）から、本体の `{"ccr":…}` の 1 行を取り出す規則（events と pull が共有する）。"""

from __future__ import annotations

import json


def ccr_line(text: str) -> str | None:
    """`{"ccr"` で始まる最初の行（字下げは外す）。JSON として読めなければ ValueError。無ければ None。"""
    for line in text.splitlines():
        if line.lstrip().startswith('{"ccr"'):
            json.loads(line)
            return line.strip()
    return None
