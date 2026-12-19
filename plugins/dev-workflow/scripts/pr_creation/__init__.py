"""PR 作成の判定（PostToolUse の入力 → 「PR を作ったか・head は何か」）と、レビュー dispatch の差し込み文。

入口は `detect` / `issue_of` / `render`。hook（`hooks/impl/pr-review-dispatch.sh`）は `python3 -m pr_creation hook` で呼ぶ。
"""

from __future__ import annotations

from .detect import PrCreation, detect, issue_of
from .render import render

__all__ = ["PrCreation", "detect", "issue_of", "render"]
