# 0010: 利用側の CI は draft の PR では回さず、共有の検査で揃える

## 決めたこと

- **`dev-workflow` を使うリポの CI は、draft の PR では回さない。** `pull_request` の `types` は `ready_for_review` を含み `synchronize` を含まない形にし（例 `[opened, ready_for_review]`）、各ジョブの `if` で draft を除く。回し直すのは「draft に戻す → 再度 ready」だけ。このリポ自身も同じ形にする。
- **守らせ方は、利用側が既に CI で呼んでいる `check-agent-headings` に検査を足すこと。** `@main` で呼ばれているので、ここへのマージで全利用側リポに効く。外れたリポの CI は赤になる。意図して draft でも回すワークフローは `draft-ci-ignore` で外す。
- なぜか: 共有スキル（`ready_wait_merge.sh` の「ready 後の push では CI が再実行されない」前提、review-dialogue の「赤なら draft に戻して直す」往復）は、この形を前提にすでに書かれている。利用側ごとにトリガーが違うと、同じスキルがリポによって待ち続けたり、往復中の push のたびに CI を消費したりする。プラグインは利用側のワークフローを書き換えられないので、揃えるには検査で落とすしかない。

## 限界

- ジョブの `if` の判定は文字列で見る（`!github.event.pull_request.draft` などの書き方を含むか）。式を評価してはいない。
- `needs` でガード済みのジョブにぶら下がるジョブは、`always()` / `cancelled()` を使っていなければ draft で飛ぶものとみなす。
