"""一時 git リポを作るテストが共有する、git とファイルの補助。GitHub の偽物は `fake_github.py`。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

# コミットの作者・コミッタ。グローバルの git 設定に頼らず、どの環境でも同じ結果にする。
IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def git(repo: Path, *args: str) -> str:
    """`git -C repo args...` を走らせ、標準出力（末尾の空白を除く）を返す。失敗したら CalledProcessError。"""
    env = {**os.environ, **IDENTITY}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def write(root: Path, rel: str, text: str) -> None:
    """root 配下の rel に text を書く。親ディレクトリが無ければ作る。"""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def commit(repo: Path, message: str) -> None:
    """作業ツリーの変更を全部（削除も）ステージして、message で 1 コミットにする。"""
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
