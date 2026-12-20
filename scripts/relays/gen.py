#!/usr/bin/env python3
"""中継スクリプトを 1 つの正本（resolve.bash と骨組み）から生成する。標準ライブラリだけ。プラグインには同梱しない。

  gen.py [--root DIR]          生成して書き出す（既定: このリポの根）
  gen.py --check [--root DIR]  書き出さず、差分があれば rc 1

置き換えは `@@NAME@@` の str.replace。骨組みの `#@@#` で始まる行は生成器向けの注釈で、出力に出さない。断片はビルド時にインライン展開し、出力は自己完結（実行時の source は 0）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from relays import RELAYS, Relay

DEFAULT_ROOT = HERE.parent.parent
MODE = 0o755


def fragments() -> dict[str, str]:
    """resolve.bash を `#@@ <名前>` の行で区切って返す。"""
    out: dict[str, list[str]] = {}
    current = None
    for line in (HERE / "resolve.bash").read_text().splitlines(keepends=True):
        if line.startswith("#@@ "):
            current = line[4:].strip()
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return {k: "".join(v) for k, v in out.items()}


def indent(text: str, prefix: str) -> str:
    return "".join(prefix + line if line.strip() else line for line in text.splitlines(keepends=True))


def skeleton(name: str) -> str:
    """骨組みを読み、生成器だけが読む注釈（`#@@#` で始まる行）を落とす。"""
    lines = (HERE / name).read_text().splitlines(keepends=True)
    return "".join(line for line in lines if not line.startswith("#@@#"))


def session_closeout_subcommands() -> list[str]:
    """session_closeout の実在のサブコマンドを、本体の振り分け（`args_in[:1] == ["<語>"]`）から引く。使い方の行が実物とずれない。

    振り分けの書き方が変わって 1 つも引けないときは、空の使い方の行を出さずに止める。
    """
    main = HERE.parent.parent / "plugins" / "dev-workflow" / "scripts" / "session_closeout" / "__main__.py"
    words = re.findall(r'args_in\[:1\] == \["([a-z-]+)"\]', main.read_text())
    if not words:
        raise SystemExit(f"{main} からサブコマンドを引けない（振り分けの書き方が変わった）。gen.py の抽出を直す")
    return words


def render(relay: Relay) -> str:
    frag = fragments()
    shared = {
        "@@PLUGIN_KEY@@": frag["plugin-key"].strip(),
        "@@INSTALLED_JSON_PATH@@": frag["installed-json-path"].strip(),
    }
    if relay["kind"] == "hook":
        filt = indent(frag["jq-filter"].replace("@@PROJ_VAR@@", "proj"), "  ")
        text = skeleton("hook.bash.in").replace("@@JQ_FILTER@@", filt)
        for key, value in shared.items():
            text = text.replace(key, value)
        return text
    opt = ""
    if relay["plugin_root_option"]:
        opt = frag["plugin-root-opt"]
    text = skeleton("ci.bash.in")
    for key, value in shared.items():
        text = text.replace(key, value)
    text = text.replace("@@PLUGIN_ROOT_OPT@@", opt)
    text = text.replace("@@JQ_FILTER@@", frag["jq-filter"].replace("@@PROJ_VAR@@", "root"))
    text = text.replace("@@HEADER@@", relay["header"])
    text = text.replace("@@SUBCOMMANDS@@", "|".join(session_closeout_subcommands()))
    text = text.replace("@@REPO_ROOT_ENV@@", relay["repo_root_env"])
    return text.replace("@@SCRIPT@@", relay["script"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="書き出さず、差分があれば rc 1")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="出力先の根（既定: このリポ）")
    args = parser.parse_args(argv)

    drifted: list[str] = []
    for relay in RELAYS:
        data = render(relay).encode()
        for rel in relay["outputs"]:
            path = args.root / rel
            if args.check:
                if not path.is_file() or path.read_bytes() != data:
                    drifted.append(rel)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                path.chmod(MODE)
    if drifted:
        print("生成物が正本とずれています（gen.py を実行して直す）:", file=sys.stderr)
        for rel in drifted:
            print(f"  {rel}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
