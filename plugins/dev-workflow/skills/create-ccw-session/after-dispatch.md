# dispatch したあと

必要になったときに使う。定期的に見に行かない。**親は dispatch した子の往復を監視しない**（自分が作った PR への応答は別。修正側として runbook に従う）。

| やること | ツール |
|---|---|
| 進捗を見る | `mcp__claude-code-remote__get_session`（`task_summary`） |
| 追加指示を送る | `mcp__claude-code-remote__send_message` |
| 止める | `mcp__claude-code-remote__interrupt_session` |
| 終わったセッションを片付ける | `mcp__claude-code-remote__archive_session`（知見の着地と後続の dispatch を済ませてから） |
| dispatch 済み・往復の相手を引く | `scripts/ci/session_closeout.sh --plugin-root <根> counterpart --want reviewer --issue <番号>` を実行し、`call` 行を呼んで `rerun` 行の引数を付けて再実行する（子の一覧・`get_session` もスクリプトが頼む）。作法の正準は [runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 1 |

- **`list_sessions` の `tags` 引数では絞り込めない**（OAuth caller 専用で、セッションの中から呼ぶとエラー）。突き合わせの規則はスクリプトの 1 か所にあり、ここには写さない。
- **子が `IDLE` でも止まっているとは限らない。** `post_turn_summary` の `status_detail` にある次のチェックインの UTC 時刻（書き方は [runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 3）がまだ過ぎていなければ、正常に待っている。`send_message` で起こさない。過ぎていたら止まっていると判断する。
- **クローンされていないと疑ったら、破棄する前に `get_session` で `session_context.sources` にリポジトリの URL があるか確かめる。** 確かめずに起動し直しかけ、実は着手済みだった例がある。
- dispatch した issue は子に任せ、親は別の作業に移る（同じ issue を親でも直すと衝突する）。同時に dispatch するときは領域をばらす。
