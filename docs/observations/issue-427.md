## fixer-reply-without-role-marker

- 日付: 2026-12-20
- セッション: 記録なし
- PR: 記録なし（`pr-without-issue` の経路）
- 何が起きたか: 修正側が、dispatch 後に読む手順を読まずにスレッドへ返信し、先頭の `[修正]` が抜けた。`roundtrip wait` が返信を数えず、レビュー側が打ち切りに進みかけた。R2 で指摘され、次の返信から付けた（#32 と同じ型）。
