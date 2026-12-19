# レビュー往復（修正側 ↔ レビュー側）

dispatch された `review-dialogue` セッションと、その PR を作ったセッションが、**PR 上のスレッドで合意に至るまで往復する**手順。**修正側とレビュー側の両方がこの 1 文書を読む**（作法が割れると往復が噛み合わないため）。

判断の記録は [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)・[0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)・[0003](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0003-findings-land-through-a-wrapper-skill.md)、dispatch の手順は [`create-ccw-session`](../create-ccw-session/SKILL.md)。

**リポ固有の設定は、対象リポの `docs/agents/review-dialogue.md` が持つ**（オーナーマージの基準表・CI が走る条件・push 前に流すコマンド）。該当の手順でその見出しを読む。無い・見出しが欠けているときは、推測せず、先へ進む前に止まってユーザーに聞く。

---

## 役割

**修正側**: その PR を作ったセッション（`tdd` の子・`diagnosing-bugs` の子・このリポジトリで直接作業しているセッションのどれでもよい）。**役割はセッションの出自ではなく PR に対する立場で決まる。**

**レビュー側**: `review-dialogue` フローで dispatch された子（opus）。上流 `mattpocock-skills:code-review` を包み、指摘を本文書の作法で PR スレッドへ着地させる（→ [`SKILL.md`](./SKILL.md)）。

往復が始まる条件は**レビューが dispatch されたこと**で、PR の作者が誰かは関係ない。

---

## 全体の流れ

```
レビュー側  指摘をスレッドで投稿 → ラウンドを閉じる
                  ↓ ポークで起床（1〜2 分）
修正側      直して push、または反論 → スレッドに返信 → ラウンドを閉じる
            （CI 赤・コンフリクトは通知で自分で起きて直す。ただし PR が ready の間は push せず、draft に戻ってから）
                  ↓ ポークで起床（1〜2 分）
レビュー側  取り下げ or 維持を明示 → 納得したスレッドを resolve
                  ↓
            全件 resolved → ready_wait_merge.sh で CI 待ち → green ならマージ → 修正側をポーク → チェックインを消す（`roundtrip end`）→ 終了
                            （needs-owner-merge なら --no-merge で ready 化して CI を見届けて止める / CI 赤・コンフリクトなら draft に戻して往復へ。直すのは修正側）
            割れたまま 3 往復 → 決裂として人へ渡す → `roundtrip end` → 終了
            相手が来ない      → 打ち切りとして人へ渡す → `roundtrip end` → 終了
            表に無い中身の判断が要る → オーナー判断待ちとして人へ渡す → `roundtrip end` → 終了（判断後はレビューを dispatch し直す）
                  ↓ マージ後、ポーク（オーナーマージなら merged イベント）で起床
修正側      retro-closeout（retro → 承認表 → 着地 → レビュー側と自分をアーカイブ）
```

---

## ラウンドの閉じ方（両側共通）

**自分の番を終えるたびに、次の手順を行ってからターンを終える。レビュー側は 1〜3 の 3 手、修正側は 1〜4 の 4 手**（→ [判断 0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)、[判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）。

### 1. 相手を引く

**`<根>`** は、このスキルが読み込まれたときに示される base directory の `../..`（プラグインの根）を絶対パスにしたもの（→ README「各リポに置く中継スクリプト」）。

判定（候補の絞り込み・自分の除外・向き・曖昧なときの拒否）はスクリプトが持つ。規則はこの文書に写さず、`counterpart --help` と出力が正本（→ [判断 0008](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0008-counterpart-rule-lives-in-one-script.md)）。**相手をスクリプトを通さず自分で決めない。**

```bash
scripts/ci/session_closeout.sh --plugin-root <根> counterpart --want <reviewer|fixer> --issue <番号> [--head <PR の head ブランチ>] [--cursor <直前の rerun 行の値>]
```

- `--want` は**探す側**: 自分がレビュー側なら `fixer`、修正側なら `reviewer`。
- 対象ブランチは既定で `claude/issue-<番号>`。head が違う PR は `--head`。issue を持たない PR は `--issue` の代わりに `--pr <PR番号> --head <head ブランチ>`。
- 自分の記録を引けない修正側は、`--since` に対象の issue（または PR）の `created_at` を渡す。
- `scripts/ci/` の中継は `bash` を前置せず単独で呼ぶ（許可ルールが固定パスを指すため）。

出力の行頭の語は `call <tool> <json>` / `rerun --cursor <uuid>` / `found <id>` / `none` / `ambiguous <id>,<id>`。終了コードで次を決める（→ [判断 0018](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）。

- **2** → 呼び足しが要る。`call` 行を**その引数のまま全部**呼び（書き換えると別の呼び出しの結果は数えられず rc 1 になる）、最後の `rerun` 行の `--cursor <uuid>` を付けて**同じコマンドを再実行**する。0 が出るまで繰り返す。結果はスクリプトが記録（jsonl）から読むので、保存・書き写しはしない。
- **1** → 呼び足しの失敗・同じ呼び足しを 3 回頼んでも合う結果が無い・起点が記録に無い・引数が書き換えられた・入力の失敗。stderr の理由を読み、「相手を引けなかった」を明示して手順 3 へ進み、チェックインの中で人へ渡す。
- **0** → 標準出力の 1 行で決める。
  - `found <session_id>` → それが相手。手順 2 へ。
  - `none` → 相手がいない（正常系。レビューがまだ dispatch されていない、など）。手順 2 を飛ばして 3 へ進む。
  - `ambiguous <id>,<id>,…` → **どれも起こさない。** 同じ issue に子が 2 本走っている異常なので、ポークは撃たずに手順 3 へ進み、チェックインの中で人へ渡す。1 本を選んではいけない。

中継（`scripts/ci/session_closeout.sh`）が無い・失敗するときも、黙って次へ進まない。「相手を引けなかった」を明示して手順 3 へ進み、人へ渡す。

#### list_events の保存ファイルの読み方

他セッションの会話を読む `list_events` は、`kinds=["assistant","result"]` に絞っても上限を超えるとファイルに落ちる。スクリプトが保存ファイルから JSON 行を取り出す。assistant のテキストが時系列に並び、`result` は `[result <subtype> is_error=<真偽>] <最終テキスト>` の 1 行で出る：

```bash
scripts/ci/session_closeout.sh --plugin-root <根> events <保存されたファイル>
```

結果がファイルに落ちずにそのまま返ってきたときは、その JSON を同じ条件で読む。

### 2. 相手を起こす（ポーク）

**手順 1〜3 は `roundtrip close` が 1 回で出す。** 出力の `do` 行（実行して終わり）を**その順に、引数のまま**呼ぶ。`call` 行と `rerun` 行は手順 1 と同じ扱い。

```bash
scripts/ci/session_closeout.sh --plugin-root <根> roundtrip close --pr <PR 番号> --role <fixer|reviewer> [--issue <番号>] [--head <PR の head ブランチ>] [--cursor <直前の rerun 行の値>]
```

- `do delete_trigger …` は自分の古いチェックイン、`do create_trigger …` はポーク。`none` の行はポークが無いしるし。`ambiguous` は終了コード 1 の `handoff` で、ポークも張り直しも出さない。人へ渡す。`--issue` / `--head` は `counterpart` と同じ。
- **ポークの本文に指摘の要約を載せない。** 一次情報は PR にあり、載せるのは PR 番号だけ（情報源が 2 つになると食い違う）。
- **`fire_trigger` は使わない。** 相手に届かない（→ [環境の前提](#環境の前提)）。
- `run_once_at` が拒否されたら、`close` を再実行する。

### 3. 自己チェックインを張り直す

`close` の最後の `do send_later …` が張り直しで、**常に段 1（5 分）で張る**。`delete_trigger` が先なので、待っているチェックインは常に 1 本。

- 間隔は**段 1〜4 = 5 → 10 → 20 → 40 分（計 75 分）**。段を上げるのは `wait` だけで、相手が返してきてラウンドを閉じれば段 1 に戻る（規則は `triggers.py` が正本）。
- 最後の行 `next-checkin <UTC 時刻>` を、そのターンの最後の要約（`post_turn_summary` の `status_detail`）に、待っている相手（ポーク済みかどうか）と書く。待つ側は `IDLE` でターンを終えるので、時刻が無いと「正常に待っている」と「止まっている」が外から区別できない。例: 「R2 の指摘待ち。ポーク済み。次のチェックイン 13:23 UTC」
- チェックインは往復が人手なしで進むことの**保証**で、ポークの予備ではない。
- 待つ側のチェックインを消すのは `roundtrip end --pr <PR 番号> --role <…>`（出力の `do delete_trigger` を呼ぶ。`nothing` なら消すものが無い）。

### 4. 購読してターンを終える

**修正側だけが行う。レビュー側は購読しない**（→ [判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）。

```
mcp__claude-code-remote__subscribe_pr_activity(owner, repo, pullNumber)
```

冪等なので毎ラウンド呼んでよい。修正側が購読を持つのは、CI 赤・コンフリクト・オーナーのマージ（merged イベント）で自分から起きるため。起床を保証するのは[自己チェックイン](#3-自己チェックインを張り直す)で、購読ではない。

---

## 相手が来ないとき

チェックインで起きたら、**`roundtrip wait --pr <PR 番号> --role <…>`** で次を決める（`call get_trigger …` は自分が張った最後のポークの結末。呼んで `rerun`）。出力の語で動く:

- `do …`（`create_trigger` / `send_later` / `send_message`）→ そのまま呼ぶ。配送された（`SUCCEEDED`。相手が動いたことまでは意味しない）なら次の段のチェックインだけ。`FAILED` が 1 回なら**ポークを撃ち直して**次の段。
- `give-up partner-gone`（相手セッションが消えている）→ **即「打ち切り」**。残りのチェックインは空振りする。
- `give-up delivery-failed`（`FAILED` が 2 回続いた）/ `give-up exhausted`（4 段使い切った）/ `give-up unanswered`（未対応スレッドが残ったまま 4 段使い切り、確認にも答えが無い）→ **「打ち切り」**。修正側で未対応スレッドがある場合は `--role fixer --open-threads <数>` を付ける（レビュー側では付けない。[6-1](#6-1-未対応の-thread-が残ったままチェックインを使い切ったらレビュー側に確かめる)）。

## レビュー側の手順

### 1. 差分を読んで指摘を作る

基準点は**毎回 merge-base**（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)）。「前回レビュー以降」は追わない。

Spec 軸では、PR 本文の「突き合わせ」表（修正側が `child-tdd-seam.md` の手順で載せる）を使う。上流への指示は [`SKILL.md`](./SKILL.md#3-上流-mattpocock-skillscode-review-を呼ぶ) 手順 3 の args が持つ。

### 2. 指摘を 1 件 1 スレッドで投稿する

```
gh api repos/{owner}/{repo}/pulls/<番号>/reviews --input review.json   # 行に紐づく指摘: event=COMMENT、comments[]（path・line・side・body）を並べて 1 回で投稿する
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments -f path=... -f subject_type=file -f commit_id=... -f body=...   # ファイル単位の指摘: 1 件ずつ
```

- 行に紐づく指摘は `reviews` の `comments[]` で 1 回にまとめる（`comments[]` は `subject_type` を持てない）。紐づかない指摘は `pulls/<番号>/comments`（`subject_type=file`）で該当ファイルに寄せて 1 件ずつ。ファイルを名指しできない指摘は、名指しできる形まで具体化する。
- **PR 本体コメントを指摘に使わない。** resolve できないので合意判定に載らない。本体コメントはサマリと決裂報告の専用。
- `event` は **`COMMENT` のみ**。`APPROVE` / `REQUEST_CHANGES` は、修正側・レビュー側・PR 作者が同一アカウントのため GitHub が拒否する。

### 3. 本文の先頭に役割マーカーを置く

```
[レビュー] <指摘本文>
[レビュー] R2/3 <2 往復目の返信>
```

同一アカウントなので投稿者名で役割を区別できない。マーカーが無いと、ハーネスの「自分のコメントのエコーは無視してよい」ルールで**相手の発言を自分のエコーと誤認して往復が止まる**。

### 4. ラウンドを閉じる

→ [ラウンドの閉じ方](#ラウンドの閉じ方両側共通)

### 5. 修正側の返信に応える

修正側から「まだ待つべきか」の `send_message` が来たとき（[6-1](#6-1-未対応の-thread-が残ったままチェックインを使い切ったらレビュー側に確かめる)）は、`send_message` で「待て（いつまで）」か「打ち切ってよい」を返してから、ラウンドを閉じる。

修正側の返信には必ず**「取り下げ」か「維持」を明示**する。

- **取り下げる**: 修正側が**事実**を示したとき（テストが通る出力、該当コードが存在しない、仕様書の該当箇所）。事実訂正なので、正しければ取り下げる。
- **維持する**: 反論が判断の相違にとどまるとき。維持されたら修正側は従う。

レビュー側は PR を購読しないので、人のコメントでは起きない。ポークかチェックインで起きたら、前回起きてから増えたスレッドの返信と PR 本体コメントを見て、**役割マーカーの無いコメント（人が書いたもの）も**修正側の返信と同じく応える。

`[レビュー] R2/3` の形で往復回数を本文に書く。**カウントはスレッド単位**で、上限は 3 往復。割れた論点だけを止め、合意済みの他の指摘は止めない。

### 6. スレッドを resolve する

```
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/comments/<comment_id>/resolve   # 値は literal で書く。thread ごとに 1 回
```

thread と comment ID は `gh api repos/{owner}/{repo}/pulls/<番号>/ccr/review_threads` が返す（GraphQL は通らない）。**resolve はレビュー側の専権**（取り下げた指摘も含めて全件）。修正側が自分で閉じると、レビュー側の確認を通らずに合意が成立してしまう。

### 7. 合意 —— マージまで進める

**全スレッドが resolved になったら合意。** ここと本手順 7 の以下で言う「全スレッド」は、[7-1a](#7-1a-判断の新設変更の承認依頼を出す) の `[レビュー] 判断の変更の承認依頼` スレッドを**除く**（オーナー宛てで resolve されない）。合意したら、レビュー側が**マージまで**進める。**マージに進めるのはレビュー側だけ**で、修正側には持たせない（第三者性を保つため）。例外は**オーナーマージ対象**（`needs-owner-merge` ラベル）で、ready 化して CI を見届け、止める。

**ready 化の前に、PR 本文が最終の差分と一致しているかを見る。** 食い違っていれば、**指摘スレッドとして投稿**し（[手順 2](#2-指摘を-1-件-1-スレッドで投稿する)）、直るまで resolve しない。直す責任は修正側（[修正側の手順 9](#9-push-の前後に)）。投稿したら[ラウンドを閉じ](#ラウンドの閉じ方両側共通)、全スレッドが resolved になったら本手順 7 をやり直す。この確認は `needs-owner-merge` の経路でも行う。

**ready 化の前に、コンフリクトが無いかを見る。** `gh api repos/{owner}/{repo}/pulls/<番号> --jq .mergeable_state` が `dirty` なら ready にせず、draft のまま下の「CI が赤だったとき」と同じ手順で修正側へ返す（スレッドには「コンフリクト」と書く）。コンフリクトを抱えた PR では workflow が起動せず、`ready_wait_merge.sh` が check run を待ってタイムアウトするだけになる。`unknown` のときは数十秒おいて 1 回だけ取り直し、それでも `unknown` なら先へ進む。

#### 7-1. オーナーマージ対象かを判定する

**マージに進む前に、毎回差分を見て判定する。** ラベルが既に付いていればそれに従う。付いていなくても、差分が対象リポの `docs/agents/review-dialogue.md` の `## オーナーマージの基準表` の**行に当たる**なら、**レビュー側が自分で `needs-owner-merge` を付けて**止まる。判定は触ったファイルではなく、**マージで本番の振る舞いや決定が変わるか**で行う。

- **付けるのは、基準表の当たった行と、差分の該当箇所を名指しできるときだけ。** 名指しできないなら付けない（「迷ったら付ける」はしない）。付けたら PR 本体に `[レビュー] needs-owner-merge を付けました: <該当した基準> / <差分の該当箇所>` と 1 行書く。過去の PR に付いていたことは理由にならない。
- **基準表が無い・読めないときは、推測せず、ユーザーに聞いて止まる。**
- **当たった行が判断の新設・変更なら、[7-1a](#7-1a-判断の新設変更の承認依頼を出す) の承認依頼を出してから 7-2a へ進む。** 基準表の他の行は上の 1 行コメントだけでよい。
- **ラベルの付与に失敗したら**（リポジトリにラベルが未作成。CCW からは作れない）、PR 本体に `[レビュー] needs-owner-merge 該当（ラベル未作成のため付与できず）: <該当した基準>` と書き、**ラベルが付いているものとして 7-2a へ進む**。
- **表に無い「オーナーの判断待ち」はこのラベルに乗せない。** issue が「意図した変化はオーナー判断」としている差分、受け入れ条件の未達、証拠を省いた据え置きなど、**中身の判断**が要るものは [8](#8-決裂--打ち切り--人へ渡す) の形で人へ渡す（PR 本体に `[レビュー] オーナー判断待ち` として何を判断してほしいかを書き、`ready-for-human` を付け、**draft のまま**、保留中のチェックインを消して終わる）。**判断は待たない。** オーナーは PR 上で判断を返し、`ready-for-human` を外して `/create-ccw-session #<番号> review-dialogue` でレビューを dispatch し直す。
- **ラベルは誰が付けてもよい**が、どの役割でも同じ基準表で判定する。**外せるのはオーナーだけ**で、Claude はどの役割でも外さない。

#### 7-1a. 判断の新設・変更の承認依頼を出す

7-1 で当たった行が「判断の新設・変更」のとき、7-2a へ進む前に行う。オーナーが差分を読み解かずに何が変わったかを判断できるようにするため。

新設・変更した判断の記録 1 件ごとに、そのファイルへ `subject_type=file` のスレッドを立て（[手順 2](#2-指摘を-1-件-1-スレッドで投稿する)）、本文を次の形で書く。ビフォーは `git show <merge-base>:<path>`、アフターは PR の head の版から引用し、要約で済ませない。

```markdown
[レビュー] 判断の変更の承認依頼（オーナー宛て。修正側は返信しない）

**何を変えたか**: <判断の番号・題名と、新設 / 「決めたこと」の変更 / 範囲の拡大 / 取り消しのどれか>
**なぜ**: <PR・issue が挙げる理由を 1〜2 文>

**ビフォー**（merge-base の「決めたこと」。新設なら「該当する判断なし」と、差分が置き換える振る舞い）
> <引用>

**アフター**（この PR の「決めたこと」）
> <引用>

**マージで変わる振る舞い**: <どのスキル・手順が、どう動くようになるか>

承認ならこの PR をマージしてください。差し戻すなら、PR を draft に戻し、このスレッドに理由を返信し、`/create-ccw-session #<番号> review-dialogue` でレビューを dispatch し直してください。
```

- **レビュー側は resolve しない。** オーナーの判断を待つもので、合意の判定からも外す。
- **立て直さない。** 本手順 7 をやり直して再びここへ来たとき、同じ判断の承認依頼が既にあり、引用した「決めたこと」が head で変わっていなければ新しく立てない。変わっていれば、古いスレッドに `[レビュー] 中身が変わったので新しい承認依頼に差し替えます` と返信してから立てる。
- **差し戻しはオーナーが行う**（draft に戻す → スレッドに理由 → レビューを dispatch し直す）。レビュー側は 7-2a で終わっていて、修正側は返信しないので、拾うセッションはいない。dispatch し直されたレビュー側は、スレッドの差し戻し理由を読み、直すべきことを指摘スレッドとして立てて往復を始める。
- 7-2a の `green-no-merge` で終わるときは、**セッションの応答にも同じビフォーアフターを書く。**

#### 7-2a. オーナーマージ対象 —— ready 化し、CI を見届けて止める

```bash
scripts/ci/ready_wait_merge.sh --plugin-root <根> --no-merge <PR番号>   # Bash の run_in_background で起動する。先頭に bash を付けない
```

ready 化 → CI 完了待ち → green でも**マージせずに止める**（終了コード 0。最後の `result:` 行は `green-no-merge`）。マージはオーナーが行う（マージ＝オーナーの承認の記録）。起動の形は 7-2b、`result:` の語ごとの分岐は 7-2c の表と同じ。違いは次の 3 点。

- **`green-no-merge`**（`CI green。マージせずに止めます。`） → 保留中のチェックインを消して終わる（[`roundtrip end`](#3-自己チェックインを張り直す)）。マージはオーナーを待つ。[7-1a](#7-1a-判断の新設変更の承認依頼を出す) の承認依頼を出していれば、終わる前のセッションの応答にも同じビフォーアフターを書く。
- 7-2b の **`merged`（修正側への retro-closeout のポーク）と 7-2c の表の `merged-post-merge-red` / `merged-post-merge-unverified` の行、`merge-conflict` の行・`head-moved` の行・`merge-unconfirmed` の行は、`--no-merge` では起こらない**（マージを呼ばない）。それ以外の行（7-2c の `ci-red`・`timeout`・手元ゲート失敗・それ以外）は表どおり。赤なら**自分で draft に戻してから**往復に戻り、全スレッドが resolved になったら本手順 7 をやり直す。オーナーに赤い ready の PR を渡さない。
- **green の判定は、対象リポの `docs/agents/pr-merge-gate.md` の「CI で止めるジョブ」だけで行う。** 止めるジョブ以外の check はこのスクリプトでは見ない。green で止めた後、オーナーがマージ前に他の check も見る。

#### 7-2b. それ以外 —— `ready_wait_merge.sh` でマージまで

```bash
scripts/ci/ready_wait_merge.sh --plugin-root <根> <PR番号>   # Bash の run_in_background で起動する。先頭に bash を付けない
```

ready 化 → CI 完了待ち → green ならマージ、を 1 本で行う（→ [`ready-merge`](../ready-merge/SKILL.md)）。

**起動の形（7-2a も同じ）:** 上の形のまま、1 回の Bash 呼び出しで**単独**に叩く。`--plugin-root` は先頭に置く。先頭に `bash` を付けたり、`git checkout` / `git pull` と `&&` でつないだりしない。許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` に一致するのはこの形だけで、外れると auto mode の分類器が `[Merge Without Review]` として拒否しうる。ブランチの準備は別の呼び出しで先に済ませる。**CI 待ちは最大 40 分**で Bash の前面実行の上限（10 分）を超えるので、**必ずバックグラウンドで起動し、終了通知で起きる**。

結果は **stdout の最後の `^result: ` で始まる行**で分岐する（手元ゲートのコマンドが同じ形の行を出しうるので「最後の」。日本語の文言は人向けで、分岐の契約ではない）。終了コードは成功が 0、失敗は常に 1。

- **`merged`**（`PR #N をマージしました。`）: 修正側を[ポーク](#2-相手を起こすポーク)で起こし（`prompt`: 「PR #<PR 番号> がマージされた。dev-workflow の retro-closeout スキルを実行せよ。」）、チェックインを消して終わる（`roundtrip end`）。アーカイブはしない（→ [`retro-closeout`](../retro-closeout/SKILL.md)）。
- **それ以外**（`merged` 以外の語、`result:` の行が無い、ツール結果が権限判定の拒否）: `<根>/scripts/runbook_section.py <base>/runbook.md "7-2c. 結果が merged 以外のとき —— 結果の対応表"` で引いて、その行に従う（`<base>` はこのスキルの base directory）。

**チェックインはマージを確認してから消す。** ready にした直後に消すと、スクリプトが終了通知を出さずに止まったとき起きる手段が無くなる。

- **ready 化・マージに進めるのはレビュー側だけ。** draft の間はマージに進めず、合意を判定した側だけが ready 化で先へ進める。
- **CI の緑は ready の条件にしない。** 対象リポの CI は ready 化でしか回らない設定が多く（`docs/agents/review-dialogue.md` の `## CI が走る条件`）、ready 後の push では再実行されない。緑はマージの条件で、`ready_wait_merge.sh` が ready 化のあとに待つ。

### 7-2c. 結果が merged 以外のとき —— 結果の対応表

7-2a・7-2b のスクリプトの結果が `merged` でないときだけ引く。`merged` の扱いは 7-2b。

語彙: `merged` / `merged-post-merge-red` / `merged-post-merge-unverified` / `green-no-merge`（終了コード 0）、`ci-red` / `merge-conflict` / `head-moved` / `local-gate-failed` / `local-head-mismatch` / `local-dirty` / `no-ci-run` / `timeout` / `already-merged` / `pr-closed` / `pr-not-found` / `ready-failed` / `judge-error` / `skip-comment-failed` / `api-error` / `merge-unconfirmed` / `config-error` / `usage-error` / `stale-relay` / `internal-error`（終了コード 1）。時間は環境変数 `READY_MERGE_POLL_INTERVAL`（既定 30 秒）・`READY_MERGE_TIMEOUT`（既定 2400 秒）・`READY_MERGE_PRECHECK_DELAY`（既定 5 秒）で変えられる（テスト用）。

| `result:` の語（と補足の文言） | 意味 | やること |
|---|---|---|
| `merged-post-merge-red`（`マージ後の確認が失敗しました` が標準エラー。`PR #N をマージしました。` も出ており、終了コード 0） | マージは完了。直後の main で高速テストが赤 | [7-2b の `merged`](#7-2b-それ以外--ready_wait_mergesh-でマージまで) と同じく修正側をポークして終わる。そのうえで、落ちたコマンド・マージのコミット SHA・直前にマージされた PR（stderr の `直前のコミット:` の行。squash なら subject の `(#NN)`）を書いた issue を `gh api` で起票する。往復には戻さない |
| `merged-post-merge-unverified`（`マージ後の確認を実行できませんでした` / `マージ後の確認の設定を読めませんでした` が標準エラー。終了コード 0） | マージは完了。確認が**流れていない**（赤ではない） | 上の行と同じく修正側をポークして終わる。stderr の文言（理由）とマージの SHA を書いた issue を起票する。**題に「確認できなかった」と書き、赤の issue と区別する** |
| `green-no-merge`（`--no-merge` のときだけ。終了コード 0） | green で止めた | 保留中のチェックインを消す（`roundtrip end`） |
| `ci-red`（`CI red。マージしません。`） | ゲート失敗 | 下の「CI が赤だったとき」へ |
| `timeout`（`タイムアウトしました`） | 判定不能 | まず `mergeable_state` を見る。`dirty` ならコンフリクトとして下の「CI が赤だったとき」へ。そうでなければ **1 回だけ**再実行する。2 回続いたら PR 本体に `[レビュー] CI 判定不能` と書き、`ready-for-human` を付けて人へ渡す |
| `merge-conflict`（マージ時に `Pull Request is not mergeable`、HTTP `405`） | マージコンフリクト | 下の「CI が赤だったとき」と同じ手順で修正側へ返す（スレッドには「コンフリクト」と書く） |
| `stale-relay` | リポの `scripts/ci/ready_wait_merge.sh`（中継）が古い（`--plugin-root` を知らない版） | 自分で直さず、「中継が古い。`plugins/dev-workflow/templates/ready_wait_merge.sh` で置き換えてください」と人へ渡す |
| `result:` で始まる行が stdout に無い（中継自体が落ちた、中継が無い、権限判定で拒否された、本体が旧版等） | 本体の結果語が出ていない。中継の古さ・欠落・起動の失敗のどれか | 標準エラーを PR 本体に `[レビュー]` で書き、`ready-for-human` を付けて人へ渡す。マージ済みかは判断せず、先に PR を取り直して `merged` を確かめる |
| `head-moved`（マージ時に HTTP `409`、`Head branch was modified`） | 合意した後に head が変わった（修正側の push など） | **PR を取り直し、head SHA を、スクリプトを起動した時点の head（＝全スレッドを resolve して ready 化したときの SHA。起動前に控えておく）と比べる。** 変わっていれば、増えたコミットは誰もレビューしていないので、**自分で draft に戻し**、増えた差分を読む。**問題があれば**スレッドを立てて往復に戻る（→ レビュー側の[手順 2](#2-指摘を-1-件-1-スレッドで投稿する) → [ラウンドを閉じる](#ラウンドの閉じ方両側共通)）。**問題が無ければ**本手順 7 をやり直す。人には渡さない。head が変わっていない 409 は、下の「それ以外」と同じく人へ渡す |
| `local-head-mismatch` / `local-dirty`（標準エラーに `ready にしません`） | 手元が PR の head と食い違う・未コミットの変更がある（**ready 化していない**。PR は draft のまま） | 手元を PR の head に揃え（`git fetch` して head のコミットに checkout、変更は退避）、**1 回だけ**同じ形で再実行する。2 回続いたら下の「それ以外」と同じく人へ渡す |
| `local-gate-failed`（標準エラーに `ready にしません`） | 手元ゲートのコマンドが落ちた（**ready 化していない**。PR は draft のまま） | draft のまま、下の「CI が赤だったとき」の 2・3 で修正側へ返す（落ちたコマンドを書く）。ready 化の前なので、1（draft に戻す操作）は要らない |
| `no-ci-run`（本体は PR が既に ready のときだけこの語を出す） | 既に ready だった PR の head に、ready 化の後の push で止めるジョブの run が無い（ready 化をした回では出ない） | 自分で draft に戻し（`ccr/convert_to_draft`）、本手順 7 をやり直す |
| `already-merged` | 起動前にマージ済み | PR を取り直して `merged` を確かめ、確かなら[7-2b の `merged`](#7-2b-それ以外--ready_wait_mergesh-でマージまで) と同じに扱う。マージされていなければ下の「それ以外」へ |
| `merge-unconfirmed` | **マージ済みの可能性がある**（マージの PUT が接続失敗・API 1 回の上限超過で、GitHub 側で完了しても応答が間に合わなかった） | 先に PR を取り直して `merged` を確かめる。マージ済みなら[7-2b の `merged`](#7-2b-それ以外--ready_wait_mergesh-でマージまで) と同じに扱う。未マージなら下の「それ以外」へ |
| それ以外の語（`api-error` `ready-failed` `pr-closed` `pr-not-found` `judge-error` `skip-comment-failed` `config-error` `usage-error` `internal-error`） | スクリプトが途中で止まった | 内容を PR 本体に `[レビュー]` で書き、`ready-for-human` を付けて人へ渡す |
| ツール結果が `Permission for this action was denied by the Claude Code auto mode classifier` | **スクリプトは起動していない**（権限判定で拒否された。HTTP の 403 とは別物） | 単独呼び出しでなかったなら、単独にして **1 回だけ**やり直す。それでも拒否されたら、`ccr/convert_to_draft` や merge API での迂回はしない（同じ操作を別の道具で行うことになる）。PR 本体に `[レビュー] マージ手順が権限判定で拒否された` と拒否文の `Reason:` を書き、`ready-for-human` を付けて人へ渡す。PR は draft のまま、チェックインは消す（`roundtrip end`） |

**CI が赤だったとき（コンフリクトも同じ）:**

**直すのは修正側**（→ [修正側の手順 4](#4-ci-赤マージコンフリクトを自分で直す)）。レビュー側はゲートを閉じて知らせるだけ。

1. **レビュー側が自分で PR を draft に戻す**（`gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/convert_to_draft`）。CI 側の「失敗時に draft へ戻す」ジョブは権限不足で戻らないことがあり、二重に戻しても無害。**draft に戻さないと、修正の push 後に再 ready 化しても CI が回らない**（対象リポの `docs/agents/review-dialogue.md`「CI が走る条件」）。
2. CI の失敗を**指摘として**投稿する —— 失敗が指すファイル（コンフリクトなら衝突しているファイル）に `subject_type=file` のスレッドを立て、落ちたジョブ名と失敗箇所を書く（[手順 2](#2-指摘を-1-件-1-スレッドで投稿する)）。修正側が先に PR 本体へ `[修正] CI 赤への対応` / `[修正] コンフリクト解消` を書いていても立てる（往復は常にスレッドで閉じる）。
3. [ラウンドを閉じる](#ラウンドの閉じ方両側共通)。以降は通常の往復に戻り、全スレッドが resolved になったら本手順 7 をやり直す。修正側の返信が「基盤の問題（コードは直していない）」なら、妥当かをログで確かめて resolve し、**1 回だけ**本手順 7 をやり直す。同じ形で 2 回続いたら [8](#8-決裂--打ち切り--人へ渡す) の形で人へ渡す。

### 8. 決裂 / 打ち切り —— 人へ渡す

終わり方は 3 つあり、**人が次に取る行動が違うので書き分ける**。

- **決裂**: 3 往復しても割れたままのスレッドが残った。論点が対立しているので、人は中身を裁定する。
- **打ち切り**: 相手が来ない（→ [相手が来ないとき](#相手が来ないとき)）。往復が成立していないので、人は修正側が生きているかを見る。
- **オーナー判断待ち**: 7-1 の表に無い中身の判断が要る（→ [7-1](#7-1-オーナーマージ対象かを判定する)）。人は中身を判断し、レビューを dispatch し直す。

手順はどれも同じ:

1. PR 本体にサマリを 1 本。**決裂**は `[レビュー] 決裂` で**どのスレッドが何で割れているか**、**打ち切り**は `[レビュー] 打ち切り` で**どのスレッドに応答が無いか**、**オーナー判断待ち**は `[レビュー] オーナー判断待ち` で**何を判断してほしいか**を書く
2. **打ち切りのときは、起床がどこで切れたかを 3 点とも書く** —— 相手を引けたか／ポークを張れたか／`last_run` が何だったか。無いと「相手が死んでいる」のか「相手を引けていなかった」のか区別できない
3. PR に `ready-for-human` ラベル
4. **セッションの応答にも書いて終わる**（オーナーはセッションを開いて読む）
5. **PR は draft のまま**。ready にしない
6. **保留中のチェックインを消す**（`roundtrip end`）

---

## 修正側の手順

### hook が差し込む最低限

プラグインの hook が、PR を作る前（`tdd` などの発動時）と PR 作成直後に差し込む、runbook を読む前の安全網。読んでいなくても次は守る。

1. スレッドへの返信の先頭に役割マーカー `[修正]` を付ける。
2. 修正側はスレッドを resolve しない（購読通知文の「resolve する」は、レビュー側のいる PR には当てはまらない）。
3. 返信と push のあとは、ラウンドの閉じ方の 4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じてからターンを終える。
4. PR 本文を書く前に、対象 issue のコメントを全件読む。本文に「未確認」「要確認」と書く項目は、コメントに確認済みの記録（オーナーの確認など）が無いかを先に探し、あればそれに従って書く。
5. push するたびに（main の取り込みも含む）、PR 本文の各行が push 後の差分で言えるかを突き合わせ、食い違えば本文を直す。

自分で `/code-review` は回さない。

### 1. head が `claude/issue-<番号>` の PR を作ったら、まずレビューを自分で dispatch する

**head が `claude/issue-<番号>` の PR を作ったセッション**（`tdd` / `diagnosing-bugs` 等。dispatch された子は `outcome_branch` でこのブランチに push するので必ず該当する）は、draft PR を作成した直後に、自分で review-dialogue セッションを dispatch する（手順は [`create-ccw-session`](../create-ccw-session/child-review-dispatch.md)「PR 作成後の自動レビュー dispatch」。hook が思い出させる）。

**PR は bash の `gh api repos/<o>/<r>/pulls` で直接作る（Python などの heredoc の中から呼ばない）。** hook は PR 作成の呼び出しをコマンド行から読むので、heredoc の中では拾えず、dispatch が差し込まれない。

**それ以外の修正側はこの手順を飛ばす。** head が `claude/issue-<番号>` でないセッション（ふつうの直接作業）はレビューを dispatch しない。線は prompt ではなく head ブランチで引く。レビューはオーナーが `/create-ccw-session #NNN review-dialogue` で別途 dispatch する。

### 2. PR を作ったら必ず自己チェックインを張る

修正側は、レビューが dispatch されたことを自分では観測できない（親は dispatch した子の往復を監視しない。→ [dispatch したあと](../create-ccw-session/after-dispatch.md)）。**PR を作ったら、レビューの有無によらず必ず**[ラウンドの閉じ方](#ラウンドの閉じ方両側共通)を実行してからターンを終える。レビュー側が居なければ手順 1 は `none` になるので、ポークは飛ばして自己チェックインと購読だけ張る。

### 3. 指摘に応える

**自分の投稿の反響は、通知に載る中身だけで見分けて捨てる。** 自分の投稿は購読の起床として 1 件ずつ返ってくる。次に当たる起床は反響なので、コメントを引き直さず、新しい指摘に数えない。

- **スレッド返信・PR コメント**（`pull_request_review_comment.created` など）: 通知の本文の先頭が `[修正]`。投稿者と末尾の `Generated by Claude Code` の footer はレビュー側と同じなので、見分けには使わない。
- **PR 本文の更新**（`pull_request.edited`）: 直前に自分が本文を PATCH している。

起床したら、まず未対応のスレッドを**毎回、全件引き直す**:

```
gh api repos/{owner}/{repo}/pulls/<番号>/ccr/review_threads
```

- **対象は `resolved=false` のスレッド全部。** 作成時刻や通知で絞らない（取りこぼす）。
- **`[レビュー] 判断の変更の承認依頼` で始まるスレッドは除く。** オーナー宛てで `resolved=false` のまま残るので、返信も修正もしない（→ [7-1a](#7-1a-判断の新設変更の承認依頼を出す)）。
- **末尾の発言が自分の `[修正]` のスレッドも除く。** レビュー側の番。
- 本文は `comment_ids` の各 id を `gh api repos/{owner}/{repo}/pulls/comments/<id>` で引いて読む。

残ったスレッドを**1 件ずつ**読み、次のどちらかを行う。

- **直す**: 修正して push し、そのスレッドに `[修正] <何をどう直したか>` と返信する。**必ずそのスレッドに返信する**（PR 本体コメントに書かない）。
- **反論する**: `[修正] <なぜこの指摘が当たらないか>` と返信する。**事実**（テストの出力、該当コードの不在、仕様書の該当箇所）を添えられるなら添える。

```
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments/<commentId>/replies -f body=...
```

`commentId` は**数値の comment ID**（`#discussion_r...` アンカーの番号）。resolve も同じ数値 ID で呼ぶ。

push のたびに PR 本文を差分に合わせ（→ [手順 9](#9-push-の前後に)）、本文を直したら確かめてからスレッドに返信する。返信と push が済んだら、[手順 5 ラウンドを閉じる](#5-ラウンドを閉じる)へ進む。**修正側は resolve しない**（[手順 7](#7-やらないこと)）。

### 4. CI 赤・マージコンフリクトを自分で直す

**CI が赤になった、またはコンフリクトが出たら、修正側が自分で判断して直す。** PR activity の通知で起きたら、その場で取りかかる（レビュー側は push しないので、待っても誰も直さない）。**ただし PR が ready（draft でない）の間は push しない**（次の段落）。

CI は push では再実行されず、draft → ready の遷移でしか走り直さないのが普通（対象リポの `docs/agents/review-dialogue.md`「CI が走る条件」）。ready 化はレビュー側だけが行う。**赤のまま ready に残っていたら、修正側が draft に戻してよい**（`gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/convert_to_draft`。ゲートを閉じる方向の操作）。

**PR が ready の間は push しない。直すのは draft に戻ってから。** レビュー側がいまマージを試みているかが見えないので、見える状態（draft かどうか）で決める。ready の間に push すると head が変わり、レビュー側のマージが 409（`Head branch was modified`）で止まる。ready のままコンフリクトに気づいたら、直さずに待つ。**ただし、レビュー側が動いていない ready（7-2a の `--no-merge` で CI green のまま止まりオーナーのマージ待ち、など）なら、待っても誰も動かない。** push せず、PR 本体に `[修正] コンフリクト（ready のため push せず）` と書き、`ready-for-human` を付けて人へ渡す。待っている間に main が動いて衝突した場合は、マージ時の 405 でレビュー側が draft に戻してスレッドで返す（→ 7-2c の表）。「赤のまま ready に残っていたら draft に戻してよい」は、戻したあとなら push してよい、という意味。

**CI が赤のとき:**

1. **ログを読む。** `gh api repos/{owner}/{repo}/commits/<head SHA>/check-runs` で失敗した check run を引き、`gh api repos/{owner}/{repo}/actions/jobs/<job_id>/logs` で失敗したジョブのログを読む（`<job_id>` は check run の `details_url` 末尾の数値）。落ちたステップと最初のエラー行を押さえる。推測で直さない。
2. **原因を 3 つに切り分ける。**

   | 区分 | 見分け方 | やること |
   |---|---|---|
   | この PR が原因 | PR ブランチの手元で同じコマンドを流すと再現する | 根本原因を直す |
   | base（main）が原因 | `git fetch origin main` 直後の `origin/main` の手元でも同じ失敗が出る。差分が触っていないファイルで落ちている | fetch 後の `origin/main` に修正が入っていれば `git merge origin/main` で取り込む。無ければこの PR を広げず、CI 赤のスレッド（無ければ PR 本体）に失敗箇所・`origin/main` で再現する証拠（再現に使ったコミット SHA つき）・提案パッチを書き、`ready-for-human` を付けて人へ渡す（往復に戻さない） |
   | CI 基盤の問題 | ランナー起動前・checkout や依存導入の途中で落ちた、Actions の課金枠切れなど、テスト本体まで届いていない | コードは触らない。区分と根拠を書き、レビュー側に**1 回だけ**回し直してもらう |

   「flake」は原因ではない。テスト本体まで進んで落ちたなら、まずこの PR が原因として再現を試みる（`-n 0` や対象テスト単体でも流す）。
3. **直す。** テストを skip・xfail・削除して緑にしない。閾値を緩めたり、`# type: ignore` / `# noqa` で黙らせたりもしない。直す範囲は失敗に必要な分だけ。失敗を手元で再現し、直したあと同じコマンドが通ることを確かめる。

**コンフリクトのとき:**

1. `git fetch origin main && git merge origin/main` で取り込む。**rebase・amend・force-push はしない**（レビュー側が同じブランチを checkout していることがある）。
2. 両側の変更の意図を読み、両方を生かす形に解く。lockfile・生成物は手で直さず、生成手順で作り直す。
3. どちらを取っても片方の振る舞いが失われる衝突だけは、解かずに PR 本体へ `[修正] コンフリクト判断要` として両側の意図と選択肢を書き、`ready-for-human` を付けて人へ渡す。

**直したら（両方共通）:**

- push の前に、CI と同じコマンドを手元で全部流し、PR 本文を差分に合わせる（→ [手順 9](#9-push-の前後に)）。
- レビュー側の CI 赤／コンフリクトのスレッドがあればそこへ `[修正] <区分>: <何をどう直したか（commit）>` と返信し、無ければ PR 本体に `[修正] CI 赤への対応` / `[修正] コンフリクト解消` と書く。そのうえでラウンドを閉じる。
- レビュー側がいない PR（オーナーの直接セッションでレビューを dispatch していない）なら、セッションの応答でオーナーに「直して push した。CI を回し直すには draft → ready が要る」と伝える。修正側は ready にしない。
- CI を回すためだけの空 commit や、PR の close → reopen はしない。

### 5. ラウンドを閉じる

→ [ラウンドの閉じ方](#ラウンドの閉じ方両側共通)

### 6. チェックインを使い切っても thread が 0 なら人へ渡す

自己チェックインで起きるたびに PR の review thread 数を見る。**指摘スレッドが 1 件も無いまま、4 段を使い切って**起きたら、レビュー側が来ていないとみなし、レビュー側の[「決裂 / 打ち切り —— 人へ渡す」](#8-決裂--打ち切り--人へ渡す)と同じ形で人へ渡す（PR 本体に `[修正] 打ち切り` としてサマリ、`ready-for-human` ラベル、購読解除、`roundtrip end`）。上限をレビュー側の打ち切りと同じ 4 段に揃えるのは、修正側が待つ相手が起動から上流 2 軸レビューまで走るレビュー側で、短く切ると正常に働いている相手を切るため（→ [判断 0002](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0002-review-rounds-wake-the-counterpart-directly.md)）。

### 6-1. 未対応の thread が残ったままチェックインを使い切ったら、レビュー側に確かめる

修正側は `roundtrip wait --pr <PR 番号> --role fixer --open-threads <未対応スレッド数>` で次を決める。出力の語ごとの動き方:

- `do send_message …` と `do send_later …`（段 4）→ そのまま呼ぶ。レビュー側に「まだ待つべきか」を確かめ、最後の段をもう一度張る。黙って止まらない。
- `give-up unanswered`（確認のあとの 1 段でも進まない）→ 人へ渡す（6 と同じ形）。
- `give-up exhausted`（スレッド 0 件、または確認の宛先が分からない）→ 人へ渡す。

レビュー側の返答（ピアメッセージ）が来たら、`wait` を呼ぶ前に返答に従う。「待つ」なら `roundtrip close --pr <PR 番号> --role fixer --no-poke` で段 1 から張り直す（ポークは「相手がラウンドを終えた」と告げる文面なので、返答への対応には使わない）。「打ち切ってよい」なら人へ渡す。

### 7. やらないこと

- **resolve しない。** スレッドを閉じるのはレビュー側。
- **ready にしない・マージしない。** draft を外すのもマージするのもレビュー側。
- **`needs-owner-merge` を外さない。** 付けるときはレビュー側と同じ基準表で判定する（→ [レビュー側の手順 7-1](#7-1-オーナーマージ対象かを判定する)）。外すのはオーナーだけ。
- **レビュー側が維持した指摘に食い下がらない。** 維持されたら従って直す。

### 8. マージされたら retro を回して締める

→ [`retro-closeout`](../retro-closeout/SKILL.md)

### 9. push の前後に

**PR 本文を書く前に、対象 issue のコメントを全件読む。** 本文に「未確認」「要確認」と書く項目は、コメントに確認済みの記録（オーナーの確認など）が無いかを先に探し、あればそれに従って書く。

**往復中の push には CI が走らない**（対象リポの CI が ready 化でしか回らない場合）。手元で回してから push する。流すコマンドは対象リポの `docs/agents/review-dialogue.md` の `## push 前に流すコマンド`。無ければ、CI の設定ファイルから同じコマンドを拾って流す。

**push のたびに、PR 本文を push 後の差分に合わせる。** 突き合わせは push の前、直すのは push の直後。指摘への修正・CI 赤の修正・main の取り込みのどれでも、push は差分を広げうる。本文の各行（足した機能・触ったファイル・テスト件数・Test plan・「突き合わせ」表）を `git diff origin/main...HEAD` と突き合わせ、**本文の全行が、push 後の差分で言えること**になったら済み。食い違いは push の直後に `gh api -X PATCH repos/{owner}/{repo}/pulls/<番号> -f body=...` で直す。本文が古いままだと、レビュー側が ready 化の前の確認で指摘し、往復が 1 周増える（→ レビュー側の[手順 7](#7-合意--マージまで進める)）。

**本文を直したら、スレッドに返信する前に、PATCH の応答の `.body`（または `gh api repos/{owner}/{repo}/pulls/<番号> --jq .body`）に直したはずの行が入っているのを確かめる。** 置換が空振りしても PATCH は成功を返し、本文は変わらない。置換をスクリプトで組むなら、元の文言が見つからないときに非 0 で終わるようにする（`assert old in s`）。

---

## 使うツール

| やること | ツール |
|---|---|
| スレッドを作る | `gh api repos/{owner}/{repo}/pulls/<番号>/reviews`（行に紐づく指摘）／`pulls/<番号>/comments`（`subject_type=file`） |
| スレッド一覧と comment ID | `gh api repos/{owner}/{repo}/pulls/<番号>/ccr/review_threads` |
| スレッドに返信 | `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments/<comment_id>/replies`（**数値の comment ID**） |
| 解決 / 再オープン | `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/comments/<comment_id>/resolve`（再オープンは `.../unresolve`。**数値の comment ID**） |
| ready 化 → CI 待ち →（マージ） | `scripts/ci/ready_wait_merge.sh --plugin-root <根> [--no-merge] <PR番号>`（起動の形は 7-2b） |
| draft に戻す（CI 赤） | `gh api -X POST repos/{owner}/{repo}/pulls/<番号>/ccr/convert_to_draft` |
| オーナーマージ対象の印 | `gh api repos/{owner}/{repo}/issues/<番号>/labels -f 'labels[]=needs-owner-merge'` |
| 購読 / 解除 | `subscribe_pr_activity` / `unsubscribe_pr_activity` |
| 相手を引く | `scripts/ci/session_closeout.sh --plugin-root <根> counterpart`（手順 1） |
| 相手を起こす | `create_trigger`（`persistent_session_id` ＋ `run_once_at`） |
| 自己チェックイン | `send_later` ／ 消すのは `roundtrip end`（出力の `do delete_trigger`） |
| ポークの結末を見る | `roundtrip wait`（中で `get_trigger` の `last_run` / `ended_reason`） |

---

## 環境の前提

実測の記録は [`review-dialogue-environment-facts.md`](https://github.com/hayato1980/claude-skills/blob/main/docs/research/review-dialogue-environment-facts.md)（手順を変える前に読む。進めるのには引かなくてよい）。手順に効く結論:

- **`fire_trigger` は使わない。** 相手に届かない。ポークは `create_trigger`（`persistent_session_id` ＋ `run_once_at`）で張る。
- **`ListAgents` / `SendMessage` は兄弟セッションに届かない。** 相手へはポークとチェックインで届ける。
- **`list_sessions` は `counterpart` の `call` 行の引数のまま呼ぶ。** 件数は `limit` で決まらない。足りなければ `rerun` で呼び足す。
- **`ready_wait_merge.sh` は直接・単独で叩く**（インタプリタを前置しない。分類器が止めることがある）。
- **`autoMode` の散文ルールはプロジェクトの settings から読まれない。**
- **`create_trigger` が出す MCP connector 警告は、既存セッションへの差し込み（ポーク）には当てはまらない。** 無視して進める。
- **チェックインまで焚かれなくなったら、** レビュー側を常駐させず、往復のたびにオーナーが `review-dialogue` を再度 dispatch する逐次型に落とす。差分の基準点は毎回 merge-base なので、文脈を失っても読み直せる。
