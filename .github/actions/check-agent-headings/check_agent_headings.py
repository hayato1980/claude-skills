#!/usr/bin/env python3
"""利用側リポの docs/agents/*.md に、共有スキルが読む見出しがあるかと、`ccw-dispatch.md` のモデル表・effort 表の行が読めるかを確かめる。

見出しは `plugins/dev-workflow/scripts/agent_doc.py` の `missing`、行は `session_closeout/dispatch_args.py` の
`model_table`・`effort_table`（dispatch のときと同じ判定）を呼ぶだけの adapter（引数は `missing` と同じ）。
行は `--spec` ではなく、常に agent_doc の既定の一覧で読む。

見出しは共有スキルとの契約で、変えるとスキルは何も言わずにその節を読まなくなる。
必須の見出しの一覧は plugins/dev-workflow/agent-headings.json（スキルの近く）の 1 か所だけ。
読み取りの規則（行の完全一致・フェンス・旧い名前・必須と任意）は agent_doc.py が持ち、スキル側の読み手（agent_doc.sh・hook）と同じものを使う。
照合が緩いと、検査は緑なのにスキルは節を読めない、という逆の結果になるため、別実装を持たない。

終了コード: 0 = 不足も書き損じも無い / 1 = 不足か書き損じがある / 3 = 一覧や引数が壊れている（黙って通さない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "plugins" / "dev-workflow" / "scripts"))

from agent_doc import ReadError, add_missing_arguments, ignored
from agent_doc import main as agent_doc_main
from session_closeout.dispatch_args import DISPATCH_DOC, effort_table, model_table


def table_slips(argv: list[str]) -> list[str]:
    """`ccw-dispatch.md` の表のうち、`dispatch-args` が使わない行を、書き損じの 1 行ずつで返す。"""
    parser = argparse.ArgumentParser()
    add_missing_arguments(parser)
    args = parser.parse_args(argv)
    doc = args.root / DISPATCH_DOC
    if DISPATCH_DOC in ignored(args) or not doc.is_file():
        return []
    slips: list[str] = []
    for table in (model_table, effort_table):
        try:
            slips += table(doc)[1]
        except ReadError as e:
            if e.code == 3:  # 一覧が壊れている。1（見出しが無い）は `missing` が知らせる
                raise
    return slips


def main(argv: list[str]) -> int:
    code = agent_doc_main(["missing", *argv])
    if code == 1:
        print(
            "共有スキルはこれらの見出しを名前で探します。見出しを変えると、スキルは何も言わずにその節を読まなくなります。",
            file=sys.stderr,
        )
    if code == 3:
        return code
    try:
        slips = table_slips(argv)
    except ReadError as e:
        print(e, file=sys.stderr)
        return e.code
    if not slips:
        return code
    for slip in slips:
        print(slip, file=sys.stderr)
    print(
        "`session_closeout dispatch-args` はこれらを使わず、既定のモデル・effort で dispatch します。行の書き方: "
        "https://github.com/hayato1980/claude-skills/blob/main/plugins/dev-workflow/skills/create-ccw-session/create-session-args.md#リポ固有の行",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
