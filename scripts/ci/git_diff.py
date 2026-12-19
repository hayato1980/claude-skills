"""差分の検査（check_*.py）が共有する、`base...HEAD` の差分の取得。"""

from __future__ import annotations

import subprocess
from pathlib import Path


def diff_against(root: Path, base: str, *paths: str) -> str:
    """`git diff --unified=0 base...HEAD`（`paths` があればその下だけ）。取れなければ OSError。"""
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--unified=0", "--no-renames", "--no-color", "--no-ext-diff", f"{base}...HEAD", *(["--", *paths] if paths else [])],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git diff が失敗しました（{base}）")
    return result.stdout
