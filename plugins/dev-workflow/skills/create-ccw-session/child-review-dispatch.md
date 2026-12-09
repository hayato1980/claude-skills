# 払い出された子のレビュー払い出し

**読むのは、`create-ccw-session` で払い出された子（修正側）。** 親が払い出すときは読まない。hook `pr-review-dispatch.sh`（PR 作成時）と `tdd-seam-policy.sh`（PR を作るフローの発動時）がこのファイルの絶対パスを差し込む。根拠は [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)。

**`<根>`** は、このファイルのあるディレクトリ（`create-ccw-session/`）の `../..`（プラグインの根）の絶対パス。hook の差し込み文にも `--plugin-root` として入っている。

## レビューの払い出し

- **払い出された実装セッションは、自分でレビューを回さない。** `/code-review` も、それを包む `/review-dialogue` も、自分の会話内では呼ばない（同じセッション・同じモデルの自己レビューになる）。
- **レビューは別セッションに払い出す。** これは自己レビューとは別の操作で、head が `claude/issue-<番号>` の PR を作った修正側が自分で行う（フロー語は `tdd` に限らない）。手順は下の節。
- **レビュー側は push しない。** 指摘は PR 上のスレッドで届き、直すのは修正側。全スレッドが解決するまで往復する（→ [runbook](../review-dialogue/runbook.md)）。差分の基準点は毎回 merge-base。
- 同じ `claude/issue-<番号>` へ push するのは修正側だけなので、レビュー側と並走してもブランチを取り合わない。

## PR 作成後の自動レビュー払い出し

`claude/issue-<番号>` への push と draft PR 作成を終えたら、オーナーの指示を待たず、subscribe してターンを終える前に行う。

1. **既存のレビューが無いか確かめる。** `list_sessions(children=true)` を引いてファイルにし（`--children`。候補ごとの `get_session` を `--session` で足す。決まらず `mine=true` に落とすときの件数は `list-call --for page` が出す行。`pull`・呼び足しは runbook 手順 1）、`scripts/ci/session_closeout.sh --plugin-root <根> counterpart --want reviewer --issue <番号> --since <このセッションの created_at> <保存ファイル>...` に渡す（`created_at` は `get_session` を `session_id` なしで呼んだ自分の記録の値。レビュー側は修正側より後にしか作られないので、issue の作成時刻より何日も新しく、先頭の 1 ページで打ち切れる → #109。issue の作成時刻に回すのは、修正側が払い出されたセッションでなく自分の記録を引けない場合だけで、その扱いは runbook に置く。ここで `get_session` が失敗したときは下の「人へ渡す」）。呼び方と終了コードの扱いは [runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 1。判定の規則はスクリプトの 1 か所だけにあり、ここに写さない（→ [判断 0008](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0008-counterpart-rule-lives-in-one-script.md)）。
   - `found <session_id>` → 既に走っている。払い出さない（2 本走ると相手を引けなくなる）。
   - `none` → 手順 2 へ。
   - `ambiguous …`、中継が無い・失敗・`get_session` の失敗 → 払い出さず人へ渡す。
2. **`create_session` を 1 回呼ぶ。** 引数は [`SKILL.md`](./SKILL.md#呼び出し例) の「そのレビュー」の例と同じ。`title` の issue タイトルと第 3 タグは `gh api repos/{owner}/{repo}/issues/<番号>` で取り直す（第 3 タグの取り方は対象リポの `docs/agents/ccw-dispatch.md`）。払い出す前の門は通し直さない（実装の払い出しで通っている）。
   - 払い出したレビュー側の id（`create_session` の結果）は覚えておき、以後 `counterpart` に `--child <id>` と `get_session` の結果（`--session`）で渡す。一覧を遡らずに決まる。id を忘れたときは `list_sessions(children=true)` の結果を `--children`、候補ごとの `get_session` の結果を `--session` で渡す（条件は `--help` が正本。[runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 0'）。
   - **`create_session` が auto モードの分類器に拒否されたとき**（`tool_result_meta` の `non_execution_kind` が `automode-blocked`、`remedy` が `allow_rule` で `mcp__claude-code-remote__create_session`）は、**迂回せず止まる**。別の手段で払い出さず、自分でレビューも回さない。オーナーに、何をしたいか（#<番号> のレビュー側を払い出したい）と、どの許可が要るか（`mcp__claude-code-remote__create_session` の許可ルール）を、セッションの応答と PR 本体（`[修正] レビュー払い出しが拒否された`）の両方に書き、`ready-for-human` を付けて待つ。オーナーが許可を返したら、`create_session` を **1 回だけ**呼び直す（再び拒否されたら同じ形でもう一度伝えて止まる）。対象リポの `.claude/settings.json` にその許可ルールが要る（README「各リポに置く中継スクリプト」）。
3. **runbook「修正側の手順」に合流する。** 最初のスレッド返信・push・ポークより前に、[runbook](../review-dialogue/runbook.md) の「修正側の手順」と[ラウンドの閉じ方](../review-dialogue/runbook.md#ラウンドの閉じ方両側共通)を読む。要点:
   - 返信の先頭に `[修正]` を付ける。
   - **修正側は resolve しない**（購読通知文の「resolve する」は、レビュー側のいる PR には当てはまらない）。
   - 返信と push のあとは、4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じてからターンを終える。
