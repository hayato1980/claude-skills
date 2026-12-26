## hook-test-uses-unrealistic-environment

- 日付: 2026-12-21
- セッション: session_015GbAvQW77eXHEmjBfh2kXA
- PR: #474
- 何が起きたか: 修正側が、PostToolUse hook の本体のテストに、実際の hook が受け取らない環境変数と cwd を与えた。実環境では対象リポを引けず dispatch の記録が書けない欠陥が隠れ、レビュー R1 の Spec で指摘された。往復が 1 周増えた。
