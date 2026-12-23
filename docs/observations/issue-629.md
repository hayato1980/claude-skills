## test-git-commit-fails-once-in-precheck

- 日付: 2026-12-23
- セッション: session_015GbAvPtmrMy4MrR4gLkCA3
- PR: claude/issue-629
- 何が起きたか: push 前の `check_all.sh` で、差分と無関係なテストが準備の `git commit`（終了コード 128）で 1 件だけ error になり、単体と全体の流し直しは通った。`tests/gitrepo.py` はグローバルの git 設定を引き継ぎ、このコンテナは `commit.gpgsign=true`（原因がこれかは、標準エラーが残らず未確認）。

## issue-362

- 日付: 2026-12-23
- セッション: session_015GbAvPtmrMy4MrR4gLkCA3
- PR: #631
- 何が起きたか: PR 本文の red の件数に、テストを足し切る前の段階で流した結果を写し、最終の差分では流し直さなかった。レビュー R1 の Spec で、passed の件数と合計の食い違いを指摘された。
