"""文脈に載る文のファイル（判断 0021 の「対象」）。経緯の検査と予算の検査が共有する。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True)
class Scope:
    """対象になるファイルの種類。"""

    is_script: bool  # スクリプトは差し込み文を持つファイル。コメント（出力しない文）は対象外


def scope_of(path: str) -> Scope | None:
    """リポの根からの相対パスが対象なら Scope、対象外なら None。"""
    parts = PurePosixPath(path).parts
    if len(parts) < 3 or parts[0] != "plugins":
        return None
    if parts[2] == "skills" and path.endswith(".md"):
        return Scope(is_script=False)
    if parts[2] == "hooks" and path.endswith((".sh", ".py")):
        return Scope(is_script=True)
    if parts[2:4] == ("scripts", "pr_creation") and path.endswith((".py", ".md")):
        return Scope(is_script=path.endswith(".py"))  # .md は差し込み文そのもの
    if parts[2:] == ("scripts", "session_closeout", "notes.py"):
        return Scope(is_script=True)  # hook が文脈へ足す文だけを置くファイル
    return None
