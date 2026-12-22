#!/usr/bin/env python3
"""利用側リポの `scripts/ci/<名前>.sh`（中継の写し）が、プラグインの `templates/<名前>.sh` と一致しているかを確かめる。

写しは README の手順で手で取り込むもので、テンプレートが変わっても気づけない。
写しが**ある**ときだけ、一致と実行権限を求める。無いことでは落とさない。

動きに関わる行が違う写し・実行権限無しの写しは `::error` を出して終了コード 1 で落とす。
コメント行と空行だけが違う写しは `::warning` で知らせるだけ（終了コード 0）。
意図して古い版を置くリポは入力 `relay-ignore` で外す。

比較はアクションに同梱のテンプレートとする。違いがあったときだけ GitHub の API を読み、比べた版を指す取得コマンドを案内に載せる。
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import http.client
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# 配布元（公開リポ）。利用側は認証なしで raw の URL からテンプレートを取れる。
REPOSITORY = "hayato1980/claude-skills"
TEMPLATE_DIR = "plugins/dev-workflow/templates"


def templates(plugin_root: Path) -> list[Path]:
    return sorted((plugin_root / "templates").glob("*.sh"))


def api_get(resource: str, **query: str) -> Any:
    base = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
    request = urllib.request.Request(f"{base}/repos/{REPOSITORY}/{resource}?{urllib.parse.urlencode(query)}")
    if token := os.environ.get("GITHUB_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def commit_of(name: str, content: bytes, ref: str) -> str | None:
    """`ref` の履歴で、テンプレートの中身が `content` のコミット。引けなければ None。

    `ref`（`main` など）はアクションの取得後に先へ進みうるので、URL にはそのまま置かず、中身が同じコミットに固定する。
    """
    path = f"{TEMPLATE_DIR}/{name}"
    want = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
    try:
        for commit in api_get("commits", sha=ref, path=path, per_page="10"):
            if api_get(f"contents/{path}", ref=commit["sha"])["sha"] == want:
                return str(commit["sha"])
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None
    return None


def fix_command(name: str, content: bytes, ref: str) -> str:
    """写し `scripts/ci/<name>` に、比べたテンプレートを取り込むコマンド。版を固定できなければ、そのことも書く。"""
    commit = commit_of(name, content, ref)
    rel = f"scripts/ci/{name}"
    url = f"https://raw.githubusercontent.com/{REPOSITORY}/{commit or ref}/{TEMPLATE_DIR}/{name}"
    command = f"curl -fsSL {url} -o {rel} && chmod +x {rel}"
    if commit:
        return command
    return f"{command}\n（比べた版のコミットを引けなかったので {ref} を指しています。比べた版と違うことがあります）"


def behavior_lines(script: bytes) -> list[bytes]:
    """コメント行と空行を除いた行。1 行目の shebang は残す。CR は行の一部（CRLF の写しは動かない）。"""
    lines = script.split(b"\n")
    return [
        line
        for number, line in enumerate(lines)
        if (number == 0 and line.startswith(b"#!")) or (line.lstrip(b" \t") and not line.lstrip(b" \t").startswith(b"#"))
    ]


def check(plugin_root: Path, root: Path, ignore: set[str], ref: str) -> list[tuple[str, str]]:
    """(注釈の種類, 文) の列。error は落とす。warning は知らせるだけ。"""
    problems: list[tuple[str, str]] = []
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
            fix = fix_command(template.name, want, ref)
            if behavior_lines(have) != behavior_lines(want):
                problems.append(("error", f"{rel} がテンプレートと違います（古い写し）。取り込み直してください:\n{diff}\n{fix}"))
                continue
            problems.append(("warning", f"{rel} がテンプレートとコメント・空行だけ違います（動きは同じ）。取り込むなら:\n{diff}\n{fix}"))
        if not os.access(copy, os.X_OK):
            problems.append(("error", f"{rel} に実行権限がありません。chmod +x {rel}"))
    return problems


def escape(message: str) -> str:
    """GitHub のワークフローコマンドは 1 行。改行などをエスケープして、diff と直し方も同じ注釈に載せる。"""
    return message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin-root", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--ignore-list", default="", help="空白区切りの除外（scripts/ci/xxx.sh の形）")
    parser.add_argument("--ref", default="", help="このアクションを取得した ref（github.action_ref）。空なら main")
    args = parser.parse_args(argv)
    problems = check(args.plugin_root, args.root, set(args.ignore_list.split()), args.ref or "main")
    for level, message in problems:
        print(f"::{level}::{escape(message)}")
    return 1 if any(level == "error" for level, _ in problems) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
