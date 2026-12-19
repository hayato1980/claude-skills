# dispatch された子のレビュー dispatch

**読むのは、`create-ccw-session` で dispatch された子（修正側）。** 親が dispatch するときは読まない。hook `pr-review-dispatch.sh`（PR 作成時）と `tdd-seam-policy.sh`（PR を作るフローの発動時）がこのファイルの絶対パスを差し込む。根拠は [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)。

**`<根>`** は、このファイルのあるディレクトリ（`create-ccw-session/`）の `../..`（プラグインの根）の絶対パス。hook の差し込み文にも `--plugin-root` として入っている。

## レビューの dispatch

- **dispatch された実装セッションは、自分でレビューを回さない。** `/code-review` も、それを包む `/review-dialogue` も、自分の会話内では呼ばない（同じセッション・同じモデルの自己レビューになる）。
- **レビューは別セッションに dispatch する。** これは自己レビューとは別の操作で、head が `claude/issue-<番号>` の PR を作った修正側が自分で行う（フロー語は `tdd` に限らない）。手順は下の節。
- **レビュー側は push しない。** 指摘は PR 上のスレッドで届き、直すのは修正側。全スレッドが解決するまで往復する（→ [runbook](../review-dialogue/runbook.md)）。差分の基準点は毎回 merge-base。
- 同じ `claude/issue-<番号>` へ push するのは修正側だけなので、レビュー側と並走してもブランチを取り合わない。

## PR 作成後の自動レビュー dispatch

`claude/issue-<番号>` への push と draft PR 作成を終えたら、オーナーの指示を待たず、subscribe してターンを終える前に行う。

1. **既存のレビューが無いか確かめる。** `scripts/ci/session_closeout.sh --plugin-root <根> counterpart --want reviewer --issue <番号>` を実行し、`call` 行を全部呼んで、最後の `rerun` 行の引数を付けて同じコマンドを再実行する（判定が出るまで）。結果は記録から読まれ、`--since`（自分の `created_at`）・dispatch した子・`list_sessions(children=true)` もスクリプトが自分の `get_session` から引く。呼び方と終了コードの扱いは [runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 1。判定の規則はスクリプトの 1 か所だけにあり、ここに写さない（→ [判断 0008](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0008-counterpart-rule-lives-in-one-script.md)）。ここで終了コード 1（`get_session` の失敗を含む）が出たときは下の「人へ渡す」。
   - `found <session_id>` → 既に走っている。dispatch しない（2 本走ると相手を引けなくなる）。
   - `none` → 手順 2 へ。
   - `ambiguous …`、中継が無い・失敗（終了コード 1）→ dispatch せず人へ渡す。
2. **`create_session` を 1 回呼ぶ。** 引数は [`SKILL.md`](./SKILL.md#呼び出し例) の「そのレビュー」の例と同じ。`title` の issue タイトルと第 3 タグは `gh api repos/{owner}/{repo}/issues/<番号>` で取り直す（第 3 タグの取り方は対象リポの `docs/agents/ccw-dispatch.md`）。dispatch する前の門は通し直さない（実装の dispatch で通っている）。`effort` は、対象リポの `## effort 表に足す行` に `review-dialogue` の行があるときだけ、[`SKILL.md`](./SKILL.md) の規則（`small-diff` は自分の PR の差分で測る）で足す。`create_session` が `effort` を理由に拒否したら、外して 1 回だけ呼び直す。
   - `create_session` が成功したら、`scripts/ci/session_closeout.sh --plugin-root <根> dispatch-record --issue <番号> --session <返ってきた id> --flow review-dialogue` で issue に dispatch の記録を残す（`gate` が一覧の代わりに読む。→ [判断 0019](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md)）。
   - dispatch したレビュー側の id（`create_session` の結果）は覚えておいてよい（`counterpart --child <id>` で上書きできる。一覧を遡らずに決まる）。忘れても、`counterpart` が `list_sessions(children=true)` から引く（条件は `--help` が正本。[runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 1）。
   - **作成はされたが、セッション数の上限で起動しないとき**（結果が `SESSION_STATUS_PENDING`）は、**dispatch できたときと同じに扱い**、手順 3 へ進む。prompt は保持されていて、上限が空けば起動して走る。`create_session` は呼び直さない。相手を起こすのはふだんの[ラウンドの閉じ方](../review-dialogue/runbook.md#ラウンドの閉じ方両側共通)（ポークと自己チェックイン）に任せ、それ以外の `send_message` を足さない。人へ渡すかどうかは runbook の[相手が来ないとき](../review-dialogue/runbook.md#相手が来ないとき)の判定に乗る。
   - **`create_session` が auto モードの分類器に拒否されたとき**（`tool_result_meta` の `non_execution_kind` が `automode-blocked`、`remedy` が `allow_rule` で `mcp__claude-code-remote__create_session`）は、**迂回せず止まる**。別の手段で dispatch せず、自分でレビューも回さない。オーナーに、何をしたいか（#<番号> のレビュー側を dispatch したい）と、どの許可が要るか（`mcp__claude-code-remote__create_session` の許可ルール）を、セッションの応答と PR 本体（`[修正] レビュー dispatch が拒否された`）の両方に書き、`ready-for-human` を付けて待つ。オーナーが許可を返したら、`create_session` を **1 回だけ**呼び直す（再び拒否されたら同じ形でもう一度伝えて止まる）。対象リポの `.claude/settings.json` にその許可ルールが要る（README「各リポに置く中継スクリプト」）。
3. **runbook「修正側の手順」に合流する。** runbook は通して読まず、**その場面の節だけ**を引く（`<base>` は `<根>/skills/review-dialogue`）。この会話で一度引いた節は、文脈に残っていればそれを使い、要約で消えていたら引き直す。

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

   # push の直前
   <根>/scripts/runbook_section.py <base>/runbook.md "9. push の前後に"
   <根>/scripts/runbook_section.py <base>/runbook.md "7. やらないこと"

   # 相手が来ない・チェックインを使い切った
   <根>/scripts/runbook_section.py <base>/runbook.md "相手が来ないとき"
   <根>/scripts/runbook_section.py <base>/runbook.md "6. チェックインを使い切っても thread が 0 なら人へ渡す"
   <根>/scripts/runbook_section.py <base>/runbook.md "6-1. 未対応の thread が残ったままチェックインを使い切ったら、レビュー側に確かめる"

   # マージされた
   <根>/scripts/runbook_section.py <base>/runbook.md "8. マージされたら retro を回して締める"
   ```
