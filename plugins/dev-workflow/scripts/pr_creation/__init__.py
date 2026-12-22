"""`claude/issue-<N>` の PR をめぐる hook の判定: PR 作成（PostToolUse の入力 → 「PR を作ったか・head は何か」）と、Skill の発動時の念押し（`skill`）、レビュー dispatch の差し込み文。

入口は `detect` / `issue_of`（`session_closeout.bundles` の再公開）/ `render`。hook は `python3 -m pr_creation hook`（`hooks/impl/pr-review-dispatch.sh`）と `python3 -m pr_creation skill`（`hooks/impl/tdd-seam-policy.sh`）で呼ぶ。
"""

from __future__ import annotations

from session_closeout.bundles import issue_of

from .detect import PrCreation, detect
from .render import render

__all__ = ["PrCreation", "detect", "issue_of", "render"]
