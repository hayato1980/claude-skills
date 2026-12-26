# 0008: 相手引きの規則はスクリプトの 1 か所だけ。中継が無ければ人へ渡し、文書の写しは残さない

> 相手を引くときの入力の取り方は [判断 0016](./0016-session-lookup-avoids-list-sessions.md)（`children=true` と `get_session`）と [判断 0018](./0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)（`call` 行で頼み、記録から読む）で変えた。規則を 1 か所に置くことは変わらない。
>
> 決めたことのうち prose に残すものを、「`call` 行を呼んで同じコマンドを再実行する手順」から、出力では決められない判断だけに狭めた。状態ごとの次の動きは出力が言う（[判断 0018](./0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md) 決めたこと 7）。狭めた後の版を正とする。
>
> 候補の絞り込みのうち「対象タグ無し」に、レビュー側の親の例外を足した（「決めたこと」の「レビュー側の親」の項）。
>
> その例外を、対象のタグを持つ修正側がいないときだけに狭めた（同じ項）。親が issue・PR のタグを持たないときも一覧のページを読むので、[判断 0016](./0016-session-lookup-avoids-list-sessions.md) の、一覧を読む場面も合わせた。狭めた後の版を正とする。

## 決めたこと

- **往復の「相手」を引く規則は `session_closeout counterpart` の 1 か所だけに置く。** 候補の絞り込み（アーカイブ済み・自分・対象タグ無し・別リポ）、向き（`--want reviewer|fixer`）、`get_session` での revision の確認、曖昧なときは 1 本を選ばず拒否、はここが持つ。対象ブランチは既定で `claude/issue-<番号>`、head がそれと違う PR は `--head` で渡す（`--issue` と併用できる）。自分の session id が決まらないときは、自分の除外が黙って無効になるので終了コード 1 で止める。結果は `found <id>` / `none` / `ambiguous <id>,…`。
- **レビュー側の親（`parent_session_id`。引数は `--parent`）は、issue・PR のタグが一つも無くても、対象のタグを持つ修正側がほかにいないときに限って、修正側と認める。** レビューはふつう修正側が dispatch するので、親であることがタグの代わりになる。手元で開いたセッションは、修正側でもタグを持たない。条件を付けるのは、レビューを dispatch しただけのセッション（例: 差し戻しの後にオーナーが手元から）も同じ形になり、親とタグの有無だけでは見分けられないから。
  - 親が対象のタグを持つ修正側なら、一覧のページを読まずに親を返す。
  - 親が issue・PR のタグを一つも持たないなら、ページを読む。対象のタグを持つ修正側が 1 件ならそれを、2 件以上なら `ambiguous` を返し、0 件のときだけ親を返す。
  - 免じるのは対象タグだけ。ほかの除外（アーカイブ済み・自分・別リポ）と、レビュー側でないことの確認は、親にも当てる。
  - 対象のタグが無く、別の issue・PR のタグを持つ親は、別の対象のセッションなので認めない。
  - 限界: 次の 2 つは取り違える。
    - 対象のタグを持つ修正側が一覧から引けないとき（いない、または対象リポを `add_repo` で後から足したセッションなので、別リポとして外れる）、レビューを dispatch しただけのタグの無い親を、修正側とする。
    - タグの無い親が本来の修正側でも、対象のタグを持つ別のセッション（未アーカイブで、レビュー側でないもの）が 1 件残っていれば、そちらを修正側とする。
- runbook・create-ccw-session・retro-closeout・`pr-review-dispatch` hook は「スクリプトを呼ぶ」ことと、出力では決められない判断だけを書く。規則も、状態ごとの次の動き（`call` 行を呼んで再実行する・`found` / `none` / `ambiguous` のそれぞれで何をする・人へ渡す）も写さない。次の動きは、スクリプトが出力の `次:` 行で言う（→ [0018](./0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md) 決めたこと 7）。prose に残る判断は、相手をスクリプトを通さず自分で決めない、`ambiguous` でも 1 本を選ばない、中継が無ければ相手を引けなかったと明示して人へ渡す、の類。判断は、出力の `次:` 行と言っていることが重なっても残してよい（写さないのは、出力を読めば分かる動きの説明のほう）。
- **中継（`scripts/ci/session_closeout.sh`）が無い・失敗したときは「相手を引けなかった」と明示して人へ渡す。** 古い prose の手順（`list_sessions` を `jq` で読む）は逃げ道として残さない。残すと規則が 2 か所になり、また割れる。
- review-dialogue を使うリポも、`scripts/ci/session_closeout.sh` の中継と許可ルール `Bash(scripts/ci/session_closeout.sh*)` が必須になる。
- `list_events` の保存ファイルを読む 1 行も `events` サブコマンドへ出し、fixture で呼んで確かめる。

## なぜか

同じ判定が 3 か所に prose としてあり、テストが無かった。直近の修正（#30 #31 #37 #40 #25）はすべてこの概念に当たっていた。#30（`list_sessions` の行に `session_context` が無く、修正側からだけ相手が 0 件に見えて往復が静かに止まる）は、実測の形の fixture があれば捕まる種類の誤りだった。

## 旧手順から狭めたもの

- `get_session` で読めた上で `sources` が無いセッションは、このリポのセッションと言えないので候補から外す（旧 runbook は「revision 未設定」として修正側に数えていた）。revision が未設定でもリポの source があれば、従来どおり修正側に数える。

## 変えないもの

- [0002](./0002-review-rounds-wake-the-counterpart-directly.md): tags と revision で引き、title では引かない（tags は、レビュー側の親の例外を除く）。
- [0004](./0004-merge-gate-calls-the-github-api-directly.md): `session_closeout` の読み取り経路。
