#!/usr/bin/env python3
"""runbook に、同じ文言の見出しが 2 つ以上無いかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。テキストを走査すること自体が目的なので、テストではなく CI のステップに置く（判断 0007）。
手順書は `runbook_section.py <runbook> "<見出し>"` で節を引く。`read_section` は最初に一致した見出ししか返さないので、
同名の見出しがあると 2 つ目以降は引けない。階層は問わず、文言が同じなら落とす。

終了コード: 0 = 同名の見出しなし / 1 = あり / 3 = 入力が読めない。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from runbook_section import duplicate_headings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runbook", required=True, type=Path)
    args = parser.parse_args()
    try:
        duplicates = duplicate_headings(args.runbook)
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めない: {e}", file=sys.stderr)
        return 3
    for heading in duplicates:
        print(f"{args.runbook}: 見出し「{heading}」が複数ある。`runbook_section.py` は最初の 1 つしか引けない", file=sys.stderr)
    return 1 if duplicates else 0


if __name__ == "__main__":
    sys.exit(main())
