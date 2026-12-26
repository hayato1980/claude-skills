## behavior-comment-written-without-reading-code

- 日付: 2026-12-20
- セッション: session_015GbAvPoYKTxGukNYyxJKHq
- PR: #422
- 何が起きたか: 修正側が、環境変数 `READY_MERGE_PRECHECK_DELAY` の説明を、使う箇所を読まずにスクリプト冒頭のコメントへ書いた。実際の待ちの場面と違い、レビュー R1 で指摘された。往復が 1 周増えた。

## behavior-comment-written-without-reading-code

- 日付: 2026-12-21
- セッション: session_015GbAvQW77eXHEmjBfh2kXA
- PR: #474
- 何が起きたか: 修正側が、hook 本体のコメントに `is_error` の扱いと書き込みの場所を書いたが、どちらも実コードと違った。レビュー R1 で指摘され、往復が 1 周増えた。
