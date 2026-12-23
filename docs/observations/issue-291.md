## sibling-helpers-not-checked-before-writing

- 日付: 2026-12-19
- セッション: 記録なし
- PR: #289
- 何が起きたか: 新しい CI 検査スクリプトを、兄弟スクリプトを読まずに書いた。節の切り出しを独自に実装し、共通の docstring の 1 文も無く、レビュー R1 の Standards で 2 件指摘された。

## sibling-helpers-not-checked-before-writing

- 日付: 2026-12-19
- セッション: session_015GbAvS3VXBhjFz3JN35CC5
- PR: 利用側リポの PR 1 本
- 何が起きたか: 新しいモジュールで、既に別のモジュールにある計算と、同じ形が 2 か所にある判定を書き直した。レビュー R1 で重複を指摘され、判定を 1 か所に切り出す 1 往復の手戻りになった。
