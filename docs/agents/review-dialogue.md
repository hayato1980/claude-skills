# レビュー往復（review-dialogue）の設定

このリポは共有プラグインの配布元で、main へのマージは有効化している全プロジェクトに届く（`plugin.json` に `version` を書かないため、コミット単位で配られる）。

## オーナーマージの基準表

当たる PR は、レビュー側が `needs-owner-merge` を付けて ready 化し、CI を見届けて止まる（マージはオーナー）。当たらない PR は、CI が green ならレビュー側がマージする。

| 基準 | 当たる | 当たらない |
|---|---|---|
| 判断の新設・変更 | `docs/decisions/` に判断を足す。既存の判断の「決めたこと」を変える・範囲を広げる・取り消す | 誤字・リンク・言い回しの修正、索引（`docs/decisions/README.md`）の追従だけ |
| プラグイン・スキルの追加・削除、利用側との契約の変更 | `.claude-plugin/marketplace.json` にプラグインを足す・消す。`plugins/*/skills/` にスキルを丸ごと足す・消す。README の `docs/agents/*.md` の表にある契約の見出し・中身を変える（利用側の設定が壊れる） | 既存スキルの本文・手順の修正、スクリプトの不具合修正、テストの追加 |

## CI が走る条件

`.github/workflows/ci.yml` は `pull_request` の `opened` / `ready_for_review` と、main への push で走る。`test` ジョブは draft の PR では動かない（ジョブの `if` で除く）。

- **draft の PR では CI は走らない。** 往復中（draft）の push でも走らない（`synchronize` を持たない）。手元で `## push 前に流すコマンド` を流してから push する。
- **ready 化後の push でも再実行されない。** 回し直すには「draft に戻す → 再度 ready」。
- draft → ready の遷移で走る（`ready_for_review`）。`ready_wait_merge.sh` はこの run を待つ。最初から ready で開いた PR は `opened` で走る。
- 止めるジョブは `test` だけ（`docs/agents/pr-merge-gate.md`）。
- **main への push で、オーナーマージ待ちの PR（`needs-owner-merge` の ready）は、新しい main と合わせて `check_all.sh` を流し直す**（`.github/workflows/recheck-waiting-prs.yml`）。結果は PR の head の commit status `recheck-with-main` に出し、通らなければ PR にコメントする。マージは止めないので、オーナーは、この status が出ていれば緑になってからマージする（出ていなければ、ready 化のあと main は進んでいない。main への push の直後は、出るまで少しかかる）。fork の PR は流し直さず `error` にするので、手元で合わせて確かめてからマージする。一時的な失敗で赤や `error` が残ったら、最新の main の run だけを Re-run all jobs する（古い run は、古い main での結果で上書きする）。
- **ラベルを付けても CI は走り直さない。** `budget-raise` を使う PR は、下の「文脈サイズの予算」の順で進める。

## push 前に流すコマンド

`.github/workflows/ci.yml` の `test` ジョブと同じ 1 本を手元で流す（Python 3.13、`jq`・`shellcheck`・`pytest`・`pyyaml`・`ruff`（`ci.yml` と同じ版。`pip install ruff==0.16.9`）・`npx` が要る）。検査の一覧は `scripts/ci/check_all.sh` にだけある。1 つ失敗しても残りを流し、最後に失敗した検査の名前を出して非 0 で終わる。全部通れば、最後の行が「すべての検査に通りました」になる。合否は出力の末尾で分かるので、確かめるために流し直さない。

Bash ツールの `timeout` を 600000（600 秒）にして、前景で流す。全体は既定の 120 秒を超えることがあり、超えるとバックグラウンドへ回って結果を待ち直すことになる。`pytest-xdist` は `check_all.sh` が見つけて pytest を並列にするので、先に入れる（セッションの環境には入っていないことが多い）。

```bash
python -m pip install -q pytest-xdist
bash scripts/ci/check_all.sh
```

経緯の検査とテストの検査は `origin/main` との差分を見る（`CHECK_DIFF_BASE` で変える。旧名 `CHECK_HISTORY_BASE` も受ける）。判断の番号検査と予算の検査に PR 番号を渡すときは `CHECK_PR_NUMBER`。

## 文脈サイズの予算

`check_all.sh` の `context-budget` は、手順書と hook の差し込み文の合計サイズが `main` の `.github/context-budget.json` の「予算 + 許容幅」を超えると落ちる（→ [判断 0024](../decisions/0024-context-size-budget-is-checked-against-the-base-branch.md)）。超えたら、まず対象の文を減らす。main への push では `HEAD` の予算と比べるので、並行した PR の増加が積み重なって超えると main が赤になる。

⚠️ **ラベル `budget-raise` を付けるのはオーナー本人だけ。セッションは付けない**（付け外しもしない）。セッションはオーナーと同じアカウントで動くので、検査はセッションが付けたラベルを見分けられない。

予算を上げる順:

1. PR 本文に `budget-raise: +<バイト>` の行を 1 本だけ書き、同じ PR で `.github/context-budget.json` の `budget` を「`main` の値 + その量」にする（`tolerance` は変えない）。ラベルが有効になるまで `context-budget` は落ちる。落ちたのがこれだけなら、draft のまま push してよい。
2. draft のまま、オーナーにラベル `budget-raise` を頼む。付くと、ワークフロー `record-budget-raise` がその時点の量を PR のコメントに控える。
3. 控えのコメントが出てから `CHECK_PR_NUMBER=<番号> bash scripts/ci/check_all.sh` で確かめ、ready にする。ready の後にラベルが付いたら、draft に戻して再度 ready にする。

ラベルの後で量の行を変えると、ラベルは無効になる。元の量に戻すか、オーナーがラベルを付け直す。
