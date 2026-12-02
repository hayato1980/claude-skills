# 0011: 利用側の CI は draft の PR では回さず、共有の検査で揃える

## 決めたこと

- **`dev-workflow` を使うリポの CI は、draft の PR では回さない。** `pull_request` の `types` は `ready_for_review` を含み `synchronize` を含まない形にし（例 `[opened, ready_for_review]`）、各ジョブの `if` で draft を除く。回し直すのは「draft に戻す → 再度 ready」だけ。このリポ自身も同じ形にする。
- **守らせ方は、利用側が既に CI で呼んでいる `check-agent-headings` に検査を足すこと。** `@main` で呼ばれているので、ここへのマージで全利用側リポに効く。外れたリポの CI は赤になる。意図して draft でも回すワークフローは `draft-ci-ignore` で外す。
- なぜか: 共有スキル（`ready_wait_merge.sh` の「ready 後の push では CI が再実行されない」前提、review-dialogue の「赤なら draft に戻して直す」往復）は、この形を前提にすでに書かれている。利用側ごとにトリガーが違うと、同じスキルがリポによって待ち続けたり、往復中の push のたびに CI を消費したりする。プラグインは利用側のワークフローを書き換えられないので、揃えるには検査で落とすしかない。

## 限界

- **ジョブの `if` は、GitHub の式の小さな評価器で「draft の PR のとき」の値を出して判定する。** 分かっている値は `github.event_name` と `github.event.pull_request.draft`（= true）だけで、ほかの文脈（`github.ref`・`inputs`・`needs.*.outputs` など）は不明として扱う。**偽と決まらない式は落とす**（不明を通すと黙って draft で走る）。そのため、draft では実際に走らない式でも、ほかの文脈に頼っているだけで落ちることがある。直し方は、README の例の形（`github.event_name != 'pull_request' || !github.event.pull_request.draft`）を `&&` でつなぐこと。
- 依存先が draft で飛ぶジョブでは、`success()` / `failure()` を偽、`always()` を真として評価する（依存先が skipped なら `failure()` のジョブも skipped になることは実走で確かめた）。
- **見ていないもの:** `pull_request` / `pull_request_target` 以外のトリガー（ブランチ指定の無い `on: push` を併せ持つと、draft 中の push でも走る。ガードの `github.event_name != 'pull_request' || …` も push は素通しする）と、`synchronize` 以外の `types`（`labeled`・`edited`・`reopened` など、draft 中にも起きうるもの）。どちらも検査は通る。
