#!/usr/bin/env python3
"""利用側リポの docs/agents/*.md に、共有スキルが読む見出しがあるかを確かめる。`plugins/dev-workflow/scripts/agent_doc.py` の `missing` を呼び、不足があれば利用側向けの 1 文を足すだけの adapter（引数・終了コードは `missing` と同じ）。

見出しは共有スキルとの契約で、変えるとスキルは何も言わずにその節を読まなくなる。
必須の見出しの一覧は plugins/dev-workflow/agent-headings.json（スキルの近く）の 1 か所だけ。
読み取りの規則（行の完全一致・フェンス・旧い名前・必須と任意）は agent_doc.py が持ち、スキル側の読み手（agent_doc.sh・hook）と同じものを使う。
照合が緩いと、検査は緑なのにスキルは節を読めない、という逆の結果になるため、別実装を持たない。

終了コード: 0 = 全部ある / 1 = 不足あり / 3 = 一覧や引数が壊れている（黙って通さない）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "plugins" / "dev-workflow" / "scripts"))

from agent_doc import main as agent_doc_main


def main(argv: list[str]) -> int:
    code = agent_doc_main(["missing", *argv])
    if code == 1:
        print(
            "共有スキルはこれらの見出しを名前で探します。見出しを変えると、スキルは何も言わずにその節を読まなくなります。",
            file=sys.stderr,
        )
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
