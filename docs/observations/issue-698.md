## mutation-check-reads-stale-pyc

- 日付: 2026-12-26
- セッション: session_015GbAvMtb8ZrVF3pcqBtXxW
- PR: claude/issue-698
- 何が起きたか: テストが落ちることの確認で、同じ長さの壊し方を同じ秒内に続けて掛けたら、前の壊し方の `.pyc` が読まれ、前と同じ結果が出た。`PYTHONDONTWRITEBYTECODE=1` と `__pycache__` の削除で流し直した。
