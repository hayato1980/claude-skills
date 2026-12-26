#!/usr/bin/env python3
"""利用側リポの docs/agents/*.md に、共有スキルが読む見出しがあるかと、`ccw-dispatch.md` のモデル表・effort 表の行が読めるかを確かめる。

見出しは `plugins/dev-workflow/scripts/agent_doc.py` の `missing_headings`、行は `session_closeout/dispatch_args.py` の
`model_table`・`effort_table`（dispatch のときと同じ判定）を呼ぶ adapter（引数は `agent_doc.py missing` と同じものと `--event`）。
行は `--spec` ではなく、常に agent_doc の既定の一覧で読む。

見出しは共有スキルとの契約で、変えるとスキルは何も言わずにその節を読まなくなる。
必須の見出しの一覧は plugins/dev-workflow/agent-headings.json（スキルの近く）の 1 か所だけ。
読み取りの規則（行の完全一致・フェンス・旧い名前・必須と任意）は agent_doc.py が持ち、スキル側の読み手（agent_doc.sh・hook）と同じものを使う。
照合が緩いと、検査は緑なのにスキルは節を読めない、という逆の結果になるため、別実装を持たない。

`--event`（CI の Actions のイベント）を渡すと、結果を文書ごとの注釈で出し、PR が触った文書の違反だけを `::error` にする。
触っていない文書の違反と、PR でない実行の違反は `::warning`。触ったファイルを読めなければ、全部 `::error`。

終了コード: 0 = 落とす違反が無い / 1 = 落とす違反がある / 3 = 一覧や引数が壊れている（黙って通さない）。
"""

from __future__ import annotations

import argparse
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "plugins" / "dev-workflow" / "scripts"))

from agent_doc import ReadError, SpecError, add_missing_arguments, ignored, missing_headings
from check_relays import escape
from pr_changes import Unreadable, changed_paths
from session_closeout.dispatch_args import DISPATCH_DOC, effort_table, model_table

MISSING_HINT = "共有スキルはこれらの見出しを名前で探します。見出しを変えると、スキルは何も言わずにその節を読まなくなります。"
SLIP_HINT = (
    "`session_closeout dispatch-args` はこれらを使わず、既定のモデル・effort で dispatch します。行の書き方: "
    "https://github.com/hayato1980/claude-skills/blob/main/plugins/dev-workflow/skills/create-ccw-session/create-session-args.md#リポ固有の行"
)


UNREADABLE = (
    "この PR の変更ファイルの一覧を読めなかったので、違反はすべて落とします。"
    "ワークフローの `permissions` に `contents: read` があるか確かめてください。"
)


@dataclass(frozen=True)
class Violation:
    """1 つの文書の違反。`path` は `--root` から。"""

    path: str
    lines: list[str]
    hint: str


def table_slips(args: argparse.Namespace) -> list[str]:
    """`ccw-dispatch.md` の表のうち、`dispatch-args` が使わない行を、書き損じの 1 行ずつで返す。"""
    doc = args.root / DISPATCH_DOC
    if DISPATCH_DOC in ignored(args) or not doc.is_file():
        return []
    slips: list[str] = []
    for table in (model_table, effort_table):
        try:
            slips += table(doc)[1]
        except ReadError as e:
            if e.code == 3:  # 一覧が壊れている。1（見出しが無い）は `missing_headings` が知らせる
                raise
    return slips


def violations(args: argparse.Namespace) -> list[Violation]:
    """違反を文書ごとに返す。直し方が同じものは続けて並ぶ。SpecError・ReadError は呼び手へ。"""
    missing: dict[str, list[str]] = {}
    for path, problem in missing_headings(args.spec, args.root, ignored(args)):
        missing.setdefault(path, []).append(problem)
    found = [Violation(path, problems, MISSING_HINT) for path, problems in missing.items()]
    if slips := table_slips(args):
        found.append(Violation(DISPATCH_DOC, slips, SLIP_HINT))
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_missing_arguments(parser)
    parser.add_argument("--event", default="", help="Actions のイベントの JSON（GITHUB_EVENT_PATH）。渡すと結果を注釈で出す")
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return 3 if e.code else 0
    try:
        found = violations(args)
    except SpecError as e:
        print(e, file=sys.stderr)
        return 3
    except ReadError as e:
        print(e, file=sys.stderr)
        return e.code
    if not args.event:
        for hint, group in itertools.groupby(found, key=lambda violation: violation.hint):
            print("\n".join([*(line for violation in group for line in violation.lines), hint]), file=sys.stderr)
        return 1 if found else 0
    if not found:
        return 0
    # 表の行には文書の不正なバイトがそのまま載る。stderr と違って stdout は、既定のままだと書けずに落ちる。
    sys.stdout.reconfigure(errors="backslashreplace")
    try:
        touched = changed_paths(Path(args.event), args.root)
    except Unreadable as e:
        print(f"::error::{escape(f'{UNREADABLE}（{e}）')}")
        touched = {violation.path for violation in found}  # どれを触ったか分からないので、全部落とす
    for violation in found:
        level = "error" if violation.path in touched else "warning"
        print(f"::{level}::{escape(chr(10).join([*violation.lines, violation.hint]))}")
    return 1 if any(violation.path in touched for violation in found) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
