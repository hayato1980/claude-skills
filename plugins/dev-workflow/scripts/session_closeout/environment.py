"""呼び出し環境から読む既定値（自分の session id 2 種・対象リポ）。

セッションの識別子を持つ環境変数は 2 つあり、別物。`CLAUDE_CODE_SESSION_ID` はローカルの UUID で、記録ファイル `projects/*/<uuid>.jsonl` の名前と一致する（`current_session_id`）。
`CLAUDE_CODE_REMOTE_SESSION_ID` は `cse_…` で、`normalize_session_id` が `session_…` にして API に使う（`default_self_id`）。
"""

from __future__ import annotations

import os
import subprocess

from .bundles import normalize_session_id, repo_from_remote_url


def default_self_id() -> str | None:
    raw = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID")
    return normalize_session_id(raw) if raw else None


def git_in_repo(*args: str, ok_codes: tuple[int, ...] = (0,)) -> str:
    """対象リポで `git <args>` を流した標準出力。`ok_codes` に無い終了コードは `ValueError`（標準エラーつき）。UTF-8 でないバイトは置換文字にする。

    中継が SESSION_CLOSEOUT_REPO_ROOT で対象リポを渡す（cwd は変えない: 引数の相対パスを保つため）。
    """
    root = os.environ.get("SESSION_CLOSEOUT_REPO_ROOT")
    cmd = ["git", *(["-C", root] if root else []), *args]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    except OSError as e:
        raise ValueError(f"git {' '.join(args)} を流せない: {e}") from e
    if result.returncode not in ok_codes:
        raise ValueError(f"git {' '.join(args)} が失敗: {result.stderr.strip()}")
    return result.stdout


def default_repo() -> str:
    try:
        url = git_in_repo("remote", "get-url", "origin").strip()
    except ValueError as e:
        raise ValueError(f"git remote origin を読めない（--repo owner/repo で渡す）: {e}") from e
    return repo_from_remote_url(url)


def current_session_id() -> str:
    session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session_id:
        raise ValueError("環境変数 CLAUDE_CODE_SESSION_ID が未設定（セッションの中で呼ぶ）")
    return session_id
