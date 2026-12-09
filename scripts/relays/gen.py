#!/usr/bin/env python3
"""中継スクリプトを 1 つの正本（resolve.bash と骨組み）から生成する。標準ライブラリだけ。プラグインには同梱しない。

  gen.py [--root DIR]          生成して書き出す（既定: このリポの根）
  gen.py --check [--root DIR]  書き出さず、差分があれば rc 1

置き換えは `@@NAME@@` の str.replace。断片はビルド時にインライン展開し、出力は自己完結（実行時の source は 0）。
"""
from __future__ import annotations

import argparse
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


def render(relay: Relay) -> str:
    frag = fragments()
    if relay["kind"] == "hook":
        filt = indent(frag["jq-filter"].replace("@@PROJ_VAR@@", "proj"), "  ")
        return (HERE / "hook.bash.in").read_text().replace("@@JQ_FILTER@@", filt)
    opt = ""
    if relay["plugin_root_option"]:
        opt = frag["plugin-root-opt"]
    text = (HERE / "ci.bash.in").read_text()
    text = text.replace("@@PLUGIN_ROOT_OPT@@", opt)
    text = text.replace("@@JQ_FILTER@@", frag["jq-filter"].replace("@@PROJ_VAR@@", "root"))
    text = text.replace("@@HEADER@@", relay["header"])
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
