## test-git-commit-fails-once-in-precheck

- 日付: 2026-12-23
- セッション: session_015GbAvPtmrMy4MrR4gLkCA3
- PR: claude/issue-629
- 何が起きたか: push 前の `check_all.sh` で、差分と無関係なテストが準備の `git commit`（終了コード 128）で 1 件だけ error になり、単体と全体の流し直しは通った。`tests/gitrepo.py` はグローバルの git 設定を引き継ぎ、このコンテナは `commit.gpgsign=true`（原因がこれかは、標準エラーが残らず未確認）。
