## test-helper-content-duplicated

- 日付: 2026-12-21
- セッション: session_015GbAvMTXVpBsp1hZb2adEz
- PR: #455
- 何が起きたか: 修正側が、フェンスの開閉の規則を確かめる同じ表を 2 つのテストファイルにそれぞれ書いた。レビュー R1 の Standards で重複を指摘され、`tests/conftest.py` の 1 か所にまとめた。

## test-helper-content-duplicated

- 日付: 2026-12-22
- セッション: session_015GbAvPTfzcNtgCiMYU7dzW
- PR: #533
- 何が起きたか: 修正側が、テスト用の補助関数を足すとき、同じファイルの別の補助関数 2 つの中身を写した。レビュー R1 の Standards で指摘され、共通の関数に切り出した。
