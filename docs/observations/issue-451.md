## split-out-work-without-tracking-issue

- 日付: 2026-12-20
- セッション: session_015GbAvQ2HYP13SvjuxemoAt
- PR: #448
- 何が起きたか: issue の追記が残りを別 PR にすると決めていたのに、修正側は PR 本文を `Closes` にし、残りを追う issue 番号も書かなかった。そのままマージすると追う場所が無くなる形で、レビュー R1 の Spec で指摘された。`Refs` に直し、残りを issue のコメントに書いた。
