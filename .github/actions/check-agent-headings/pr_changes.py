"""Actions のイベントから、この PR が触ったファイルを読む。

読み方は比較 API（`GET /repos/{repo}/compare/{base}...{head}`）。checkout の深さや ref に依らず、呼び出し側のトークンは `contents: read` で足りる。
"""

from __future__ import annotations

import http.client
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

# 比較 API の files はここで打ち切られる（超えた分は、ページを送っても返らない）。
MAX_FILES = 300


class Unreadable(Exception):
    """PR が触ったファイルの一覧を読めない。"""


def changed_paths(event: Path) -> set[str]:
    """PR が触ったファイルの、リポの根からのパス。PR でない実行（main への push など）は、触ったファイルが無い。"""
    try:
        payload = json.loads(event.read_text(encoding="utf-8"))
        if "pull_request" not in payload:
            return set()
        pull = payload["pull_request"]
        base, head = urllib.parse.quote(pull["base"]["ref"]), pull["head"]["sha"]
        api = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
        # per_page はコミットの件数。files は 1 ページ目にまとめて載る。
        request = urllib.request.Request(f"{api}/repos/{os.environ['GITHUB_REPOSITORY']}/compare/{base}...{head}?per_page=1")
        request.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
        with urllib.request.urlopen(request, timeout=30) as response:
            files = json.load(response)["files"]
        if len(files) >= MAX_FILES:
            raise Unreadable(f"比較 API が返すファイルは {MAX_FILES} 件までで、打ち切られています")
        # 改名は、旧い名前の文書も消えるので、触ったことにする。
        return {entry["filename"] for entry in files} | {entry["previous_filename"] for entry in files if entry["status"] == "renamed"}
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
        raise Unreadable(f"{type(e).__name__}: {e}") from e
