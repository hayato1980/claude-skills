## issue-362

- 日付: 2026-12-25
- セッション: session_015GbAvPzzAAyReLwUjgrhYi
- PR: #658
- 何が起きたか: PR 本文に「3 件が実装前に失敗した」と書いたが、うち 1 件は実装を半分足した途中の状態で失敗したもので、実装前は通る。レビュー R1 の Spec で指摘された。

## body-check-counts-existing-test-after-added-blank-line

- 日付: 2026-12-25
- セッション: session_015GbAvPzzAAyReLwUjgrhYi
- PR: #658
- 何が起きたか: `body-check` の「テストを N 件追加」の実測が、足した空行の直後にある既存の `def test_` も数える（`ADDED_TEST_DEF` の `\s*` が改行をまたぐ）。足したテストは 4 件なのに 6 件と警告した。
