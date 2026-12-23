## mergeable-stays-dirty-after-main-merge

- 日付: 2026-12-15
- セッション: 記録なし
- PR: 利用側リポの PR 1 本
- 何が起きたか: 未マージの依存 PR を取り込んだブランチに main をマージして push したあと、手元の `git merge-tree` は通るのに、GitHub の `mergeable_state` が `dirty` のまま再計算されず、ready 化しても CI が起動しなかった。約 30 分止まり、意味のある変更を 1 つ push すると `clean` に変わった。
