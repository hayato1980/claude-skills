# dispatch された子のレビュー dispatch

**読むのは、`create-ccw-session` で dispatch された子（修正側）。** 親は読まない。hook `pr-review-dispatch.sh`（PR 作成時）と `tdd-seam-policy.sh`（PR を作るフローの発動時）がこのファイルの絶対パスを差し込む。根拠は [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)。

**`<根>`**: このファイルのあるディレクトリ（`review-dialogue/`）の `../..`（プラグインの根）の絶対パス。

## レビューの dispatch

- **自分でレビューを回さない。** `/code-review` も `/review-dialogue` も自分の会話内では呼ばない（同じセッション・同じモデルの自己レビューになる）。head が `claude/issue-<番号>` の PR を作った修正側が、フロー語を問わず、別セッションにレビューを dispatch する。手順は下の節。
- **hook は PR 作成をコマンドの文字列から読む。** スクリプトのファイルから実行した作成、エンドポイントを変数に入れた作成、バックグラウンドで実行した作成は拾えないので、hook を待たずに自分で dispatch する。
- **head が `claude/issue-<番号>` でない修正側（ふつうの直接作業）は dispatch しない。** 線は prompt ではなく head ブランチで引く。レビューはオーナーが `/create-ccw-session #NNN review-dialogue` で別途 dispatch する。
- **レビュー側は push しない。** 指摘は PR 上のスレッドで届き、直すのは修正側。全スレッドが resolved になるまで往復する（→ 次の節の手順 3）。

## PR 作成後の自動レビュー dispatch

`claude/issue-<番号>` への push と draft PR 作成を終えたら、オーナーの指示を待たず、subscribe してターンを終える前に行う。PR 作成が 403 `secondary rate limit` で拒否されたら、続けて再試行せず、手順 3 のコードブロックにある runbook の「二次レート制限で拒否されたとき（両側共通）」の節を先に引いて従う。

1. **相手（レビュー側）が既にいないか確かめる。** `scripts/ci/session_closeout.sh --plugin-root <根> counterpart --want reviewer --issue <番号>` を `bash` を前置せず実行し、判定が出るまで標準エラーの `次:` 行に従う（判定の規則は → [判断 0008](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0008-counterpart-rule-lives-in-one-script.md)）。
   - `found <session_id>` → dispatch しない（2 本走ると相手を引けなくなる）。
   - `none` → 手順 2 へ。
   - `ambiguous …`・終了コード 1・中継が無い・失敗 → dispatch せず、相手を引けなかったと明示して人へ渡す。
2. **引数を作り、`create_session` を 1 回呼ぶ。** `scripts/ci/session_closeout.sh --plugin-root <根> dispatch-args --issue <番号> --flow review-dialogue --tag <第3要素>` を `bash` を前置せず実行し、出力の `do create_session {…}` の引数のまま呼ぶ（引数と出力の読み方は → [`create-session-args.md`](../create-ccw-session/create-session-args.md#create_session-の引数)）。第 3 要素は、`gh api repos/{owner}/{repo}/issues/<番号>` のタイトルに `docs/agents/ccw-dispatch.md` の `## タグの決め方` を当てて取る（取れなければ `--tag` を付けない）。dispatch する前の門は通し直さない。終了コード 1 は、dispatch せず理由を添えて人へ渡す。`effort` を理由に拒否されたら、外して 1 回だけ呼び直す。
   - dispatch したレビュー側の id（`create_session` の結果）は覚えておいてよい（`counterpart --child <id>` で上書きできる）。忘れても、`counterpart` が `list_sessions(children=true)` から引く。
   - **結果が `SESSION_STATUS_PENDING`（上限で未起動）のときは、dispatch できたときと同じに扱い**、手順 3 へ進む。`create_session` は呼び直さず、`send_message` も足さない。起こすのは[ラウンドの閉じ方](./runbook.md#ラウンドの閉じ方両側共通)に任せ、来なければ runbook の[相手が来ないとき](./runbook.md#相手が来ないとき)の判定に乗る。
   - **`create_session` が auto モードの分類器に拒否されたとき**（`tool_result_meta` の `non_execution_kind` が `automode-blocked`、`remedy` が `allow_rule` で `mcp__claude-code-remote__create_session`）は、**迂回せず止まる**。別の手段で dispatch せず、自分でレビューも回さない。「#<番号> のレビュー側を dispatch したい。`mcp__claude-code-remote__create_session` の許可ルールが要る」とセッションの応答と PR 本体（`[修正] レビュー dispatch が拒否された`）の両方に書き、`ready-for-human` を付けて待つ。許可が返ったら `create_session` を **1 回だけ**呼び直す（再び拒否されたら同じ形で伝えて止まる）。許可ルールの置き場は README「各リポに置く中継スクリプト」。
3. **runbook「修正側の手順」に合流する。** 通して読まず、**その場面の節だけ**を引く（`<base>` は `<根>/skills/review-dialogue`）。一度引いた節は、文脈に残っていればそれを使い、要約で消えていたら引き直す。

   ```
   # 最初のスレッド返信・push・ポークの前（読んでいなくても守る分と、PR 作成直後に張る自己チェックイン）
   <根>/scripts/runbook_section.py <base>/runbook.md "hook が差し込む最低限"
   <根>/scripts/runbook_section.py <base>/runbook.md "2. PR を作ったら必ず自己チェックインを張る"

   # ラウンドを閉じる（返信・push のたび。相手を引く・ポーク・自己チェックイン・購読の 4 手）
   <根>/scripts/runbook_section.py <base>/runbook.md "ラウンドの閉じ方（両側共通）"

   # レビュー側の指摘・通知が来た
   <根>/scripts/runbook_section.py <base>/runbook.md "3. 指摘に応える"

   # CI 赤・マージコンフリクト
   <根>/scripts/runbook_section.py <base>/runbook.md "4. CI 赤・マージコンフリクトを自分で直す"

   # push の前後
   <根>/scripts/runbook_section.py <base>/runbook.md "9. push の前後に"
   <根>/scripts/runbook_section.py <base>/runbook.md "7. やらないこと"

   # 繰り返すなら実害、と気づいた
   <根>/scripts/runbook_section.py <base>/runbook.md "10. 観察を記録する"

   # 相手が来ない・チェックインを使い切った
   <根>/scripts/runbook_section.py <base>/runbook.md "相手が来ないとき"
   <根>/scripts/runbook_section.py <base>/runbook.md "6. チェックインを使い切っても thread が 0 なら人へ渡す"
   <根>/scripts/runbook_section.py <base>/runbook.md "6-1. 未対応の thread が残ったままチェックインを使い切ったら、レビュー側に確かめる"

   # GitHub への書き込み（PR 作成を含む）が 403 `secondary rate limit` で拒否された
   <根>/scripts/runbook_section.py <base>/runbook.md "二次レート制限で拒否されたとき（両側共通）"

   # マージされた
   <根>/scripts/runbook_section.py <base>/runbook.md "8. マージされたら retro を回して締める"
   ```
