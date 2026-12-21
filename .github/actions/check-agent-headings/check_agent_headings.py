#!/usr/bin/env python3
"""利用側リポの docs/agents/*.md に、共有スキルが読む見出しがあるかを確かめる。`plugins/dev-workflow/scripts/agent_doc.py` の `missing` を呼ぶだけの adapter。

見出しは共有スキルとの契約で、変えるとスキルは何も言わずにその節を読まなくなる。
必須の見出しの一覧は plugins/dev-workflow/agent-headings.json（スキルの近く）の 1 か所だけ。
読み取りの規則（行の完全一致・フェンス・旧い名前・必須と任意）は agent_doc.py が持ち、スキル側の読み手（agent_doc.sh・hook）と同じものを使う。
照合が緩いと、検査は緑なのにスキルは節を読めない、という逆の結果になるため、別実装を持たない。

終了コード: 0 = 全部ある / 1 = 不足あり / 3 = 一覧や引数が壊れている（黙って通さない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "plugins" / "dev-workflow" / "scripts"))

from agent_doc import SpecError, declared_headings, load_spec, missing_headings  # noqa: F401  (check_heading_references.py が使う)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--ignore", action="append", default=[])
    parser.add_argument(
        "--ignore-list",
        default="",
        help="空白区切りの除外ファイル。glob としては展開しない（そのまま文字列で照合する）",
    )
    args = parser.parse_args(argv)
    try:
        problems = missing_headings(args.spec, args.root, {*args.ignore, *args.ignore_list.split()})
    except SpecError as exc:
        print(exc, file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(
            "共有スキルはこれらの見出しを名前で探します。見出しを変えると、スキルは何も言わずにその節を読まなくなります。",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
