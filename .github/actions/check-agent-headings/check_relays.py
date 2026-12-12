#!/usr/bin/env python3
"""利用側リポの `scripts/ci/<名前>.sh`（中継の写し）が、プラグインの `templates/<名前>.sh` と一致しているかを確かめる。

写しは README の手順で手で `cp` したもので、テンプレートが変わっても気づけない。バイト比較する（ネットワーク不要）。
写しが**ある**ときだけ、一致と実行権限を求める。無いことでは落とさない。

古い・実行権限無しの写しは `::error` を出して終了コード 1 で落とす（判断 0011）。
意図して古い版を置くリポは入力 `relay-ignore` で外す。
"""

from __future__ import annotations

import argparse
import difflib
import os
import sys
from pathlib import Path


def templates(plugin_root: Path) -> list[Path]:
    return sorted((plugin_root / "templates").glob("*.sh"))


def check(plugin_root: Path, root: Path, ignore: set[str]) -> list[str]:
    problems: list[str] = []
    for template in templates(plugin_root):
        rel = f"scripts/ci/{template.name}"
        if rel in ignore:
            continue
        copy = root / rel
        if not copy.is_file():
            continue
        want, have = template.read_bytes(), copy.read_bytes()
        if have != want:
            diff = "\n".join(
                difflib.unified_diff(
                    have.decode(errors="replace").splitlines(),
                    want.decode(errors="replace").splitlines(),
                    fromfile=rel,
                    tofile=f"templates/{template.name}",
                    lineterm="",
                )
            )
            problems.append(
                f"{rel} がテンプレートと違います（古い写し）。取り込み直してください:\n{diff}\n"
                f'cp "<プラグインの根>/templates/{template.name}" {rel} && chmod +x {rel}'
            )
        elif not os.access(copy, os.X_OK):
            problems.append(f"{rel} に実行権限がありません。chmod +x {rel}")
    return problems


def escape(message: str) -> str:
    """GitHub のワークフローコマンドは 1 行。改行などをエスケープして、diff と直し方も同じ注釈に載せる。"""
    return message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin-root", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--ignore-list", default="", help="空白区切りの除外（scripts/ci/xxx.sh の形）")
    args = parser.parse_args(argv)
    problems = check(args.plugin_root, args.root, set(args.ignore_list.split()))
    for problem in problems:
        print(f"::error::{escape(problem)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
