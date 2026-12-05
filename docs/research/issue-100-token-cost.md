# issue 1 件を流すときの API 呼び出し回数とトークン（#100 の調査）

調べたのは 2026-12-05。issue #100 の調査結果で、手順書・スクリプト・hook は変えていない。改善は候補ごとに別 issue で行う。

## 先に結論

- 6 セッション（3 issue）の入力合計は約 6,237 万トークン、出力は約 15.2 万トークンで、出力は **0.24%**。コストは回数 × 文脈の大きさで決まる、という #100 の見立てはここでも当てはまった。
- 呼び出し 1 回あたりの文脈は、PR を作った後の段階で 165k〜265k。冒頭の固定分（実測 81,496、#92 の tdd）の 2〜3 倍に育っている。
- 観測できた 124 回の呼び出しのうち、**起こされたが新しい対応が出なかったターンが 9 回（呼び出し 22 回）・入力 417 万（18%）**。次に、tdd セッションが長い文脈のまま回す振り返りと後片付けが 21 回・入力 476 万。
- 調べきれていない部分が大きい。観測できたのは入力合計の約 37% で、残り 63%（最初の実装・最初のレビュー・払い出す親）は段階に割れていない（→ 「取れなかったもの」）。

## 対象と選んだ理由

| issue | リポ | 往復 | セッション（tdd / review-dialogue） | 結末 |
|---|---|---|---|---|
| #92 | 本リポ（hayato1980/claude-skills） | **2 ラウンド**（R1 5 件、R2 1 件） | `session_015GbAvQJZ67zKxoixULLtGs` / `session_015GbAvMvTFJWyF5hrUjuAwY` | PR #94 は `needs-owner-merge` で止め、issue #92 は 2026-12-04T15:58:13Z にクローズ（`gh api repos/hayato1980/claude-skills/issues/92`） |
| #2707 | pckeiba5 | **1 ラウンド**（5 件） | `session_015GbAvNwajuS6RUxfw2vWNp` / `session_015GbAvNaH5FJNJ6wLFe86NA` | PR #2713 マージ |
| #2698 | pckeiba5 | **1 ラウンド**（2 件） | `session_015GbAvNPyiGwCDcFQ3xNCqL` / `session_015GbAvNdzaFHJXjiBG14Yqc` | PR #2699 マージ |

- pckeiba5 のセッションには `list_sessions` で届いた。`list_sessions` の `tags` 絞り込みは「tags filter is not currently available」で使えなかったため、タグ付き一覧（limit 100、`has_more` 真）を `issue-<番号>` と題名で見て選んだ。
- 本リポで終わった issue は、この一覧の範囲では #92 だけだった（#95・#96・#98 は調査時点で進行中）。複数ラウンドは #92 だけで、pckeiba5 の複数ラウンド（#2686 など）は読んでいない。**複数ラウンドの標本は 1 件**。
- 払い出す親（`session_015GbAvMWmDaG1WX2bGWjNDC`、`session_015GbAvPG6Tsb5ayViGUouco`）は複数の issue を続けて扱っており、1 issue 分に切り出せない（→ 「取れなかったもの」）。

## セッション単位の合計

出典: 各セッションの `get_session` の `external_metadata.usage` と `context_usage.used_tokens`。入力合計 = `cache_read_tokens` + `cache_write_tokens` + `input_tokens`。

| issue | 役 | モデル | 入力合計 | 出力 | 費用(USD) | 最後の文脈 |
|---|---|---|---:|---:|---:|---:|
| #92 | tdd | sonnet-5-5 | 10,769,301 | 26,874 | 2.14 | 259,092 |
| #92 | review | opus-5-5 | 12,146,120 | 32,209 | 4.48 | 191,862 |
| #2707 | tdd | sonnet-5-5 | 16,275,353 | 32,471 | 2.81 | 282,000 |
| #2707 | review | opus-5-5 | 8,520,735 | 25,907 | 3.43 | 173,709 |
| #2698 | tdd | sonnet-5-5 | 6,229,644 | 12,860 | 1.32 | 204,962 |
| #2698 | review | opus-5-5 | 8,432,822 | 21,261 | 4.04 | 196,534 |

- 1 issue あたりの合計費用は #92 が 6.62、#2707 が 6.24、#2698 が 5.37（USD）。review は 3 件中 2 件（#92、#2698）で tdd より高い。opus の単価の影響で、入力合計では #2707 だけ tdd が大きい。
- 親の累計（参考。複数 issue 分）: `session_015GbAvMWmDaG1WX2bGWjNDC` は cache_read 73,723,382・費用 70.45。`session_015GbAvPG6Tsb5ayViGUouco` は cache_read 37,107,953・費用 12.55。

## 段階ごとの表

「段階」は、1 回起こされてから止まるまで（`result` イベント 1 件 = 1 ターン）を単位にし、`result` 本文で名づけた。

- 呼び出し数 = `begun_message_ids` の件数。
- 1 回あたりの文脈 = (cache_read + cache_write + input) ÷ 呼び出し数。ターンの平均。
- 入力合計 = そのターンの cache_read + cache_write + input。出力 = そのターンの `output_tokens`。
- 数値は `result` イベントの `usage`。出典は result の uuid 先頭 8 桁。

### #92 tdd（`session_015GbAvQJZ67zKxoixULLtGs`、2 ラウンド）

| 段階 | 回数 | 文脈/回 | 入力合計 | 出力 | 出典 |
|---|---:|---:|---:|---:|---|
| 実装 → PR 作成 → レビュー払い出し | 27 | 130,092 | 3,512,493 | 14,165 | d4cefe2a |
| 起床: レビュー未投稿の確認 | 2 | 174,606 | 349,212 | 143 | 917062b4 |
| レビュー R1 の 5 件に対応 | 14 | 204,892 | 2,868,493 | 6,503 | c92cdaff |
| 起床: 対応済みの再確認（直前の R1 の 4 秒後） | 2 | 230,507 | 461,015 | 142 | d8c79155 |
| レビュー R2 の 1 件に対応 | 5 | 234,547 | 1,172,736 | 2,035 | 2cc989fb |
| retro-closeout（承認表） | 5 | 245,294 | 1,226,470 | 2,944 | fe1f1f00 |
| 後片付け（コメント・アーカイブ） | 2 | 265,515 | 531,030 | 取れず | req_011Chgyw5DVHGbEQ2acfUFfk, req_011ChgyxXvNTeDjAFCmrUaPD |
| 小計（観測） | 57 | | 10,121,449 | | |
| 合計との差（未割り当て） | | | 647,852 | | `get_session` の合計 − 上の小計 |

差の 647,852 は、`result` の `usage` に入らず、次ターンの累計（`modelUsage`）に繰り越された呼び出しの分。直前ターンの最後の呼び出しの文脈（176,843・231,464・237,477）の和は 645,784 で、**残り 2,068 の出所は確かめていない**（非キャッシュ入力などの端数と思われるが、未確認）。

### #92 review（`session_015GbAvMvTFJWyF5hrUjuAwY`、opus）

最初の 6 ターン（payload の `result_index` 0〜5）は読んでいない。

| 段階 | 回数 | 文脈/回 | 入力合計 | 出力 | 出典 |
|---|---:|---:|---:|---:|---|
| R2 解消確認・`needs-owner-merge` 付与・ready 化 | 7 | 171,762 | 1,202,338 | 3,119 | 6678f11b |
| 起床: 自分の操作の通知のみ | 2 | 176,948 | 353,897 | 179 | 714d4012 |
| 起床: CI 通知（判定は未出） | 3 | 179,897 | 539,692 | 220 | 32902daa |
| 完了報告（オーナーへの判断依頼） | 2 | 181,610 | 363,220 | 1,095 | 1f0f889d |
| 起床: 遅れて届いた修正側のポーク | 3 | 184,164 | 552,494 | 351 | 0eae271f |
| `ready_wait_merge` 起動（人の指示） | 2 | 188,768 | 377,537 | 299 | 94be8ec2 |
| 修正側へ retro のポーク | 3 | 191,045 | 573,135 | 829 | 9f9fc373 |
| 小計（観測） | 22 | | 3,962,313 | | |
| 未観測（最初の 6 ターン） | 取れず | | 8,183,807 | | 合計 − 小計 |

### #2707 tdd（`session_015GbAvNwajuS6RUxfw2vWNp`、1 ラウンド）

最初の 8 ターン（`result_index` 0〜7）と、承認後のターンは読んでいない。

| 段階 | 回数 | 文脈/回 | 入力合計 | 出力 | 出典 |
|---|---:|---:|---:|---:|---|
| CI 待ちの確認（マージ前） | 4 | 253,375 | 1,013,502 | 649 | 89e97624 |
| 起床: CI 完了通知（対応なし） | 2 | 255,125 | 510,250 | 106 | 1fd643db |
| retro-closeout（承認表） | 5 | 264,434 | 1,322,171 | 1,785 | 3b8f6850 |
| 小計（観測） | 11 | | 2,845,923 | | |
| 未観測 | 取れず | | 13,429,430 | | 合計 − 小計 |

### #2707 review（`session_015GbAvNaH5FJNJ6wLFe86NA`、opus）

最初の 4 ターンは読んでいない。最後の `result`（f777b383）の累計は `get_session` の合計と一致する。

| 段階 | 回数 | 文脈/回 | 入力合計 | 出力 | 出典 |
|---|---:|---:|---:|---:|---|
| ready 化・CI 待ち | 3 | 165,292 | 495,876 | 342 | fc326dbc |
| 起床: 見回りの張り直し | 3 | 167,184 | 501,554 | 528 | 00101fd7 |
| 起床: 修正側のポーク（対応なし） | 3 | 169,531 | 508,594 | 416 | 293b5e17 |
| CI green → マージ・完了報告 | 3 | 172,364 | 517,092 | 926 | f777b383 |
| 小計（観測） | 12 | | 2,023,116 | | |
| 未観測（最初の 4 ターン） | 取れず | | 6,497,619 | | 合計 − 小計 |

### #2698 tdd（`session_015GbAvNPyiGwCDcFQ3xNCqL`、1 ラウンド）

最初の 5 ターンは読んでいない。

| 段階 | 回数 | 文脈/回 | 入力合計 | 出力 | 出典 |
|---|---:|---:|---:|---:|---|
| retro-closeout（承認表） | 6 | 176,923 | 1,061,538 | 1,989 | d5bd6a6a |
| 後片付け（起票・アーカイブ） | 3 | 207,759 | 623,278 | 取れず | req_011ChiJSckDAsr9ThnH6ZdMy, req_011ChiJSrjqXjgJYFywz5vTF, req_011ChiJTuEBQdYBNJaBz4yWL |
| 小計（観測） | 9 | | 1,684,816 | | |
| 未観測（最初の 5 ターン） | 取れず | | 4,544,828 | | 合計 − 小計 |

### #2698 review（`session_015GbAvNdzaFHJXjiBG14Yqc`、opus）

最初の 3 ターンは読んでいない。最後の `result`（32fd2528）の累計は `get_session` の合計と一致する。

| 段階 | 回数 | 文脈/回 | 入力合計 | 出力 | 出典 |
|---|---:|---:|---:|---:|---|
| CI green → `ready_wait_merge` 起動 | 8 | 188,192 | 1,505,540 | 1,905 | 8cfb2a35 |
| マージ・完了報告 | 3 | 192,899 | 578,698 | 1,132 | f3a7dcb5 |
| 起床: マージ通知（対応なし） | 2 | 196,031 | 392,063 | 155 | 32fd2528 |
| 小計（観測） | 13 | | 2,476,301 | | |
| 未観測（最初の 3 ターン） | 取れず | | 5,956,521 | | 合計 − 小計 |

## 段階の種類ごとにまとめた表（観測できた 124 回）

| 種類 | 回数 | 入力合計 | 観測分に占める割合 | 内訳 |
|---|---:|---:|---:|---|
| 実装 → PR 作成 | 27 | 3,512,493 | 15.2% | #92 tdd の最初のターンのみ |
| レビュー指摘への対応 | 19 | 4,041,229 | 17.5% | #92 tdd の R1・R2 |
| 起こされたが対応なし | 22 | 4,168,771 | 18.0% | 9 ターン（下の表） |
| 振り返り・後片付け | 24 | 5,337,622 | 23.1% | tdd 側 21 回（4,764,487）と #92 review の retro ポーク 3 回 |
| レビュー側の ready 化・CI 待ち・マージ・報告 | 28 | 5,040,301 | 21.8% | 3 issue の review |
| CI 待ちの確認（tdd） | 4 | 1,013,502 | 4.4% | #2707 tdd |

起こされたが対応なしの 9 ターン（`result` の本文で確認）:

| セッション | 時刻 | 回数 | 入力合計 | 本文の要旨 |
|---|---|---:|---:|---|
| #92 tdd | 12-04 15:47:42 | 2 | 349,212 | 対応するものがない |
| #92 tdd | 12-04 15:52:08 | 2 | 461,015 | 返信済みの指摘で、新しい対応なし |
| #92 review | 12-04 15:55:37 | 2 | 353,897 | 通知は自分の操作の写し |
| #92 review | 12-04 15:56:49 | 3 | 539,692 | CI 通知だが判定は未出、待つ |
| #92 review | 12-04 15:57:27 | 3 | 552,494 | ポークは遅れて届いた、状況は変わらない |
| #2707 tdd | 12-05 09:21:51 | 2 | 510,250 | CI 完了、対応なし |
| #2707 review | 12-05 09:17:48 | 3 | 501,554 | 見回りを 1 本張り直しただけ（操作あり。9 ターンで唯一） |
| #2707 review | 12-05 09:18:03 | 3 | 508,594 | 修正側から再度ポーク、対応なし |
| #2698 review | 12-05 08:53:45 | 2 | 392,063 | マージ通知、新しい対応なし |

時刻は `result` イベントの `created_at`（UTC）。

## 文脈に溜まった大きなもの

文脈に溜まった分は、次の呼び出しの `cache_creation_input_tokens`（その呼び出しで新しく書き込まれた分）で測れる。大きなツール結果の直後の呼び出しで跳ねる。**取れたのは #92 tdd の R1 以降と、他 2 セッションの最後のターンだけ**で、他の段階は取れず。

| 段階 | 上位 | 根拠 |
|---|---|---|
| #92 tdd・R1 対応 | `list_sessions` の結果 約 26,083（呼び出し 15:51:28 の結果が次の呼び出しで書き込まれた分）。その後の 19 回の呼び出しが読み続けた。次点は 4,695・1,696・1,462 | `agg.py` を `list_events`（assistant, 100 件, `before_id` = 0d74735d）の出力ファイルに適用 |
| #92 tdd・retro-closeout | `Read` 2 本と `delete_trigger` 2 本の呼び出しの後の書き込み 6,780。スキル `retro-closeout` の `Skill` 呼び出し後の書き込みは 2,179 以下 | 同上（15:58:34〜15:58:44） |
| #2698 tdd・retro-closeout | ターンの書き込み 39,868 のうち、最後の呼び出し 1 回が 26,172（出所は未確認） | result 件 d5bd6a6a の `usage.iterations[0]` |
| #2707 tdd・retro-closeout | ターンの書き込み 20,897 のうち、最後の呼び出しは 3,401。残り 17,496 は 4 回に分散 | result 件 3b8f6850 |
| 最初の呼び出しの固定分 | 81,496（うちキャッシュ読み 64,132）。システムプロンプト・ツール定義・CLAUDE.md 等 | #92 tdd の result 件 d4cefe2a の `first_request_input_tokens` |

固定分 81,496 が 57 回すべてに載るとすると約 465 万で、#92 tdd の入力合計の約 43%。#100 が pckeiba5 で測った 54%（約 8.8 万）より小さい。

## 改善候補（効果が大きい順、3 件）

効果は、観測できた分（入力合計 2,311 万）に対する割合で見積もる。実際に削れる量は、別 issue で実測して確かめる。

### 1. 何も起きない起床を減らす

- 根拠: 9 ターン・22 回・入力 4,168,771（観測の 18.0%）。出力は 2,240 トークンしかない。1 回あたりの文脈は平均 189,490 で、起こすたびに全文脈を読み直している。
- 9 ターンのうち、新しい操作が出たのは 1 ターン（#2707 review の見回りの張り直し）だけ。ほかは対応なしの確認。
- 同じ状態に対して通知・ポーク・予約チェックインが重なっている: #92 tdd は R1 対応の 4 秒後に再度起こされた（15:52:04 → 15:52:08）。#92 review は 2 分間に 3 回起こされた（15:55:37・15:56:49・15:57:27）。
- 見込み: 上限は観測分の 18%。未観測の起床を含めればさらに大きい可能性がある（取れず）。

### 2. 振り返り・後片付けを長い文脈の tdd セッションで回さない

- 根拠: tdd 側の retro-closeout と後片付けは 3 セッションで 21 回・入力 4,764,487。1 回あたりの文脈は平均 226,880（#92: 245k〜265k、#2707: 264k、#2698: 177k〜208k）。冒頭の固定分 81,496 の 2.8 倍。
- 試算: 同じ 21 回を、固定分 81,496 に引き継ぎ要約 2 万を足した約 10 万の文脈で回せば約 210 万。**約 270 万減る（観測分の約 12%）**。10 万という値は仮定で、実測ではない。
- 注意: retro は会話にだけある知見を拾う手順（`retro-closeout`、`session-closeout`）で、文脈を捨てると拾えるものが減る。減る分と引き換えになるので、実測の前に採否を決めない。

### 3. 長い一覧結果を文脈に入れない（#98 の追従）

- 根拠: #92 tdd で `list_sessions` 1 回の結果が 約 26,083 トークン。以降の 19 回がこれを読み続け、約 50 万（#92 tdd の入力合計の約 5%）。
- #98（`list_sessions` を小さい limit で取る）は調査時点でレビュー中（`session_015GbAvPLm1E5qGKUCkyZ55Y`）。#98 が入った後、同じ段階で 26,083 が消えることを確かめる。ほかのツール結果（`get_session` など）で同種の大きさがないかは、今回は取れず。
- 見込みは小さい（上の 1・2 の 1/5 以下）ため、3 番目とした。

## 取れなかったもの

- **最初の実装と最初のレビューの段階別の内訳。** 6 セッション中、段階を読んだのは #92 tdd だけ。残りは最後の 3〜8 ターンで、入力合計の 63%（約 3,926 万。うち 64.8 万は #92 tdd の繰り越し分）が段階に割れていない。`list_events` の結果が文脈に溜まるため（#100 の追記）、あえて絞った。
- **払い出し（親）の分。** 親は複数 issue を扱い、1 issue 分に切り出せなかった。
- **出力のターン別の値（後片付け 2 行）。** assistant イベントの `output_tokens` は、ストリーミング途中の値で小さい（本文 300 トークン前後の呼び出しで 3 や 20）。`result` が無い最終ターンの出力は取れず。
- **大きいツール結果の上位。** 上の表のとおり、取れたのは一部。ツール結果の本文を読めば直接の大きさが取れるが、今回は書き込み量の差で代用した。
- **複数ラウンドの標本が 1 件。** #92 の 2 ラウンドだけ。ラウンド数と入力合計の関係は言えない。
- **`result` の `usage` が累計とずれる。** `usage` は、直前ターンの最後の呼び出しが次ターンに繰り越されるところがある（#92 tdd で 3 回分、647,852）。呼び出し数にも同じずれがある可能性がある。段階の表は `usage`、セッション合計は `get_session` を正とし、差は別に書いた。

## 再実行の手順

MCP のツール結果は、大きいと「Output has been saved to <path>」とファイルに保存される。小さいときは画面にだけ返るので、中身を 1 ファイルに貼る。ファイルの先頭・末尾の注意書き（nonce 付き）はそのままでよい（スクリプトは `{"ccr"` で始まる行だけ読む）。

1. セッション単位の合計（調査自身のトークンを抑えるため、まずこれだけ）。

   ```
   get_session(session_id)          # 例: session_015GbAvQJZ67zKxoixULLtGs
   ```

2. 段階ごとの内訳が要るセッションだけ、`result` のみを新しい側から読む。1 ページ 100 件で、`has_more` が真なら `before_id` に `first_id` を入れて続ける。

   ```
   list_events(session_id, kinds=["result"], limit=100)
   list_events(session_id, kinds=["result"], limit=100, before_id=<前ページの first_id>)
   ```

3. 大きいツール結果を探すときだけ `kinds=["assistant"]` で読む（`before_id` は同様）。

4. 保存したファイルをまとめて集計する（下のコードを `agg.py` として一時ディレクトリに置く。リポジトリには置かない）。

   ```
   python3 -I agg.py <get_session の保存ファイル> <list_events の保存ファイル> ...
   ```

   `get_session` のファイルは 1 行、`result` のファイルは 1 ターン 1 行、`assistant` のファイルは 1 呼び出し 1 行（`request_id` で重複を除く）で出る。段階の名づけと、種類ごとのまとめは手作業。

```python
import sys, json

# 入力合計 = キャッシュ読み + キャッシュ書き + 非キャッシュ入力。キー名は出所ごとに違うので、対応をここだけに置く。
SESSION_KEYS = ("cache_read_tokens", "cache_write_tokens", "input_tokens")                    # get_session の usage
TURN_KEYS = ("cache_read_input_tokens", "cache_creation_input_tokens", "input_tokens")        # result・assistant の usage

def input_total(usage, keys):
    return sum(usage[k] for k in keys)

def load(path):
    """MCP の出力ファイルから、nonce 付きの注意書きを除いた JSON 本体を読む。"""
    for line in open(path, encoding="utf-8"):
        stripped = line.strip()
        if stripped.startswith('{"ccr"'):
            return json.loads(stripped)["ccr"]
    raise SystemExit(f"{path}: JSON の行が見つからない")

for path in sys.argv[1:]:
    doc = load(path)
    if "external_metadata" in doc:                    # get_session の結果
        meta = doc["external_metadata"]
        usage = meta["usage"]
        print(f'{doc["id"]} {doc["configured_model"]} 入力合計={input_total(usage, SESSION_KEYS):,} '
              f'出力={usage["output_tokens"]:,} cost=${usage["cost_usd"]:.2f} '
              f'最後の文脈={meta["context_usage"]["used_tokens"]:,}')
        continue
    calls = {}                                        # assistant: request_id で重複を除く（1 呼び出し = 複数イベント）
    for event in doc["data"]:
        if "assistant" in event:
            body = event["assistant"]["internal_anthropic_catchall"]
            message = body["message"]
            call = calls.setdefault(body["request_id"],
                                    {"time": event["created_at"], "usage": message["usage"], "tools": []})
            call["tools"] += [block["name"] for block in message["content"] if block.get("type") == "tool_use"]
        elif "result" in event:                       # result: 1 件 = 1 ターン（起こされてから止まるまで）
            body = event["result"]["internal_anthropic_catchall"]
            usage = body["usage"]
            n_calls = len(body["begun_message_ids"])
            total = input_total(usage, TURN_KEYS)
            print(f'turn#{body["result_index"]} {event["created_at"][:19]} uuid={event["result"]["uuid"][:8]} '
                  f'calls={n_calls} 平均文脈={total // n_calls:,} 入力合計={total:,} 出力={usage["output_tokens"]:,} '
                  f'cache_write={usage["cache_creation_input_tokens"]:,} 冒頭={body["result"][:30]!r}')
    for call in sorted(calls.values(), key=lambda c: c["time"]):
        print(f'call {call["time"][11:19]} 文脈={input_total(call["usage"], TURN_KEYS):,} '
              f'今回の cache_write={call["usage"]["cache_creation_input_tokens"]:,} tools={",".join(call["tools"])}')
```

動作の確認: 実際の `list_events`（assistant）の保存ファイルで呼び出し行が出ること、`get_session`・`result` は実物と同じ構造の合成ファイルで出ることを確かめた。実物の `result` ファイルは今回は画面に返ったため、保存ファイルでの確認はしていない。
