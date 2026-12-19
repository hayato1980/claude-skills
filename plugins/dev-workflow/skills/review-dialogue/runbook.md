# レビュー往復（修正側 ↔ レビュー側）

dispatch された `review-dialogue` セッションと、その PR を作ったセッションが、**PR 上のスレッドで合意に至るまで往復する**手順。**修正側とレビュー側の両方がこの 1 文書を読む**（作法が割れると往復が噛み合わないため、正準はここ 1 箇所に置く）。

判断の記録は [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)・[0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)・[0003](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0003-findings-land-through-a-wrapper-skill.md)、dispatch の手順は [`create-ccw-session`](../create-ccw-session/SKILL.md)。

**リポ固有の設定は、対象リポの `docs/agents/review-dialogue.md` が持つ**（オーナーマージの基準表・CI が走る条件・push 前に流すコマンド）。本文書はその見出しを実行時に読む。無い・見出しが欠けているときは、推測せず、該当の手順に進む前に止まってユーザーに聞く。

---

## 役割

**修正側**: その PR を作ったセッション。dispatch された `tdd` の子でも、このリポジトリで直接作業しているセッションでも、`diagnosing-bugs` の子でもよい。**役割はセッションの出自ではなく PR に対する立場に宿る。**

**レビュー側**: `review-dialogue` フローで dispatch された子（opus）。上流 `mattpocock-skills:code-review` を包み、指摘を本文書の作法で PR スレッドへ着地させる（→ [`SKILL.md`](./SKILL.md)）。

往復が始まる条件は **レビューが dispatch されたこと**であって、PR の作者が誰かではない。レビュー側は差分を読む前に作者を調べなくてよい。

---

## 全体の流れ

```
レビュー側  指摘をスレッドで投稿 → ラウンドを閉じる
                  ↓ ポークで起床（1〜2 分）
修正側      直して push、または反論 → スレッドに返信 → ラウンドを閉じる
            （CI 赤・コンフリクトは通知で自分で起きて直す。ただし PR が ready の間は push せず、draft に戻ってから。基盤の問題なら 1 回だけ回し直し、base 起因で main に修正が無ければ人へ）
                  ↓ ポークで起床（1〜2 分）
レビュー側  取り下げ or 維持を明示 → 納得したスレッドを resolve
                  ↓
            全件 resolved → ready_wait_merge.sh で CI 待ち → green ならマージ → 修正側をポーク → チェックインを消す（`roundtrip end`）→ 終了
                            （needs-owner-merge なら --no-merge で ready 化して CI を見届けて止める / CI 赤・コンフリクトなら draft に戻して往復へ。直すのは修正側）
            割れたまま 3 往復 → 決裂として人へ渡す → チェックインを消す（`roundtrip end`）→ 終了
            相手が来ない      → 打ち切りとして人へ渡す → チェックインを消す（`roundtrip end`）→ 終了
            表に無い中身の判断が要る → オーナー判断待ちとして人へ渡す → チェックインを消す（`roundtrip end`）→ 終了（判断後はレビューを dispatch し直す）
                  ↓ マージ後、ポーク（オーナーマージなら merged イベント）で起床
修正側      retro-closeout（retro → 承認表 → 着地 → レビュー側と自分をアーカイブ）
```

---

## ラウンドの閉じ方（両側共通）

**自分の番を終えるたびに、両側は 1〜3 を行い、修正側は 4 も行ってからターンを終える**（→ [判断 0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)、[判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）。

### 1. 相手を引く

**`<根>`** は、このスキルが読み込まれたときに示される base directory の `../..`（プラグインの根）を絶対パスにしたもの。中継はその版のスクリプトを呼ぶので、読み込んだスキル本文と呼ばれる本体の版が食い違わない（→ README「各リポに置く中継スクリプト」）。

**判定はスクリプトが持つ。** 候補の絞り込み・自分の除外・向き・曖昧なときの拒否は `scripts/ci/session_closeout.sh --plugin-root <根> counterpart` の 1 か所だけにあり（→ [判断 0008](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0008-counterpart-rule-lives-in-one-script.md)）、この文書にも他のスキルにも写さない。`call` 行を呼んで再実行する手順だけが prose に残る。

`counterpart` を実行し、出力の **`call` 行を全部呼び**、最後の **`rerun` 行の引数**を付けて**同じコマンドを再実行**する。判定（終了コード 0）が出るまで繰り返す（→ [判断 0018](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）。結果はスクリプトがセッションの記録（jsonl）の起点より後から読むので、結果を保存・書き写さない。自分の親・dispatch した子・`--since` もスクリプトが自分の `get_session` と `list_sessions(children=true)` から引く。

```bash
scripts/ci/session_closeout.sh --plugin-root <根> counterpart --want <reviewer|fixer> --issue <番号> [--head <PR の head ブランチ>] [--cursor <直前の rerun 行の値>]
```

`--want` は**探す側**: 自分がレビュー側なら `fixer`、修正側なら `reviewer`。対象ブランチは既定で `claude/issue-<番号>`。PR の head がそれと違うとき（オーナーの直接セッションが作った PR など）は `--head`。issue を持たない PR は `--issue` の代わりに `--pr <PR番号> --head <PR の head ブランチ>`。`bash` を前置せず単独で呼ぶ（許可ルールが固定パスを指すため）。自分の除外は環境変数 `CLAUDE_CODE_REMOTE_SESSION_ID` から行う（`cse_` / `session_` の違いも吸収する）。`list_sessions` の `limit` の正本は `bundles.py` の `LIST_SESSIONS_LIMIT`（`call` 行が出す値。根拠は下の「実測」表 10 番）。

標準出力の行頭の語は `call <tool> <json>` / `rerun --cursor <uuid>` / `found <id>` / `none` / `ambiguous <id>,<id>`。終了コードで次を決める。

- **2** → 呼び足しが要る。`call` 行を**その引数のまま全部**呼び（引数を書き換えない。別の引数の結果は数えられず、rc 1 になる）、最後の `rerun` 行の `--cursor <uuid>` を付けて同じコマンドを再実行する。ページが足りないときも、`get_session` が要るときも同じ。アーカイブ済みの行が末尾から 200 件続けば、スクリプトがそこで打ち切る（件数で数えるので、`limit` を変えても打ち切りは変わらない。実測 → #31、#98）。
- **1** → 呼び足しが失敗した・同じ呼び足しを 3 回頼んでも合う結果が無い・起点が記録に無い・引数が書き換えられた・入力の失敗。stderr の理由を読み、「相手を引けなかった」を明示して手順 3 へ進み、チェックインの中で人へ渡す。
- **0** → 標準出力の 1 行で決める。
  - `found <session_id>` → それが相手。手順 2 へ。
  - `none` → 相手が引けない（正常系。レビューがまだ dispatch されていない、修正側がオーナーの手元セッションで `issue-<番号>` タグを持たない）。手順 2 を飛ばして 3 へ進む。
  - `ambiguous <id>,<id>,…` → **どれも起こさない。** 同じ issue に押す子が 2 本走っている異常事態なので、ポークは撃たずに手順 3 へ進み、チェックインの中で人へ渡す。新しい順などで 1 本選んではいけない（間違った相手を起こしても手順上は成功に見える）。

上書き用の引数（`--since` は `--want reviewer` のときだけ、`--parent`、`--child`）と、記録を読めないとき（サブエージェントの中など）の予備（結果ファイルを渡す入口。`append-file` が出る）は、`counterpart --help` が正本で、ここには写さない。自分の記録を引けない修正側は、`--since` に対象の issue（または PR）の `created_at` を渡す。`gate` と `self-archive` も `counterpart` と同じく記録から直接読む。相手をスクリプトを通さず自分で決めない。

**中継（`scripts/ci/session_closeout.sh`）が無い、または失敗するときも、黙って次へ進まない。** 「相手を引けなかった」を明示して手順 3 へ進み、人へ渡す。古い手順（`list_sessions` を `jq` で読む）へ戻らない —— 規則が 2 箇所にあると割れる。中継は各リポに置く（→ [README](https://github.com/hayato1980/claude-skills/blob/main/README.md)「各リポに置く中継スクリプト」）。

**やってはいけないこと**（スクリプトの判定は、これらを避けるように作ってある。変えるときは判断 0002 / 0008 を読む）:

- **`revision` を引く条件にしない。** 行に `session_context` が無いまま revision を必須条件にすると、修正側からレビュー側が 0 件に見えてポークが空振りし、往復が静かに止まる（#30）。revision は `get_session` で補ってから役割を決める。
- **役割判定を `tags` のフロー語で行わない。** 第 3 タグとフロー語が同じ文字列になりうる。引く条件は `issue-<番号>`（または `pr-<PR番号>`）タグと revision。
- **`RUNNING` に絞らない。** 待っている相手は `SESSION_STATUS_IDLE` で、往復の待ち時間のほとんどはこの状態にある。外すのはアーカイブ済みだけ。
- **`title` で突き合わせない。** 実データの title には打ち間違いが現にある。
- `list_sessions` の **`tags` 引数**は OAuth caller 専用で、子セッションからはエラーになる。サーバー側で絞る手段は無い。

#### list_events の保存ファイルの読み方

他セッションの会話を読むときの `list_events` は、`kinds=["assistant","result"]` に絞っても上限を超えてファイルに落ちる。スクリプトが保存ファイルから JSON 行を取り出す（行番号に頼らない）。assistant のテキストが時系列に並び、`result`（ターンの終わり方）は `[result <subtype> is_error=<真偽>] <最終テキスト>` の 1 行で出る：

```bash
scripts/ci/session_closeout.sh --plugin-root <根> events <保存されたファイル>
```

結果がファイルに落ちずにそのまま返ってきたときは、その JSON を同じ条件で読めばよい。

### 2. 相手を起こす（ポーク）

**手順 1〜3 は `roundtrip close` が 1 回で出す。** 出力の `do` 行（書く・実行して終わり）を**その順に、引数のまま**呼ぶ。`call` 行（読む・結果を見て再実行）と `rerun` 行は手順 1 と同じ扱い。

```bash
scripts/ci/session_closeout.sh --plugin-root <根> roundtrip close --pr <PR 番号> --role <fixer|reviewer> [--issue <番号>] [--head <PR の head ブランチ>] [--cursor <直前の rerun 行の値>]
```

- `do delete_trigger …` は自分の古いチェックイン、`do create_trigger …` はポーク（名前・`run_once_at` は +2 分・`prompt` はスクリプトが決める）。`none` の行はポークが無いしるし（手順 1 の `none`）。`ambiguous` は終了コード 1 の `handoff` で、ポークも張り直しも出さない。人へ渡す。`--issue` と `--head` の扱いは `counterpart` と同じ（`--head` は `claude/issue-<番号>` を上書きし、issue が無い PR は `--head` だけを渡す）。
- **本文に指摘の要約を載せない。** 一次情報は PR にあり、載せるのは PR 番号だけ（情報源が 2 つになると、食い違ったときどちらが正か決まらない）。
- **`fire_trigger` は使わない。** 実測で相手に届かない（→ [環境の前提](#環境の前提実測状況)）。発火した Routine は自動で無効になるので後始末は要らない。
- `run_once_at` が拒否されたら、`close` を再実行する。名前の規則は `triggers.py` の 1 か所（`trigger-name` が出す）。

### 3. 自己チェックインを張り直す

`close` の最後の `do send_later …` が張り直しで、**常に 1/4（5 分）で張る**。相手が返したら 5 分に戻る規則が構造で保証される（段を上げるのは `wait` だけ）。`delete_trigger` が先なので、待っているチェックインは常に 1 本（消さないと起床が増え、残り回数も数えられない）。

- 間隔は **5 → 10 → 20 → 40 分の 4 回（計 75 分）**。ラダーは相手の沈黙が続いている間だけ進む。**相手が返してきたら段 1 に戻す** —— 打ち切りは[相手が来ないとき](#相手が来ないとき)の判定で、ラウンド数の上限ではない。相手が黙っている理由は時間とともに変わる（最初の数分は「まだ読んでいる」、30 分なら「テストが長い」か「消えた」）ので、一定間隔で突かない。
- 最後の行 `next-checkin <UTC 時刻>` を、そのターンの最後の要約（`post_turn_summary` の `status_detail`）に、待っている相手（ポーク済みかどうか）と書く。待つ側は `IDLE` でターンを終えるので、時刻が無いと「正常に待っている」と「止まっている」が外から区別できない。例: 「R2 の指摘待ち。ポーク済み。次のチェックイン 13:23 UTC」
- チェックインは**保証**であってポークの予備ではない。往復が人手なしで進むことを担保しているのはこちら（→ [判断 0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)）。
- 待つ側が見る残りのチェックインを消すのは `roundtrip end --pr <PR 番号> --role <…>`（出力の `do delete_trigger` を呼ぶ。`nothing` なら消すものが無い）。retro-closeout もこれを使う。

### 4. 購読してターンを終える

**修正側だけが行う。レビュー側は購読しない**（→ [判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）。

```
mcp__claude-code-remote__subscribe_pr_activity(owner, repo, pullNumber)
```

修正側は PR を作った時点でハーネスの自動購読が掛かっている。冪等なので毎ラウンド呼んでよい。修正側が購読を持つのは、CI 赤・コンフリクト・オーナーのマージ（merged イベント）で自分から起きるため。

起床を保証するのは[自己チェックイン](#3-自己チェックインを張り直す)で、購読ではない。レビュー側は人のコメントでは起きないので、次にポークかチェックインで起きたときに[レビュー側の手順 5](#5-修正側の返信に応える)で読む。

**レビュー側が実装と同一セッション（自己レビュー）の場合は、そもそも運用の外にある。** dispatch された子は自分で `/code-review` を回さないので、自己レビューは正規の経路では起きない。それでも実際に自己レビューで走った場合は、手順 1（相手を引く）・手順 2（ポーク）は空振りする（`issue-<番号>` タグを持つ自分以外の非アーカイブ行が存在しない＝0 行）。そのセッションは PR を作った修正側でもあるので、ハーネスの自動購読が残る。

---

## 相手が来ないとき

チェックインで起きたら、**`roundtrip wait --pr <PR 番号> --role <…>`** で次を決める（`call get_trigger …` は自分が張った最後のポークの結末。呼んで `rerun`）。出力の語で動く:

- `do …`（`create_trigger` / `send_later` / `send_message`）→ そのまま呼ぶ。配送された（`SUCCEEDED`。相手が動いたことまでは意味しない）なら次の段のチェックインだけ。`FAILED` が 1 回なら**ポークを撃ち直して**次の段。
- `give-up partner-gone`（`ended_reason: auto_disabled_session_gone` ＝ 相手セッションが消えている）→ **即「打ち切り」**。残りのチェックインは確実に空振りするので 75 分待たない。
- `give-up delivery-failed`（`FAILED` が 2 回続いた）/ `give-up exhausted`（4 回使い切った）/ `give-up unanswered`（未対応スレッドが残ったまま 4 回使い切り、確認にも答えが無い）→ **「打ち切り」**。修正側で未対応スレッドがある場合は `--role fixer --open-threads <数>` を付ける（レビュー側では付けない）（[6-1](#6-1-未対応の-thread-が残ったままチェックインを使い切ったらレビュー側に確かめる)）。

## レビュー側の手順

### 1. 差分を読んで指摘を作る

基準点は**毎回 merge-base**（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)）。「前回レビュー以降」は追わない。

Spec 軸では、PR 本文の「突き合わせ」表（修正側が `child-tdd-seam.md` の手順で載せる）を使う。上流への指示は [`SKILL.md`](./SKILL.md#3-上流-mattpocock-skillscode-review-を呼ぶ) 手順 3 の args が持つ。

### 2. 指摘を 1 件 1 スレッドで投稿する

```
gh api repos/{owner}/{repo}/pulls/<番号>/reviews --input review.json   # 行に紐づく指摘: event=COMMENT、comments[]（path・line・side・body）を並べて 1 回で投稿する
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments -f path=... -f subject_type=file -f commit_id=... -f body=...   # ファイル単位の指摘: 1 件ずつ
```

- **行に紐づく指摘**は `reviews` の `comments[]`（`subject_type=line` 相当）で 1 回にまとめ、**紐づかない指摘**は `pulls/<番号>/comments`（`subject_type=file`）で該当ファイルに寄せて 1 件ずつ投稿する。REST の `reviews` の `comments[]` は `subject_type` を持てない。
- **PR 本体コメントを指摘に使わない。** resolve できないので合意判定に載らない。本体コメントはサマリと決裂報告の専用。
- どのファイルにも寄せられない指摘は、差分レビューの出力として粒度が粗すぎる。ファイルを名指しできる形まで具体化する。
- `event` は **`COMMENT` のみ**。`APPROVE` / `REQUEST_CHANGES` は GitHub が自分の PR への承認・変更要求を拒否するため使えない（修正側・レビュー側・PR 作者はすべて同一アカウント）。

### 3. 本文の先頭に役割マーカーを置く

```
[レビュー] <指摘本文>
[レビュー] R2/3 <2 往復目の返信>
```

**これは飾りではない。** 修正側と GitHub 上で同一アカウントなので投稿者名で役割を区別できず、マーカーが無いとハーネスの「自分のコメントのエコーは無視してよい」ルールにより、**相手の発言を自分のエコーと誤認して往復が止まる**。

### 4. ラウンドを閉じる

→ [ラウンドの閉じ方](#ラウンドの閉じ方両側共通)

### 5. 修正側の返信に応える

**修正側から「まだ待つべきか」の `send_message` が来たとき**（[6-1](#6-1-未対応の-thread-が残ったままチェックインを使い切ったらレビュー側に確かめる)）は、ふだんのラウンドとは別に、`send_message` で「待て（いつまで）」か「打ち切ってよい」を返す。返したら、ラウンドの閉じ方（相手を引く → ポーク → 自己チェックイン）で閉じる。

修正側の返信には必ず**「取り下げ」か「維持」を明示**する。どちらか伝わらないと修正側が次の行動を決められない。

- **取り下げる**: 修正側が**事実**を示したとき（テストが通る出力、該当コードが存在しない、仕様書の該当箇所）。これは反論ではなく事実訂正なので、正しければ取り下げる。
- **維持する**: 反論が判断の相違にとどまるとき。維持されたら修正側は従う。

**起きたら、役割マーカーの無いコメント（人が書いたもの）も読む。** レビュー側は PR を購読しない（[ラウンドの閉じ方 4](#4-購読してターンを終える)）ので、人のコメントでは起きない。ポークかチェックインで起きたときに、前回起きてから増えたスレッドの返信と PR 本体コメントを見て、マーカーの無いものがあれば、修正側の返信と同じく応える。

`[レビュー] R2/3` の形で往復回数を本文に書いて残す。**カウントはスレッド単位**で、上限は 3 往復。1 つの論点が割れているだけで、合意済みの他の指摘まで止めない。

### 6. スレッドを resolve する

```
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/comments/<comment_id>/resolve   # 値は literal で書く。thread ごとに 1 回
```

thread と comment ID は `gh api repos/{owner}/{repo}/pulls/<番号>/ccr/review_threads` が返す（GraphQL は通らない）。**resolve はレビュー側の専権**（取り下げた指摘も含めて全件）。修正側は resolve しない —— 修正側が自分で閉じられると、レビュー側の確認を通らずに合意が成立してしまう。

### 7. 合意 —— マージまで進める

**全スレッドが resolved になったら合意。** ここと本手順 7 の以下（7-2a・「CI が赤だったとき」を含む）で言う「全スレッド」は、[7-1a](#7-1a-判断の新設変更の承認依頼を出す) の `[レビュー] 判断の変更の承認依頼` スレッドを**除く**。承認依頼はオーナー宛てで resolve されないので、数えると合意が二度と成立しない。合意したら、レビュー側が**マージまで**進める。**マージに進めるのはレビュー側だけ**で、修正側には持たせない（第三者性を保つため）。例外は**オーナーマージ対象**（`needs-owner-merge` ラベル）だけで、そちらは ready 化して CI を見届け、止める。

**ready 化の前に、PR 本文が最終の差分と一致しているかを見る。** 食い違っていれば、**指摘スレッドとして投稿**し（PR 本体コメントにしない。[手順 2](#2-指摘を-1-件-1-スレッドで投稿する)）、直るまで resolve しない。直す責任は修正側（[修正側の手順 9](#9-push-の前後に)）。投稿したら[ラウンドを閉じ](#ラウンドの閉じ方両側共通)、全スレッドが resolved になったら本手順 7 をやり直す（同じターンで `mergeable_state` の確認や ready 化に進まない）。この確認は 7-1 より前にあるので、`needs-owner-merge` の経路でも行う。

**ready 化の前に、コンフリクトが無いかを見る。** `gh api repos/{owner}/{repo}/pulls/<番号> --jq .mergeable_state` の値 が `dirty` なら ready にせず、draft のまま下の「CI が赤だったとき」と同じ手順で修正側へ返す（スレッドには「コンフリクト」と書く）。GitHub はコンフリクトを抱えた PR では `pull_request` 系の workflow を起動しないので、そのまま ready にすると `ready_wait_merge.sh` は check run を待ってタイムアウトするだけになる。`mergeable_state` は計算が遅れて `unknown` を返すことがあるので、そのときは数十秒おいて 1 回だけ取り直し、それでも `unknown` なら先へ進む（タイムアウト行で拾う）。

#### 7-1. オーナーマージ対象かを判定する

**マージに進む前に、毎回差分を見て判定する。** ラベルが既に付いていればそれに従う。付いていなくても、差分が対象リポの `docs/agents/review-dialogue.md` の `## オーナーマージの基準表` の**行に当たる**なら、**レビュー側が自分で `needs-owner-merge` を付けて**止まる。判定は**触ったファイルではなく、マージで本番の振る舞いや決定が変わるか**で行う。

- **付けるのは、基準表の当たった行と、差分の該当箇所を名指しできるときだけ。** 名指しできないなら付けない（「迷ったら付ける」はしない）。付けたら PR 本体に `[レビュー] needs-owner-merge を付けました: <該当した基準> / <差分の該当箇所>` と 1 行書く。
- **前例をたどって広げない。** 過去の PR に付いていたことは、この PR が表に当たる理由にならない。
- **基準表が無い・読めないときは、付けるかどうかを推測しない。** ユーザーに聞いて止まる。
- **当たった行が判断の新設・変更なら、[7-1a](#7-1a-判断の新設変更の承認依頼を出す) の承認依頼を出してから 7-2a へ進む。** 基準表の他の行は上の 1 行コメントだけでよい。
- **ラベルの付与に失敗したら**（リポジトリにラベルが未作成。CCW からは作れない）、PR 本体に `[レビュー] needs-owner-merge 該当（ラベル未作成のため付与できず）: <該当した基準>` と書き、**ラベルが付いているものとして 7-2a へ進む**。
- **表に無い「オーナーの判断待ち」はこのラベルに乗せない。** issue が「意図した変化はオーナー判断」としている差分、受け入れ条件の未達、証拠を省いた据え置きなど、**中身の判断**が要るものは、マージの承認ではないので [8](#8-決裂--打ち切り--人へ渡す) と同じ形で人へ渡す（PR 本体に `[レビュー] オーナー判断待ち` として何を判断してほしいかを書き、`ready-for-human` を付け、**draft のまま**、保留中のチェックインを消して終わる）。**このレビュー側はそこで終わり、判断を待たない。** オーナーは PR 上で判断を返し、`ready-for-human` を外して `/create-ccw-session #<番号> review-dialogue` で**レビューを dispatch し直す**（差分の基準点は毎回 merge-base なので、新しいレビュー側がそのまま続きを読める）。待つ側にチェックインを残さないのは、判断が数日かかることがあり、その間チェックインを張り続ける根拠が無いため。
- **ラベルは誰が付けてもよい**（起票側・修正側・レビュー側）が、どの役割でも同じ基準表で判定する。**外せるのはオーナーだけ**で、Claude はどの役割でも外さない。

#### 7-1a. 判断の新設・変更の承認依頼を出す

7-1 で当たった行が「判断の新設・変更」のとき、7-2a へ進む前に行う。1 行の PR 本体コメントだけでは、オーナーは何が変わったかを差分を開いて読み解くことになるため。

新設・変更した判断の記録 1 件ごとに、そのファイルへ `subject_type=file` のスレッドを立て（[手順 2](#2-指摘を-1-件-1-スレッドで投稿する)と同じ道具）、本文を次の形で書く。ビフォーは merge-base の版（`git show <merge-base>:<path>`）、アフターは PR の head の版から引用し、要約で済ませない。

```markdown
[レビュー] 判断の変更の承認依頼（オーナー宛て。修正側は返信しない）

**何を変えたか**: <判断の番号・題名と、新設 / 「決めたこと」の変更 / 範囲の拡大 / 取り消しのどれか>
**なぜ**: <PR・issue が挙げる理由を 1〜2 文>

**ビフォー**（merge-base の「決めたこと」。新設なら「該当する判断なし」と、いま差分が置き換える振る舞いを書く）
> <引用>

**アフター**（この PR の「決めたこと」）
> <引用>

**マージで変わる振る舞い**: <どのスキル・手順が、どう動くようになるか>

承認ならこの PR をマージしてください（マージが承認の記録になります）。差し戻すなら、PR を draft に戻し、このスレッドに理由を返信し、`/create-ccw-session #<番号> review-dialogue` でレビューを dispatch し直してください。
```

- **レビュー側は resolve しない。** オーナーの判断を待つもので、レビュー側の指摘ではない。合意の判定からも外す（→ [7](#7-合意--マージまで進める) 冒頭）。
- **立て直さない。** 本手順 7 をやり直して（CI 赤で往復に戻った後など）ここへ再び来たとき、同じ判断の記録への承認依頼が既にあり、引用した「決めたこと」が head で変わっていなければ、新しく立てない。変わっていれば、古いスレッドに `[レビュー] 中身が変わったので新しい承認依頼に差し替えます` と返信してから、新しく立てる。
- **差し戻しはオーナーが行う。** レビュー側は 7-2a の green でチェックインを消して（`roundtrip end`）終わり、修正側は承認依頼に返信しないので、差し戻しの返信を拾うセッションはいない。だからオーナー自身が、①PR を draft に戻し（修正側は ready の間は push しない）、②スレッドに理由を書き、③レビューを dispatch し直す。dispatch し直されたレビュー側は、承認依頼スレッドの差し戻し理由を読み、直すべきことを指摘スレッドとして立てて往復を始める（差分の基準点は毎回 merge-base なので、そのまま続きを読める）。
- **セッションの応答にも同じビフォーアフターを書く。** 書くのは 7-2a の `green-no-merge` で終わるときで、スレッドを立てた時点では終わらない。

#### 7-2a. オーナーマージ対象 —— ready 化し、CI を見届けて止める

```bash
scripts/ci/ready_wait_merge.sh --plugin-root <根> --no-merge <PR番号>   # Bash の run_in_background で起動する。先頭に bash を付けない
```

ready 化 → CI 完了待ち → green でも**マージせずに止める**（終了コード 0。最後の `result:` 行は `green-no-merge`）。マージはオーナーが行う。マージ＝オーナーの承認として残すための例外である。7-2b と同じスクリプトなので、手元ゲート・HEAD 一致の確認・前の周の check run を取り違えない仕組みも通る。**起動の形（単独・先頭に `bash` を付けない・バックグラウンド）は 7-2b、`result:` の語ごとの分岐は 7-2c の表と同じ**。ただし次の 3 点が違う。

- **`green-no-merge`**（`CI green。マージせずに止めます。`） → 保留中のチェックインを消して終わる（[`roundtrip end`](#3-自己チェックインを張り直す)）。マージはオーナーを待つ。[7-1a](#7-1a-判断の新設変更の承認依頼を出す) の承認依頼を出していれば、終わる前のセッションの応答にも同じビフォーアフターを書く。
- 7-2b の **`merged`（修正側への retro-closeout のポーク）と 7-2c の表の `merged-post-merge-red` / `merged-post-merge-unverified` の行、`merge-conflict` の行・`head-moved` の行は、`--no-merge` では起こらない**（マージを呼ばない）。それ以外の行（7-2c の `ci-red`・`timeout`・手元ゲート失敗・それ以外）は表どおり。赤なら**自分で draft に戻してから**往復に戻り、全スレッドが resolved になったら本手順 7 をやり直す。オーナーに赤い ready の PR を渡さない。
- **green の判定は、対象リポの `docs/agents/pr-merge-gate.md` の「CI で止めるジョブ」だけで行う。** 以前の 7-2a は PR の最新 head の check を全部見ていたので、止めるジョブ以外の check はこのスクリプトでは見ない。green で止めた後、オーナーがマージ前に他の check も見る。

#### 7-2b. それ以外 —— `ready_wait_merge.sh` でマージまで

```bash
scripts/ci/ready_wait_merge.sh --plugin-root <根> <PR番号>   # Bash の run_in_background で起動する。先頭に bash を付けない
```

ready 化 → CI 完了待ち → green ならマージ、を 1 本で行う（→ [`ready-merge`](../ready-merge/SKILL.md)。止めるジョブ名は対象リポの `docs/agents/pr-merge-gate.md`）。**上の形のまま（`<根>` は[上](#1-相手を引く)のとおり）、1 回の Bash 呼び出しで単独に叩く。`--plugin-root` は先頭に置く。** 先頭に `bash` を付けたり、`git checkout` / `git pull` と `&&` でつないだりしない。`.claude/settings.json` の許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` に一致するのはこの形だけで、外れると auto mode の分類器に回り、`[Merge Without Review]` として拒否されうる。`bash …*` の形の許可ルールは「ワイルドカード付きのインタプリタ」とみなされ、auto mode に入った時点で無効になる。ブランチの準備が要るなら、その前に別の呼び出しで済ませる。**CI 待ちは最大 40 分**で、Bash の前面実行の上限（10 分）を超えるので**必ずバックグラウンドで起動し、終了通知で起きる**。

結果は **stdout の最後の `^result: ` で始まる行**で分岐する（手元ゲートのコマンドが同じ形の行を出しうるので「最後の」。日本語の文言は人向けで、分岐の契約ではない）。終了コードは成功が 0、失敗は常に 1。

- **`merged`**（`PR #N をマージしました。`）: 修正側を[ポーク](#2-相手を起こすポーク)で起こし（`prompt`: 「PR #<PR 番号> がマージされた。dev-workflow の retro-closeout スキルを実行せよ。」）、チェックインを消して終わる（`roundtrip end`）。アーカイブはしない（→ [`retro-closeout`](../retro-closeout/SKILL.md)）。
- **それ以外**（`merged` 以外の語、`result:` の行が無い、ツール結果が権限判定の拒否）: 結果ごとの扱いは次の 7-2c にそろえてある。`<根>/scripts/runbook_section.py <base>/runbook.md "7-2c. 結果が merged 以外のとき —— 結果の対応表"` で引いて、その行に従う（`<根>` と `<base>` は[上](#1-相手を引く)のとおり）。

**チェックインはマージを確認してから消す。** ready にした直後に消すと、CI 待ちのスクリプトが終了通知を出さずに止まったとき、起きる手段が無くなる。

- **ready 化・マージに進めるのはレビュー側だけ。** 修正側はどちらも行わない。draft 状態がマージゲート（required status check を設定できないリポでは唯一のゲート）で、合意を判定した側だけがゲートを開けることで第三者性を保つ。
- **CI の緑は ready の条件にしない。** 対象リポの CI は ready 化（と opened）でしか回らない設定が多い（`docs/agents/review-dialogue.md` の `## CI が走る条件`）。**ready 後の push では再実行されない**ので、緑はマージの条件であって ready の条件ではない。`ready_wait_merge.sh` が ready 化のあとに待つ。

### 7-2c. 結果が merged 以外のとき —— 結果の対応表

7-2a・7-2b のスクリプトの結果が `merged` でないときだけ引く（独立の `###` 節なので、「7.」節を引いても入らない）。`merged` の扱いは 7-2b。

語彙: `merged` / `merged-post-merge-red` / `merged-post-merge-unverified` / `green-no-merge`（終了コード 0）、`ci-red` / `merge-conflict` / `head-moved` / `local-gate-failed` / `local-head-mismatch` / `local-dirty` / `no-ci-run` / `timeout` / `already-merged` / `pr-closed` / `pr-not-found` / `ready-failed` / `judge-error` / `skip-comment-failed` / `api-error` / `config-error` / `usage-error` / `internal-error`（終了コード 1）。時間は環境変数 `READY_MERGE_POLL_INTERVAL`（既定 30 秒）・`READY_MERGE_TIMEOUT`（既定 2400 秒）・`READY_MERGE_PRECHECK_DELAY`（既定 5 秒）で変えられる（テスト用）。

| `result:` の語（と補足の文言） | 意味 | やること |
|---|---|---|
| `merged-post-merge-red`（`マージ後の確認が失敗しました` が標準エラーに出ている。`PR #N をマージしました。` も出ており、終了コードは 0） | マージは完了しているが、マージ直後の main で高速テストが赤（別々に green だった PR の組み合わせ） | [7-2b の `merged`](#7-2b-それ以外--ready_wait_mergesh-でマージまで) と同じく修正側をポークして終わる。そのうえで、レビュー側が**落ちたコマンド・マージのコミット SHA・直前にマージされた PR（stderr の `直前のコミット:` の行。squash なら subject の `(#NN)`）を書いた issue を `gh api` で起票する**。PR はマージ済みなので往復には戻さない |
| `merged-post-merge-unverified`（`マージ後の確認を実行できませんでした` または `マージ後の確認の設定を読めませんでした` が標準エラーに出ている。`PR #N をマージしました。` も出ており、終了コードは 0） | マージは完了しているが、確認は**流れていない**（タイムアウト・SHA が応答に無い・コミットを取得できない・設定の書き損じ）。赤ではなく「確認できなかった」 | 上の `merged-post-merge-red` の行と同じく修正側をポークして終わる。そのうえで、レビュー側が stderr の文言（理由）とマージのコミット SHA を書いた issue を `gh api` で起票する。**題に「確認できなかった」と書き、赤の issue と区別する**（この赤が「どこにも記録されない」のを防ぐ #73 の目的に照らし、流せなかった事実も残す） |
| `green-no-merge`（`--no-merge` のときだけ。終了コード 0） | green で止めた | 保留中のチェックインを消す（`roundtrip end`。[7-2a](#7-2a-オーナーマージ対象--ready-化しci-を見届けて止める)） |
| `ci-red`（`CI red。マージしません。`） | ゲート失敗 | 下の「CI が赤だったとき」へ |
| `timeout`（`タイムアウトしました`） | 判定不能 | まず `mergeable_state` を見る。`dirty` なら（待っている間に main が動いて衝突した）コンフリクトとして下の「CI が赤だったとき」へ。そうでなければ **1 回だけ**再実行する。2 回続いたら PR 本体に `[レビュー] CI 判定不能` と書き、`ready-for-human` を付けて人へ渡す |
| `merge-conflict`（マージ時に `Pull Request is not mergeable`、HTTP `405`） | マージコンフリクト | 下の「CI が赤だったとき」と同じ手順で修正側へ返す（スレッドには「コンフリクト」と書く） |
| `usage-error` のうち、標準エラーが `未知のオプションです: '--plugin-root'` | リポの `scripts/ci/ready_wait_merge.sh`（中継）が古い（`--plugin-root` を知らない版） | 自分で直さず、「中継が古い。`plugins/dev-workflow/templates/ready_wait_merge.sh` で置き換えてください」と人へ渡す |
| `result:` で始まる行が stdout に無い（中継自体が落ちた、中継が無い、権限判定で拒否された、本体が旧版等） | 本体の結果語が出ていない。中継の古さ・欠落・起動の失敗のどれか | 標準エラーを PR 本体に `[レビュー]` で書き、`ready-for-human` を付けて人へ渡す。マージ済みかは判断せず、先に PR を取り直して `merged` を確かめる |
| `head-moved`（マージ時に HTTP `409`、`Head branch was modified`） | 合意した後に head が変わった（修正側の push など） | **PR を取り直し、head SHA を、スクリプトを起動した時点の head（＝全スレッドを resolve して ready 化したときの SHA。起動前に控えておく）と比べる。** 変わっていれば、増えたコミットは誰もレビューしていないので、**自分で draft に戻し**、増えた差分を読む。**問題があれば**スレッドを立てて往復に戻る（→ レビュー側の[手順 2](#2-指摘を-1-件-1-スレッドで投稿する) → [ラウンドを閉じる](#ラウンドの閉じ方両側共通)）。**問題が無ければ**本手順 7 をやり直す。人には渡さない。head が変わっていない 409 は、下の「それ以外」と同じく人へ渡す |
| `local-head-mismatch` / `local-dirty`（標準エラーに `ready にしません`） | 手元が PR の head と食い違う・未コミットの変更がある（**ready 化していない**。PR は draft のまま） | 手元を PR の head に揃え（`git fetch` して head のコミットに checkout、変更は退避）、**1 回だけ**同じ形で再実行する。2 回続いたら下の「それ以外」と同じく人へ渡す |
| `local-gate-failed`（標準エラーに `ready にしません`） | 手元ゲートのコマンドが落ちた（**ready 化していない**。PR は draft のまま） | draft のまま、下の「CI が赤だったとき」の 2・3 で修正側へ返す（落ちたコマンドを書く）。ready 化の前なので、1（draft に戻す操作）は要らない |
| `no-ci-run`（本体は PR が既に ready のときだけこの語を出す） | 既に ready だった PR の head に、ready 化の後の push で止めるジョブの run が無い（ready 化をした回では出ない） | 自分で draft に戻し（`ccr/convert_to_draft`）、本手順 7 をやり直す |
| `already-merged` | 起動前にマージ済み | PR を取り直して `merged` を確かめ、確かなら[7-2b の `merged`](#7-2b-それ以外--ready_wait_mergesh-でマージまで) と同じに扱う。マージされていなければ下の「それ以外」へ |
| `api-error` のうち、マージ時の `（HTTP 000）`（接続失敗・API 1 回の上限超過） | **マージ済みの可能性がある**（GitHub 側で完了しても応答が間に合わなかった） | 先に PR を取り直して `merged` を確かめる。マージ済みなら[7-2b の `merged`](#7-2b-それ以外--ready_wait_mergesh-でマージまで) と同じに扱う。未マージなら下の「それ以外」へ |
| それ以外の語（`api-error` `ready-failed` `pr-closed` `pr-not-found` `judge-error` `skip-comment-failed` `config-error` `usage-error`（上の `--plugin-root` の行を除く）`internal-error`） | スクリプトが途中で止まった | 内容を PR 本体に `[レビュー]` で書き、`ready-for-human` を付けて人へ渡す |
| ツール結果が `Permission for this action was denied by the Claude Code auto mode classifier` | **スクリプトは起動していない**（権限判定で拒否された。HTTP の 403 とは別物） | 単独呼び出しでなかったなら、単独にして **1 回だけ**やり直す。それでも拒否されたら、`ccr/convert_to_draft` や merge API での迂回はしない（同じ操作を別の道具で行うことになる）。PR 本体に `[レビュー] マージ手順が権限判定で拒否された` と拒否文の `Reason:` を書き、`ready-for-human` を付けて人へ渡す。PR は draft のまま、チェックインは消す（`roundtrip end`） |

**CI が赤だったとき（コンフリクトも同じ）:**

**直すのは修正側**（→ [修正側の手順 4](#4-ci-赤マージコンフリクトを自分で直す)）。レビュー側はゲートを閉じて知らせるだけ。

1. **レビュー側が自分で PR を draft に戻す**（`gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/convert_to_draft`）。CI 側に「失敗時に draft へ戻す」ジョブがあっても、トークンの権限不足で戻らないことがある。直っていれば二重に戻すことになるが無害。**draft に戻さないと、修正の push 後に再 ready 化しても CI が回らない**（push では再実行されず、draft → ready の遷移でしか走り直さない。対象リポの `docs/agents/review-dialogue.md`「CI が走る条件」）。
2. CI の失敗を**指摘として**投稿する —— 失敗が指すファイルに `subject_type=file` のスレッドを立て、落ちたジョブ名と失敗箇所を書く（コンフリクトなら衝突しているファイルに立てる）。修正側が先に起きて PR 本体に `[修正] CI 赤への対応` / `[修正] コンフリクト解消` を書いていても立てる（修正側はそのスレッドに対応済みの commit を返信する。往復は常にスレッドで閉じる）（→ [手順 2](#2-指摘を-1-件-1-スレッドで投稿する)）。指摘はスレッドとして存在することが条件なので、PR 本体コメントにはしない。
3. [ラウンドを閉じる](#ラウンドの閉じ方両側共通)。以降は通常の往復に戻り、全スレッドが resolved になったら本手順 7 をやり直す。修正側の返信が「基盤の問題（コードは直していない）」なら、それが妥当かをログで確かめて resolve し、**1 回だけ**本手順 7 をやり直す。同じ形で 2 回続いたら [8](#8-決裂--打ち切り--人へ渡す) と同じ形で人へ渡す。

### 8. 決裂 / 打ち切り —— 人へ渡す

終わり方は 3 つあり、**人が次に取る行動が違うので書き分ける**。

- **決裂**: 3 往復しても割れたままのスレッドが残った。**論点が対立している**ので、人は中身を裁定する。
- **打ち切り**: 相手が来ない（→ [相手が来ないとき](#相手が来ないとき)）。**対立ではなく往復が成立していない**ので、人は修正側が生きているかを見る。
- **オーナー判断待ち**: 7-1 の表に無い中身の判断（issue がオーナー判断とした golden の差分・受け入れ条件の未達など）が要る（→ [7-1](#7-1-オーナーマージ対象かを判定する)）。**対立でも不在でもない**ので、人は中身を判断し、レビューを dispatch し直す。サマリは `[レビュー] オーナー判断待ち` として**何を判断してほしいか**を書く。

どれも手順は同じ:

1. PR 本体にサマリを 1 本。**決裂**なら `[レビュー] 決裂` として**どのスレッドが何で割れているか**、**打ち切り**なら `[レビュー] 打ち切り` として**どのスレッドに応答が無いか**を書く
2. **打ち切りのときは、起床がどこで切れたかを 3 点とも書く** —— 相手を引けたか／ポークを張れたか／`last_run` が何だったか。これが無いと、人は「相手が死んでいる」のか「そもそも相手を引けていなかった」のか区別できない
3. PR に `ready-for-human` ラベル
4. **セッションの応答にも書いて終わる**（オーナーはセッションを開いて読む）
5. **PR は draft のまま**。ready にしない
6. **保留中のチェックインを消す**（合意側と同じ。`roundtrip end`）

---

## 修正側の手順

### hook が差し込む最低限

プラグインの hook が、PR を作る前（`tdd` などの発動時）と PR 作成直後に差し込む、runbook を読む前の安全網。読んでいなくても次は守る。

1. スレッドへの返信の先頭に役割マーカー `[修正]` を付ける。
2. 修正側はスレッドを resolve しない（購読通知文の「resolve する」は、レビュー側のいる PR には当てはまらない）。
3. 返信と push のあとは、ラウンドの閉じ方の 4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じてからターンを終える。
4. PR 本文を書く前に、対象 issue のコメントを全件読む。本文に「未確認」「要確認」と書く項目は、コメントに確認済みの記録（オーナーの確認など）が無いかを先に探し、あればそれに従って書く（#176 / PR #186 で、確認済みの項目を「未確認」と書いた）。
5. push するたびに（main の取り込みも含む）、PR 本文の各行が push 後の差分で言えるかを突き合わせ、食い違えば本文を直す。

自分で `/code-review` は回さない。

### 1. head が `claude/issue-<番号>` の PR を作ったら、まずレビューを自分で dispatch する

**head が `claude/issue-<番号>` の PR を作ったセッション**（`tdd` / `diagnosing-bugs` 等。`create-ccw-session` で dispatch された子は `outcome_branch` でこのブランチに push するので必ず該当する）は、draft PR を作成した直後に、自分自身で review-dialogue セッションを dispatch する（手順は [`create-ccw-session`](../create-ccw-session/child-review-dispatch.md)「PR 作成後の自動レビュー dispatch」。プラグインの hook が PR 作成直後にこれを思い出させる）。

**PR は bash の `gh api repos/<o>/<r>/pulls` で直接作る（Python などの heredoc の中から呼ばない）。** hook は PR 作成の呼び出しをコマンド行から読むので、heredoc の中の呼び出しは拾えず、この dispatch が差し込まれないまま止まる（理由は `scripts/pr_creation/detect.py` の docstring）。

**それ以外の修正側はこの手順を飛ばす** —— head が `claude/issue-<番号>` でないセッション（ふつうの直接作業）はレビューを自分で dispatch しない。線は prompt ではなく head ブランチで引く（`create_session` は `/` で始まる prompt を拒むので、prompt の文面は当てにならない）。レビューは引き続きオーナーが `/create-ccw-session #NNN review-dialogue` で別途 dispatch する。

### 2. PR を作ったら必ず自己チェックインを張る

**「レビューが dispatch されたら張る」はトリガーが存在しない条件だった。** dispatch するのは親セッションで、[dispatch したあと](../create-ccw-session/after-dispatch.md)が定めるとおり**親は dispatch した子の往復を監視しない**ので、修正側はレビューが dispatch されたことを自分では観測できない（手順 1 で自分がレビューを dispatch した場合も、レビュー側がいつ動き出すかは観測できない点は同じ）。

したがって、**PR を作ったら、レビューの有無によらず必ず**[ラウンドの閉じ方](#ラウンドの閉じ方両側共通)を実行してからターンを終える。まだレビュー側が居なければ「ラウンドの閉じ方」の手順 1（相手を引く）で相手を引けないので、ポークは飛ばして自己チェックインと購読だけ張る。

### 3. 指摘に応える

**自分の投稿の反響は、通知に載る中身だけで見分けて捨てる。** 自分の投稿は、購読の起床として 1 件ずつ返ってくる（1 ラウンドで十数件になる。→ #201）。次に当たる起床は反響なので、コメントを引き直して確かめず、新しい指摘には数えない。

- **スレッド返信・PR コメント**（`pull_request_review_comment.created` など）: 通知に載る本文の先頭が `[修正]`。投稿者と末尾の `Generated by Claude Code` の footer はレビュー側の投稿でも同じなので、見分けには使わない。
- **PR 本文の更新**（`pull_request.edited`）: 直前に自分が本文を PATCH している。

起床したら、まず未対応のスレッドを**毎回、全件引き直す**:

```
gh api repos/{owner}/{repo}/pulls/<番号>/ccr/review_threads
```

- **対象は `resolved=false` のスレッド全部。** 作成時刻（前回起きた時刻など）で絞らず、通知で受け取った分も全件の代わりにしない。チェックインの直前に付いたスレッドや、遅れて届いた通知の分は、時刻や通知で数えると取りこぼす（→ #104）。
- **`[レビュー] 判断の変更の承認依頼` で始まるスレッドは除いて数える。** オーナー宛てで resolve されず `resolved=false` のまま残るので、返信も修正もしない（→ レビュー側の [7-1a](#7-1a-判断の新設変更の承認依頼を出す)）。
- **末尾の発言が自分の `[修正]` のスレッドも除く。** 返信済みで、レビュー側の番。
- 本文は `comment_ids` の各 id を `gh api repos/{owner}/{repo}/pulls/comments/<id>` で引いて読む。

残ったスレッドを読み、**1 件ずつ**次のどちらかを行う。

- **直す**: 修正して push し、そのスレッドに `[修正] <何をどう直したか>` と返信する。どの指摘に対する修正かを辿れるようにするため、**必ずそのスレッドに返信する**（PR 本体コメントに書かない）。
- **反論する**: `[修正] <なぜこの指摘が当たらないか>` と返信する。**事実**（テストの出力、該当コードの不在、仕様書の該当箇所）を添えられるなら添える。事実を示せればレビュー側は取り下げる。

```
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments/<commentId>/replies -f body=...
```

`commentId` は**数値の comment ID**（`#discussion_r...` アンカーの番号）。resolve も同じ数値 ID で呼ぶ（`ccr/comments/{comment_id}/resolve`）。

push のたびに PR 本文を差分に合わせる（→ [手順 9](#9-push-の前後に)）。本文を直したら、確かめてからスレッドに返信する。

返信と push が済んだら、**閉じ忘れない**: [手順 5 ラウンドを閉じる](#5-ラウンドを閉じる)へ進む（相手を引く → ポーク → 自己チェックイン → 購読）。**修正側は resolve しない**（[手順 7](#7-やらないこと)）。

### 4. CI 赤・マージコンフリクトを自分で直す

**CI が赤になった、またはコンフリクトが出たら、修正側が自分で判断して直す。** レビュー側のスレッドを待たない —— PR activity の CI 失敗通知・コンフリクト通知で起きたら、その場で取りかかる。レビュー側は push しないので、待っても誰も直さない。**ただし PR が ready（draft でない）の間は push しない**（次の段落）。

**前提:** CI は push では再実行されず、draft → ready の遷移でしか走り直さないのが普通（対象リポの `docs/agents/review-dialogue.md`「CI が走る条件」）。ready 化はレビュー側だけが行う。ただし**赤のまま ready に残っていたら、修正側が draft に戻してよい**（`gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/convert_to_draft`。ゲートを閉じる方向の操作なので）。CI 側の「失敗時に draft へ戻す」ジョブは、トークンの権限不足で戻せないことがある。

**PR が ready（draft でない）の間は push しない。直すのは draft に戻ってから。** 修正側には、レビュー側がいまマージを試みているかが見えないので、見える状態（draft かどうか）で決める。ready の間に push すると head が変わり、レビュー側のマージが 409（`Head branch was modified`）で止まる。push で CI が走り直さないリポでは、取り込み後の head は CI も通っていない（走り直すリポでも、`ready_wait_merge.sh` が待っていた run とは別の head になる）。ready のままコンフリクトに気づいたら、直さずに待つ。**ただし、レビュー側が動いていない ready（7-2a の `--no-merge` で CI green のまま止まりオーナーのマージ待ち、など）なら待っても誰も動かない**。push せず、PR 本体に `[修正] コンフリクト（ready のため push せず）` と書き、`ready-for-human` を付けて人へ渡す。CI を待っている間に main が動いて衝突した場合は、マージ時の 405 でレビュー側が draft に戻してスレッドで返す（→ 7-2c の表）。上の「赤のまま ready に残っていたら draft に戻してよい」は、戻したあとなら push してよい、という意味でそのまま残る。

**CI が赤のとき:**

1. **ログを読む。** `gh api repos/{owner}/{repo}/commits/<head SHA>/check-runs` で失敗した check run を引き、`gh api repos/{owner}/{repo}/actions/jobs/<job_id>/logs` で失敗したジョブのログを読む（`<job_id>` は check run の `details_url` 末尾の数値）。落ちたステップと最初のエラー行を押さえる。推測で直さない。
2. **原因を 3 つに切り分ける。**

   | 区分 | 見分け方 | やること |
   |---|---|---|
   | この PR が原因 | PR ブランチの手元で同じコマンドを流すと再現する | 根本原因を直す |
   | base（main）が原因 | `git fetch origin main` した直後の `origin/main` の手元でも同じ失敗が出る（手元の `origin/main` は古いことがある）。差分が触っていないファイルで落ちている | fetch 後の `origin/main` に修正が入っていれば `git merge origin/main` で取り込む。無ければこの PR を広げず、CI 赤のスレッド（無ければ PR 本体）に失敗箇所・`origin/main` で再現する証拠（再現に使った `origin/main` のコミット SHA を添える。読み手が古さを確かめられるように）・提案パッチを書き、`ready-for-human` を付けて人へ渡す（回し直しても同じ赤になるだけなので、往復に戻さない） |
   | CI 基盤の問題 | ランナー起動前・checkout や依存導入の途中で落ちた、Actions の課金枠切れなど、テスト本体まで届いていない | コードは触らない。区分と根拠を書き、レビュー側に**1 回だけ**回し直してもらう |

   「flake」は原因ではない。テスト本体まで進んで落ちたなら、まずこの PR が原因として再現を試みる（`-n 0` や対象テスト単体でも流す）。
3. **直す。** テストを skip・xfail・削除して緑にしない。閾値を緩めたり、`# type: ignore` / `# noqa` で黙らせたりもしない。直す範囲は失敗に必要な分だけ。失敗を手元で再現し、直したあと同じコマンドが通ることを確かめる。

**コンフリクトのとき:**

1. `git fetch origin main && git merge origin/main` で取り込む。**rebase・amend・force-push はしない**（レビュー側が同じブランチを checkout していることがある）。
2. 両側の変更の意図を読み、両方を生かす形に解く。lockfile・生成物は手で直さず、生成手順で作り直す。
3. どちらを取っても片方の振る舞いが失われる衝突だけは、解かずに PR 本体へ `[修正] コンフリクト判断要` として両側の意図と選択肢を書き、`ready-for-human` を付けて人へ渡す。

**直したら（両方共通）:**

- push の前に、CI と同じコマンドを手元で全部流し、PR 本文を差分に合わせる（→ [手順 9](#9-push-の前後に)）。赤い push を 1 回すると往復が丸 1 周増える。
- レビュー側の CI 赤／コンフリクトのスレッドがあればそこへ `[修正] <区分>: <何をどう直したか（commit）>` と返信し、まだ無ければ PR 本体に `[修正] CI 赤への対応` / `[修正] コンフリクト解消` と書く。そのうえでラウンドを閉じる。
- レビュー側がいない PR（オーナーの直接セッションでレビューを dispatch していない）なら、セッションの応答でオーナーに「直して push した。CI を回し直すには draft → ready が要る」と伝える。修正側は ready にしない。
- CI を回すためだけの空 commit や、PR の close → reopen はしない。

### 5. ラウンドを閉じる

→ [ラウンドの閉じ方](#ラウンドの閉じ方両側共通)

**修正側の購読（[ラウンドの閉じ方 4](#4-購読してターンを終える)）を「飛ばしたら分かる」形にしていないのは意図的。** 修正側は PR 作成でハーネスの自動購読が発火するため、この手順で明示に呼ぶのを飛ばしても未購読のままにはならない。レビュー側はそもそも購読しない（→ [判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）。

### 6. チェックインを使い切っても thread が 0 なら人へ渡す

自己チェックインで起きるたびに PR の review thread 数を見る。**指摘スレッドが 1 件も無いまま、チェックインのラダーを 4 回（5 → 10 → 20 → 40 分）使い切って**起きたら、レビュー側が来ていない（dispatch 忘れ、または dispatch された子が動いていない）とみなし、レビュー側の[「決裂 / 打ち切り —— 人へ渡す」](#8-決裂--打ち切り--人へ渡す)と同じ形で人へ渡す（PR 本体に `[修正] 打ち切り` としてサマリ、`ready-for-human` ラベル、購読解除、保留中のチェックインを消す（`roundtrip end`））。レビュー側の「打ち切り」（[相手が来ないとき](#相手が来ないとき)、チェックインを使い切っても相手が来ない）と鏡像の判定なので、上限をレビュー側と同じ回数に揃える。3 回（5 → 10 → 20 ＝ 35 分）にしないのは、同じ理由でこの短さを退けているため（[判断 0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)） —— 修正側が待つ相手は起動・clone・上流 2 軸レビュー（sub-agent 2 本）まで走るレビュー側で、35 分は正常に働いている相手を切る長さになりえる。

### 6-1. 未対応の thread が残ったままチェックインを使い切ったら、レビュー側に確かめる

修正側は `roundtrip wait --pr <PR 番号> --role fixer --open-threads <未対応スレッド数>` で次を決める。規則はスクリプトが持つ。出力の語ごとの動き方:

- `do send_message …` と `do send_later …`（4/4）→ そのまま呼ぶ。レビュー側に「まだ待つべきか」を確かめ、最後の段をもう一度張る。黙って止まらない。
- `give-up unanswered`（確認のあとの 1 段でも進まない）→ 人へ渡す（6 と同じ形: PR 本体に `[修正] 打ち切り`、`ready-for-human`、購読解除、`roundtrip end`）。
- `give-up exhausted`（スレッド 0 件、または確認の宛先が分からない）→ 従来どおり人へ渡す。

レビュー側の返答（ピアメッセージ）が来たら、`wait` を呼ぶ前に返答に従う。「待つ」なら `roundtrip close --pr <PR 番号> --role fixer --no-poke` で段 1 から張り直す（ポークは「相手がラウンドを終えた」と告げる文面なので、返答への対応には使わない）。「打ち切ってよい」なら人へ渡す。

### 7. やらないこと

- **resolve しない。** スレッドを閉じるのはレビュー側。
- **ready にしない・マージしない。** draft を外すのもマージするのもレビュー側。
- **`needs-owner-merge` を外さない。** 付けるときはレビュー側と同じ基準表で判定する（→ [レビュー側の手順 7-1](#7-1-オーナーマージ対象かを判定する)）。外すのはオーナーだけ。
- **レビュー側が維持した指摘に食い下がらない。** 維持されたら従って直す。

### 8. マージされたら retro を回して締める

→ [`retro-closeout`](../retro-closeout/SKILL.md)

### 9. push の前後に

**往復中の push には CI が走らない**（対象リポの CI が ready 化でしか回らない場合）。手元で回してから push する。流すコマンドは対象リポの `docs/agents/review-dialogue.md` の `## push 前に流すコマンド`。無ければ、CI の設定ファイルから同じコマンドを拾って流す。

**push のたびに、PR 本文を push 後の差分に合わせる。** 突き合わせは push の前、直すのは push の直後。指摘への修正・CI 赤の修正・main の取り込みのどれでも、push は差分を広げうる。本文の各行（足した機能・触ったファイル・テスト件数・Test plan・「突き合わせ」表）を `git diff origin/main...HEAD` と突き合わせ、**本文の全行が、push 後の差分で言えること**になったら済み。食い違いは push の直後に `gh api -X PATCH repos/{owner}/{repo}/pulls/<番号> -f body=...` で直す。本文が古いまま残ると、レビュー側が ready 化の前の確認で指摘し、往復が 1 周増える（→ #203。レビュー側の[手順 7](#7-合意--マージまで進める)）。

**本文を直したら、スレッドに返信する前に、PATCH の応答の `.body`（または `gh api repos/{owner}/{repo}/pulls/<番号> --jq .body`）に直したはずの行が入っているのを確かめる。** PATCH は送られた本文をそのまま受け取るので、手元で組み立てた置換が空振りしても成功が返り、本文は変わらない（→ #110）。置換をスクリプトで組むなら、元の文言が見つからないときに非 0 で終わるようにする（`assert old in s`）。

---

## 使うツール

| やること | ツール |
|---|---|
| スレッドを作る | `gh api repos/{owner}/{repo}/pulls/<番号>/reviews`（行に紐づく指摘）／`pulls/<番号>/comments`（`subject_type=file`） |
| スレッド一覧と comment ID | `gh api repos/{owner}/{repo}/pulls/<番号>/ccr/review_threads` |
| スレッドに返信 | `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments/<comment_id>/replies`（**数値の comment ID**） |
| 解決 / 再オープン | `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/comments/<comment_id>/resolve`（再オープンは `.../unresolve`。**数値の comment ID**） |
| ready にする（オーナーマージ対象。CI を見届けて止める） | `scripts/ci/ready_wait_merge.sh --plugin-root <根> --no-merge <PR番号>`（バックグラウンド。先頭に `bash` を付けず単独で → 7-2a） |
| ready 化 → CI 待ち → マージ | `scripts/ci/ready_wait_merge.sh --plugin-root <根> <PR番号>`（バックグラウンド。先頭に `bash` を付けず単独で → 7-2b） |
| draft に戻す（CI 赤） | `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/convert_to_draft` |
| オーナーマージ対象の印 | `gh api repos/{owner}/{repo}/issues/<番号>/labels -f 'labels[]=needs-owner-merge'` でラベルを付ける |
| 購読 / 解除 | `subscribe_pr_activity` / `unsubscribe_pr_activity` |
| 相手を引く | `list_sessions`（`mine=true`）→ `scripts/ci/session_closeout.sh --plugin-root <根> counterpart`（手順 1） |
| 相手を起こす | `create_trigger`（`persistent_session_id` ＋ `run_once_at`） |
| 自己チェックイン | `send_later` ／ 消すのは `roundtrip end`（出力の `do delete_trigger`） |
| ポークの結末を見る | `roundtrip wait`（中で `get_trigger` の `last_run` / `ended_reason`） |

---

## 環境の前提（実測状況）

公開ドキュメントに記載が無く、実測でしか埋まらない点。**追加で分かったらこの節を書き換えること。**

出典は、この機構を使った往復の実測（日付つき）。

| # | 前提 | 状況 |
|---|---|---|
| 1 | `create_trigger(persistent_session_id, run_once_at)` は相手セッションに届くか | **届く。** `last_run: SUCCEEDED`、発火 `session_id` の suffix がバインド先と一致、相手が実際に行動した。**本番の往復でも届いた** —— レビュー側が R1 を投稿して張ったポークが 15:33:58 に発火し、修正側が起床した |
| 2 | `fire_trigger` による即時発火は届くか | **届かない。** 発火 `session_id` がバインド先と不一致、`last_run` は記録されず、5 分待っても相手は動かなかった |
| 3 | 起こされた相手は GitHub 操作の手段を保つか | **保つ。** ポークで起きた子が issue の読み取りに成功した（記録時は MCP ツール。`gh api` での再確認は未実測） |
| 4 | `run_once_at` はどこまで短く置けるか／実発火はいつか | **2 分後でも受理される**（`cron_expression` の「最短 1 時間」は掛からない）。**実発火の遅れは最大 60 秒、実測は 15〜59 秒**（n=5: 59 秒 ／ 15・16・29・53 秒）。**「約 60 秒」ではない** —— 中心値は 60 秒よりかなり小さい。実効遅延 ＝ 設定オフセット ＋ 最大 60 秒 |
| 5 | 同じ PR を 2 セッションが購読でき、**両方にイベントが配信される**か | **登録は両方通る。封筒の到達は両方向で確認した** —— 初回の往復では「修正側 → レビュー側」のみ、2 回目の往復では**逆向き（レビュー側 → 修正側）の封筒も届いた**。**封筒は idle のセッションを起こす**（#103。ポークもチェックインも混ざらず、GitHub の封筒だけでターンが始まった例が 24 ターン中 16 ターンある。直前のターンの終了から 47 秒後に届いた修正側の返信 1 件で起きた例もある）。それでも**起床はポークで持ち、この配信には依存しない**。レビュー側は購読しない（[ラウンドの閉じ方 4](#4-購読してターンを終える)） |
| 6 | dispatch された子が `subscribe_pr_activity` / `send_later` を持つか | **持つ**（`PushNotification` も） |
| 7 | 子に親と同じ PR 関連のハーネスルールが入るか | **入る**（`<wake reason="external-event">` 封筒、CI 赤時の扱い、自己チェックインの再武装まで同一） |
| 8 | リモートセッションの生存時間 | **未確定。** ただし**消えたことは検出できる** —— 相手にバインドした Routine が `ended_reason: auto_disabled_session_gone` を残す（実例あり）。なお `last_run: FAILED` 単独が何を意味するかは**未実測** |
| 9 | ハーネス直結の peer messaging（`ListAgents` / `SendMessage`）は兄弟セッションに届くか | **届かない。** 兄弟が 6 本 RUNNING でも `ListAgents` は 0 件を返す（CCW は 1 セッション 1 コンテナ） |
| 10 | `list_sessions` は何件まで一度に引けるか | **何件まで返るかは `limit` で決まらない。** 2026-12 の実測（調査 #122）: `limit=20` で 20 行（約 1.2 万字・6.5K トークン）、`limit=100` で **76 行**（約 4.5 万字・2.5 万トークン、`has_more` 真、うちアーカイブ済み 64）。1 行は約 550〜580 字で、**行に `session_context` / `external_metadata` / `usage` は無い**（`get_session` にだけ載る。`counterpart` は候補ごとに `get_session` の `call` 行を出す → [手順 1](#1-相手を引く)）。ツール結果の大きさの上限を超えた結果がファイルに保存されるかは**環境による**: 2026-10-18 は保存されたが、2026-12 の CCW セッションでは保存されず**画面（文脈）に返った**（#98）。文脈に入った分は以後の API 呼び出しのたびに読み直されるので、**最初は `limit=20` で取り、終了コード 2 のときだけ `after_id` で呼び足す**。相手はほぼ直近にいて、`--since` が打ち切る。保存されたか画面に返ったかは、`counterpart` が記録から読むので見分けなくてよい（[手順 1](#1-相手を引く)）。`session-closeout` の束ねは `limit=100` のまま（理由は同スキル）。**20 は issue の目安をそのまま採った値で、1 ページ目で `found` / `pass` に届く割合は実測していない**（dispatch の相手は直近にいるはず、という前提）。足りなければ呼び足すだけなので、実測で合わなければこの値を直す |
| 11 | レビュー側（CCW の子）から `ready_wait_merge.sh` でマージまで通るか（`GH_TOKEN` が届くか、agent proxy が REST の merge を通すか） | **通る（green 経路で n=1）。** `GH_TOKEN` / `GITHUB_TOKEN` は CCW セッションに届いている（2026-10-12 に確認）。ある PR で、レビュー側の子が全スレッド resolve 後に `ready_wait_merge.sh` を実行し、**ready 化は proxy が GraphQL を 403 で止めたため REST shim（`ccr/ready_for_review`）へフォールバックして成功、CI green を待って `PUT /pulls/{n}/merge` も proxy を通ってマージされた**（resolve 03:32:24 → ready 03:32:39 → merge 03:36:16 UTC）。**未実走**: GraphQL がそのまま通る経路、CI 赤でレビュー側が draft に戻す経路。**ただし起動そのものが止まることがある**: 別の PR ではレビュー側の子（auto mode）が `git checkout … && git pull … && bash scripts/ci/ready_wait_merge.sh 1503` を叩き、ツール権限判定で拒否された（transcript の `tool_result_meta` が `non_execution_kind: automode-blocked` / `reason_type: classifier` / `decision: reject`。スクリプト内の HTTP 403 ではない）。その後オーナーが `/ready-merge` と打つと、同じ素の Bash 呼び出しが分類器を通ってマージまで進んだ。分類器は、ユーザーが明示的に頼んだかどうかで判定を変える。そのため、通る回と止まる回があった。直接セッションでも、PR の無いブランチで引数なしに叩くだけで `[Merge Without Review]` として拒否されることを再現した（2026-10-13）。既存の `Bash(bash scripts/db/psql_ro.sh*)` に一致する単独呼び出しも `reason_type: classifier` になった。公式ドキュメントのとおり、`bash …*` の許可ルールは auto mode では無効になる。対策は、インタプリタを前置しない許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` を置き、手順 7-2b でスクリプトを直接・単独で叩くこと。`autoMode` の散文ルールはプロジェクトの settings からは読まれないので、この用途には使えない |
| 12 | `list_sessions(children=true)` は子を持つ親から何を返すか | **直接の子だけを返す。** 2026-12-09 の実測（#127、n=1）: 子を 1 つ持つ親セッションから `children=true, limit=20` で呼ぶと、**1 行・645 バイト**（封筒を除く `{"ccr":…}` の行）。アーカイブ済みの子も含まれた。子がさらに作ったセッション（孫。レビュー側と調査セッションの 2 つ）は含まれなかった。行の項目は `mine=true` と同じ（`id`・`title`・`session_status`・`created_at`・`tags`・`parent_session_id`・`status_bucket` など）で、**`session_context` / `external_metadata` / `usage` は無い**（`revision` が要るなら `get_session` を足す）。外側には **`has_more` が無く**、`first_id` / `last_id` は返った行の id と一致しなかった。**その 2 つは、直後に引いた `mine=true, limit=20` の 1 ページ目の `first_id` / `last_id` とまったく同じだった。** **2 回目の実測で、この推測は取り消した**: `children=true` は `mine=true` の 1 ページ目に入らない古い子も返した（サーバー側で子を引いている）。ただし外側に `has_more` が無く、どこまで遡るかの上限は分かっていない。**子が見つからない・空であることを「子は無い」の根拠にしない**（空のときは `mine=true` の一覧で判定する）。子の無いセッションからは `data` も `has_more` も無い約 100 字が返る（調査 #122）。`parse_page` は既定では `data` の無い結果を読めず、`counterpart --children` だけが `allow_missing_data` で空として読む（→ #128） |
| 13 | MCP の結果は、次の Bash より前に記録（jsonl）へ書かれているか | **書かれている（CCW、2026-12-08〜09、n≈6）。** 1 つの親セッションで `list_sessions(mine=true)` を呼んだ直後の Bash で `pull --tool list_sessions` を実行する流れを 6 回ほど行い、毎回、直前の呼び出しの結果を記録から取り出せた。`after_id` で呼び足した 2 ページ目も、続く Bash の `pull --last 2` で 2 ページとも取れた。取り出せなかった回は無い。呼び足しループ（[判断 0018](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）はこの前提に立つ。**並列（2026-12-16、#204、n=1）**: `get_session {}` と `list_sessions(children=true)` を 1 つのブロックで並列に呼び、続く Bash の `counterpart --cursor …` が両方の結果を記録から読み、依存する次の呼び足し（子の `get_session`）へ進んだ。n=1 なので、並列で取りこぼす回があれば `rerun` が 3 回で rc 1 になり人へ渡る（安全側）。**未確認**: サブエージェントの中、並列の呼び出しが 3 本以上のとき |
| 14 | PostToolUse hook で `list_sessions` の結果を絞れるか（本物の `claude-code-remote`） | **絞れる。** 2026-12-12 の実地確認（#129、Claude Code 2.1.346）: `updatedMCPToolOutput` で差し替えが効き、セッションに見える結果は残した項目だけになった。**記録（jsonl）に残るのは差し替えた後**（`title` なども残らない）。hook が受け取る `tool_response` は `[{"type":"text","text":"…"}]` の list で、`list_sessions` の text は `<other-session nonce=…>` の封筒に包まれている（`get_session` の text は封筒なし）。差し替え後も封筒は残す。絞った結果で `gate` が判定できた（`counterpart` は本物では未確認。#130 のテストで、絞った結果でも絞らない結果と同じ出力になることを確かめた）。残す項目の一覧は `results.py` の `SESSION_ROW_KEYS` の 1 か所（hook は絞るだけ。#130、判断 0016）。`title` は `--format json` の承認表が出すので残す。絞れない結果（`data` の無い・読めない）は変えずに通す |
| 15 | CCR の `send_message` は往復の相手（レビュー側）を起こすか | **起こした（n=1、2026-12-13）。** 修正側が `send_message`（`priority: next`）をレビュー側へ送ると、約 26 秒で相手が動き、各スレッドの確認を始めた。前提 9（ハーネス内 `SendMessage`・兄弟宛て）とは別の経路で、当時の 2 セッションが兄弟だったか親子だったかは記録に無い。送ったきっかけは**見かけの膠着**: 修正側が R1 の全スレッドに返信してからポークが実際に届くまでの約 2 分（観測。前提 4 ではオフセット 2 分＋最大 60 秒）、レビュー側はアイドルのまま「修正側の返信待ち」と要約し、双方が相手を待っているように見えたため、人が介入した。ポークは遅れて届くだけなので、この間に人が動く必要は無い。**`send_message` をポークの前段に採るかは決めていない**（#206） |

**`create_trigger` が出す MCP connector 警告は、既存セッションへの差し込みには当てはまらない。** 文面は「この Routine が fire する**セッション**が connector ツール無しで走る」だが、これは**新規セッションを作る発火**の話で、前提 3 のとおりポークで起きた相手は GitHub 操作の手段を保っている。

**封筒が idle のセッションを起こすことは、#103 で確かめた**（前提 5。それまでの往復のログでは、封筒の到達までしか切り分けられていなかった）。

**「往復が黙って死んだ」実例は観測されていない。** 初回の往復で人が介入したのは**チェックインが焚かれなかったから**ではなく、**60 分の粒度が往復のテンポ（1 ラウンド数分〜十数分）に対して遅すぎ、人間が先に気づいたから**である。機構は壊れておらず、粒度が間違っていた。

**「同一アカウントのエコーとして落とされた」という説明は成り立たない。** レビュー側は自分が投稿した直後、**自分自身の投稿のエコーを 8 件すべて wake として受け取っている**（購読開始 1 件・レビュー本体 1 件・指摘コメント 6 件）。封筒の段階での抑止は 1 件も掛かっておらず、落としたのはハーネスではなく本文の役割マーカーを読んだレビュー側の判断だった。

**ポークが届かなくなったら、チェックインが往復を運ぶ。** 遅くなるだけで人手には戻らない。逆に**チェックインまで焚かれなくなったら**、レビュー側を常駐させず往復のたびにオーナーが `review-dialogue` を再度 dispatch する逐次型に落とす。差分の基準点は毎回 merge-base なので、文脈を失っても読み直せる。
