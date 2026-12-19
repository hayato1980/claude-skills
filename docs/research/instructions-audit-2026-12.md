# エージェント向け文書の棚卸し: 問題・原因・課題・解決方法

調べたのは 2026-12-19。`/retro` の改善案を反映し続けた結果、手順書が肥大・歪曲していないかを、`writing-for-agents` の原則（常時ロードの節約・単一の正本・no-op の削除・段階的開示）で読んだ。**この文書は調べた結果と整理案で、手順書・スクリプト・hook・CI は変えていない。** 起票はこの文書のレビューの後に行う。

## 先に結論

- ルートの `CLAUDE.md` は 1 行（判断 0021 へのポインタ）で、`AGENTS.md` は無い。**肥大しているのは `plugins/dev-workflow/skills/` の手順書と、hook の差し込み文。**
- 手順書の合計は約 190KB。内訳は `review-dialogue/runbook.md` が 70KB、`session-closeout/SKILL.md` が 23KB、`create-ccw-session/SKILL.md` が 19KB、`issue-inventory/SKILL.md` が 14.7KB、`review-dialogue/SKILL.md` が 13KB。
- 歪みの中心は、「規則の正本は 1 か所（スクリプト）に置き、文書に写さない」（[0008](../decisions/0008-counterpart-rule-lives-in-one-script.md)・[0010](../decisions/0010-dispatch-gate-lives-in-one-script.md)・[0018](../decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）と決めたのに、文書側に写しが残っていること。
- 経緯の掃除は [0021](../decisions/0021-skill-docs-do-not-carry-history.md) が「既存の文は一括で書き換えない。別 issue（#259）で片付ける」と決めている。#259 は closed だが、`#90`・`#98`・`#31` などの経緯が手順書に残っている。**掃除に着手するには、0021 の例外にするかを決める必要がある。**
- 15 の起票単位（T1〜T15）に分けた。最優先は T1（経緯の混入を CI で止める）。

## 調べ方と、確かめていないこと

- 読んだもの: `CLAUDE.md`、`plugins/dev-workflow/skills/` の全 `.md`、`docs/agents/*.md`、`docs/decisions/` の索引と 0021、`README.md` の構成、`.github/workflows/ci.yml`、`hooks.json`、`tdd-seam-policy.sh`、runbook の主な節（全体の流れ・相手を引く・7-1・7-2c・修正側 4・環境の前提）。
- **読んでいないもの:** `update-plugins.sh` が SessionStart で差し込む文の実物（grep で所在だけ確認）、`docs/decisions/` の 0001〜0020 の本文、`scripts/` と `tests/` の中身、runbook の読んでいない節。
- **no-op かどうかは、手順書を実際に走らせては確かめていない。** 読んだ内容からの判定で、確信が弱いものは「要確認」と書いた。
- 利用側リポの状況（旧い見出し名への追従など）は見えない。

## 問題と原因

### P1. 手順書が長く、必要な手順が埋もれる

- 現れ方: 1 つの文書に複数の役割と分岐が同居している。`retro-closeout` は `session-closeout` の手順 3〜6 に従うと書きながら、23KB 全体を読ませる。runbook は修正側・レビュー側・結果表（7-2c、約 10KB）が 1 ファイルで、`runbook_section.py` と `check_runbook_section_calls.py` と見出しの逐語引用で部分読みしている。
- 原因 C1: 改善案を足す経路はあるが、消す規律が無い（起票の基準は「足すもの」を絞るだけで、既存の文を減らす導線が無い）。
- 原因 C2: 文書を役割・分岐ごとに分ける規則が無く、`SKILL.md` に足され続ける。分けた先（`child-*.md`、`after-dispatch.md`）は一部にしか無い。

### P2. 同じ規則が複数の場所にある

- 現れ方（例）:
  - counterpart の `call` / `rerun` の手順: 正本は runbook「1. 相手を引く」。ほかに `session-closeout`・`create-ccw-session`・`child-review-dispatch.md`・`retro-closeout`・`after-dispatch.md` に 3〜8 行の再説明がある。
  - `ready_wait_merge.sh` を「単独・`bash` 前置なし・バックグラウンド」で呼ぶ注意: `ready-merge`・`review-dialogue` §7・runbook「環境の前提」・runbook 7-2c の 4 か所。
  - `<根>` の定義段落: 6 か所。
  - `session-closeout` の「スクリプトがやっていること」と判定表: スクリプトの実装の写し。
  - 「push 前に流すコマンド」12 行: `ci.yml` の `test` ジョブのコピー。
  - 各スキルの「発動トリガー」節と英文の "Use this skill when:": frontmatter の `description` の写し。
- 原因 C3: 規則の正本をスクリプトに置いたが、スクリプトの出力が「次にやること」を自己説明していないため、文書が補っている。
- 原因 C4: 文書側の写しを検出する仕組みが、一部（見出し一覧・結果語・リンク）にしか無い。

### P3. 経緯・その場限りの制約が残る

- 現れ方: 手順書に issue 番号や実測値（`#90`・`#98`・`#31`・「実測では 201 件目以降…」・`after-dispatch.md` の「起動し直しかけ…例がある」）。偽陽性への対策の重ね書き（「迷ったら付けない」が 3 か所、起票前の重複確認が 3 種 + 2 段フォールバック、「ready の間は push しない」の例外の例外）。起きていない事態への備え（runbook「環境の前提」の「チェックインまで焚かれなくなったら…」など）。
- 原因 C5: 0021 は新しい経緯の追加を止める判断で、既存の掃除は #259 に回した。#259 は closed だが、残りが片付いていない。
- 原因 C6: 0021 の強制がレビュー側の LLM 判断（`standards.md`）頼みで、機械的に止まらない。
- 原因 C7: 偽陽性や事故が起きるたびに、その場の制約を足し、不要になっても外す契機が無い。

### P4. コードや CI で強制すべきことを、散文で指示している

- 現れ方（例）: 「rebase・amend・force-push はしない」、「AskUserQuestion を出さない」、「テストを skip・xfail・`noqa` で緑にしない」、公開リポの禁止語（CI に語リストはあるが散文でも繰り返す）。
- 原因 C8: 散文に書くほうが手軽で、hook・lint に移す導線が無い。
- 原因 C9: hook は `hooks.json` への新しい登録がスナップショットが作り直されるまで効かない。そのため、既にある登録の本体を広げる回避策が取られ、新しい強制を足しにくい。

### P5. 環境の制約への回避策が、コードベースに根を張る

- 現れ方: 各リポに置く中継スクリプト 2 本・`gen.py`・`check_relays.py`・`stale-relay`・`--plugin-root`。`tdd-seam-policy.sh` が 2 役を持ち、`pr-review-dispatch` と差し込みが重複している（コメントが「重複しても…」と自認）。「PR は bash の `gh api` で直接作る（python から呼ぶと拾われない）」を hook が毎回差し込む。
- 原因 C9（上と同じ）と、原因 C10: 許可ルールが固定パスを要するという制約を、仕組みで解かずに中継で受けた。

## 課題と解決方法

各行の ID は、問題の項目への対応を示す。

### 削除（D）

| ID | 課題 | 解決方法 | 問題 |
|---|---|---|---|
| D1 | 手順書の経緯の文（`create-ccw-session/SKILL.md:80` の「→ #90」、`session-closeout/SKILL.md` の #98 の段落・「#31」・「実測では 201 件目以降…」、`after-dispatch.md:15`） | 理由 1 文だけ残して削除。経緯は判断記録・research・issue に置く。T1 の後に行う | P3 |
| D2 | 4 スキルの「## 発動トリガー」節（description の写し。「dispatch して」と「払い出して」の旧名の二重書き） | 節を削除。description は枝ごとに 1 語へ | P2 |
| D3 | `review-dialogue/SKILL.md` 冒頭の英文 "Use this skill when…" が description の写し | 削除 | P2 |
| D4 | `issue-inventory`「この設計の理由」（約 2.5KB）が、手順を変えない理由と否定の列挙 | 理由は 1 文までにし、残りは判断記録へ | P1・P3 |
| D5 | `session-closeout` の「スクリプトがやっていること」と判定表の再説明 | 削除し、判定はスクリプトの出力に従うとだけ書く（意味の定義 3 語は残す） | P2 |
| D6 | runbook 7-2c 冒頭の「語彙:」行と `READY_MERGE_*` の説明が `ready_wait_merge.words` と二重 | 削除（CI が一致を検査していること自体が写しの証拠） | P2 |
| D7 | `<根>` の定義段落が 6 か所 | 各 1 行にし、版の食い違いの説明は README に任せる | P2 |
| D8 | counterpart の `call` / `rerun` 手順、`ready_wait_merge.sh` の呼び方、「CI は draft では回らない」の再説明 | 正本を 1 か所に決め、残りは 1 行のポインタ。T7 の I1 と合わせる | P2 |
| D9 | 環境が自分で拒否・訂正することの注意書き（「`/` 始まりの prompt は `create_session` が拒む」、gh のポーセリン・GraphQL が使えない） | 削除 | P3 |
| D10 | 起きていない事態への備え（runbook「環境の前提」の逐次型への切り替え、autoMode の散文ルール、MCP connector 警告） | 削除。必要なら research に既にある | P3 |
| D11 | `ready-merge` の「何をするか」「手動確認手順」がスクリプトの写し。前提表も README・`agent-headings.json` と三重 | 呼び方と禁則だけ残す | P2 |
| D12 | 偽陽性対策の重ね書き（「迷ったら付けない」の 3 重、起票前の重複確認 3 種 + 2 段フォールバック、runbook 修正側 4 の ready 中の push の例外） | 各 1 つの規則に畳む | P3 |
| D13 | 旧名の移行期間の分岐（`## 払い出しを止めるラベル` の旧名フォールバック、`former_headings`） | 利用側の移行を確かめてから撤去。**要確認** | P3 |

### スキルへ分離（S）

| ID | 課題 | 解決方法 | 問題 |
|---|---|---|---|
| S1 | `runbook.md`（70KB）に修正側・レビュー側・共通・結果表が同居 | `reviewer.md`・`fixer.md`・`round-close.md`（共通）・`merge-results.md`（7-2c）に分ける。ファイルを分ければ `runbook_section.py`・`check_runbook_section_calls.py`・逐語の見出し引用（15 か所以上）が要らなくなる | P1 |
| S2 | `retro-closeout` が `session-closeout` の手順 3〜6 のために 23KB 全体を読む | 着地先・起票基準・観察記録・重複確認・承認表（約 12KB）を `landing.md` に切り出し、両方が参照する | P1 |
| S3 | `create-ccw-session`（19KB）に引数・モデル・effort、フロー案、並行 PR 重なりが同居 | `create-session-args.md`（約 6KB）と `flow-proposal.md`（約 4KB）に分け、親の入口と手順を本体に残す | P1 |
| S4 | `issue-inventory`（14.7KB）に、該当するときだけ使う手順 6b と、ラベル無しモードが同居 | 別ファイルに分ける（ラベル無しモードは I5 で消える） | P1 |

### 機械的チェック（M）

| ID | 今の強制 | 解決方法 | 問題 |
|---|---|---|---|
| M1 | 0021 の経緯の混入を `standards.md`（LLM レビュー）が見る | CI で、追加行だけを検査する（`#\d{2,}`・日付・「実測」「以前は」）。「既存の文は触れない」という 0021 の方針と整合する。`standards.md` の該当節を削除 | P3 |
| M2 | 0007（テストがファイルの中身を regex で読まない）を `standards.md` が見る | テストコードを AST で検査する | P4 |
| M3 | 「push 前に流すコマンド」が `ci.yml` のコピー（手で同期） | `scripts/ci/check_all.sh` 1 本にして、CI と `docs/agents/review-dialogue.md` の両方が呼ぶ。契約の見出し `## push 前に流すコマンド` は残す | P2 |
| M4 | 「rebase・amend・force-push はしない」を散文で指示 | `claude/issue-*` での PreToolUse hook で deny | P4 |
| M5 | 「AskUserQuestion を出さない」を tdd 発動時の文面で指示 | dispatch された子での AskUserQuestion を hook で deny | P4 |
| M6 | 「skip・xfail・`noqa` で緑にしない」を散文で指示 | 追加行の `skip`・`xfail`・`noqa`・`type: ignore` を diff で検査 | P4 |
| M7 | 公開リポの禁止語を、README と 2 スキルの散文でも指示 | 語リストは CI の 1 か所に集約し、散文は 1 行に | P4 |

### Issue 化（I）

| ID | 課題 | 解決方法 | 問題 |
|---|---|---|---|
| I1 | `call` / `rerun` の説明が文書に散るのは、スクリプトの出力が自己説明的でないため | 各 `call` 行の直後に「次にやること」を出す（0018 の延長）。D8 の写しが要らなくなる | P2 |
| I2 | `ready_wait_merge` の結果語が 27 個、対応表が約 10KB | スクリプトが「次にやること」を出す、または `api-error` 系の語を統合する | P1・P2 |
| I3 | 「PR は bash の `gh api` で直接作る」を hook が毎回差し込む | `pr-review-dispatch` の検出側を直す | P5 |
| I4 | `tdd-seam-policy.sh` が 2 役で、`pr-review-dispatch` と差し込みが重複。コメントが経緯だらけ | 新しい登録が効く状態になったら分割する | P5 |
| I5 | `docs/agents/ccw-dispatch.md` に「`deferred` ラベルは未作成」とある。`issue-inventory` の「ラベル無しモード」はそのための分岐 | ラベルを作り、分岐を消す | P3 |
| I6 | 中継スクリプト 2 本・`gen.py`・`check_relays.py`・`stale-relay`・`--plugin-root` の仕組み | プラグイン側の仕組みで代替できるかを調べる（**要調査。可否は断定しない**） | P5 |
| I7 | 経緯が残っているのに #259 が closed | D1 の受け皿を決める（再オープンか新規）。0021 の例外にするかもここで決める | P3 |

**要確認（1 件）:** `retro-closeout` の `allowed-tools` にある `Skill(mattpocock-skills:writing-for-agents)` は、本文から呼ばれていない。上流の retro が使うなら正当で、使わないなら不要。

## 起票単位

| 単位 | 含む ID | 依存・注意 |
|---|---|---|
| T1 | M1 | 最優先。再肥大を止める。`standards.md` の 0021 節も消す |
| T2 | D1・I7 | T1 の後。0021 の例外にするかを決める |
| T3 | D2・D3・D7 | 定型の重複。機械的に直せる |
| T4 | D4・D5・D11 | スキルごとの写し・理由の削除 |
| T5 | D9・D10・D12 | no-op・備え・過剰な制約 |
| T6 | D6・I2 | 結果語と対応表。スクリプトと `.words` と runbook を一緒に変える |
| T7 | S1・D8・I1 | **範囲が大きい。先に `/grill-with-docs` で方針を詰める** |
| T8 | S2・S3・S4 | T7 と領域が被らない順に |
| T9 | M3 | |
| T10 | M2・M6・M7 | |
| T11 | M4・M5 | hook の登録の制約（C9）に注意 |
| T12 | I3・I4 | |
| T13 | I5 | S4 の「ラベル無しモード」の削除の前提 |
| T14 | D13 | 利用側の移行を確かめてから |
| T15 | I6 | **調査。先に `/grill-with-docs`** |

dispatch の割り当ては、`issue-inventory` で緊急度と重要度を見てから決める。領域が被るもの（T4・T5・T8 はどれも `skills/` の同じファイルを触る）は同時に dispatch しない。

## この文書のレビューで確かめてほしいこと

- 問題 → 原因 → 課題 → 解決方法の対応が欠けていないか（各 ID が 1 つ以上の問題に結びつき、各問題が 1 つ以上の ID で解かれているか）。
- 挙げた場所（ファイル・節・行）が、実際のファイルと一致しているか。
- 解決方法が、既存の判断（0001〜0022）と矛盾していないか。特に D1（0021）と M1。
- 起票単位が、領域の衝突なく独立に進められる粒度か。
- 見落としている重複・矛盾・no-op が無いか（上の「読んでいないもの」の範囲を含む）。
