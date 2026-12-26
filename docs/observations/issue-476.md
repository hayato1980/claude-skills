## output-text-changed-without-checking-all-paths

- 日付: 2026-12-21
- セッション: session_015GbAvRqxEbW4NJ2NEYbw7o
- PR: #472
- 何が起きたか: 修正側が、`roundtrip` の `次:` 文の言い方を `close` の場合だけ考えて変え、同じ文が出る `wait` で成り立つかを確かめなかった。段が飛ぶ形と確認が二重になる形の 2 件を、レビュー R1 の Spec で指摘された。
