## reconcile-row-written-without-opening-diff

- 日付: 2026-12-25
- セッション: session_015GbAvQ7Rc7Fh4dfjzB1wEC
- PR: #660
- 何が起きたか: 修正側が突き合わせ表に、差分を開いて確かめないまま「2 か所で引数を渡した」と書き、片方の渡し漏れをレビュー R1 で指摘された。テストも片方の経路しか見ていなかった。
