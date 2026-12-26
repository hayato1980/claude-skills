## precheck-run-before-commit

- 日付: 2026-12-20
- セッション: session_015GbAvNn9iJMKWWLbAgkPs6
- PR: #437
- 何が起きたか: 修正側が、新しいテストファイルを commit する前に `check_all.sh` を流し、通ったので push した。差分系の検査は commit 済みの差分だけを見るので、判断 0007 の違反が見つからず、レビュー R1 で指摘された。

## precheck-run-before-commit

- 日付: 2026-12-21
- セッション: session_015GbAvS2R3GAQGqDWWreS6V
- PR: #510
- 何が起きたか: 修正側が、1 回目の push の前に `check_all.sh` を commit の前に流した。気づいて commit 後に差分系の検査を流し直し、すり抜けは無かった。
