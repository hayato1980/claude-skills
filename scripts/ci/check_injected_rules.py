#!/usr/bin/env python3
"""hook が差し込む runbook の節（`pr_creation` の `RULES_HEADING`）が、単体で読めるかを確かめる。

このリポ自身の CI 用（利用側リポへは配らない）。テキストを走査すること自体が目的なので、テストではなく CI のステップに置く（判断 0007）。
その節は、runbook を読む前の別セッションへ平文で差し込まれる。受け手にはどの文書か分からないので、
「手順 N」・「→ 参照」（`→` のあとに `[`・`.md`・`#N`・「手順」・数字が続く形）・Markdown リンクがあれば落とす。動作の流れを並べる「A → B → C」は参照ではない。

終了コード: 0 = 相対参照なし / 1 = 相対参照あり / 3 = 入力が読めない（runbook が無い・節が空）。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "plugins" / "dev-workflow" / "scripts"))

from pr_creation.__main__ import RULES_HEADING
from runbook_section import read_section

REFERENCE = re.compile(r"手順\s*\d+|(?:→|->)\s*(?:\[|`?[\w./-]+\.md|#\d|手順|\d)|\]\(")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runbook", required=True, type=Path)
    args = parser.parse_args()
    try:
        section = read_section(args.runbook, RULES_HEADING)
    except (OSError, UnicodeDecodeError) as e:
        print(f"読めない: {e}", file=sys.stderr)
        return 3
    if not section.strip():
        print(f"読めない: {args.runbook} に「{RULES_HEADING}」の節が無い", file=sys.stderr)
        return 3
    found = [m.group(0) for m in REFERENCE.finditer(section)]
    for ref in found:
        print(f"{args.runbook}「{RULES_HEADING}」に、単体で読めない参照「{ref}」がある。差し込み先ではどの文書か分からない", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
