## issue-597

- 日付: 2026-12-26
- セッション: session_015GbAvQ2NkUrybL4mdNZG1A
- PR: #693
- 何が起きたか: `session_closeout/body_check.py` の警告文を hook の差し込み文に流用したが、このファイルは予算と経緯の検査の対象外だった。「予算の検査は通った」と PR に書き、R1 で指摘された。

## new-network-read-reaches-real-service-in-existing-tests

- 日付: 2026-12-26
- セッション: session_015GbAvQ2NkUrybL4mdNZG1A
- PR: #693
- 何が起きたか: hook の入口に GitHub の読み取りを足し、subprocess のテストだけ向き先を差し替えた。同じ入口を直接呼ぶ既存のテストが実物の GitHub を読むようになり、失敗を握りつぶすので通り続けて、R1 で指摘された。
