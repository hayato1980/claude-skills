# エージェント向け文書の棚卸し: 問題・原因・課題・解決方法

調べたのは 2026-12-19。2026-12-20 に、`main` の `246435f` に合わせて記述と数値を直した。`/retro` の改善案を反映し続けた結果、手順書が肥大・歪曲していないかを、`writing-for-agents` の原則（常時ロードの節約・単一の正本・no-op の削除・段階的開示）で読んだ。**この文書は調べた結果と整理案で、手順書・スクリプト・hook・CI は変えていない。**

## 先に結論

- ルートの `CLAUDE.md` は 1 行（判断 0021 へのポインタ）で、`AGENTS.md` は無い。**肥大しているのは `plugins/dev-workflow/skills/` の手順書と、hook の差し込み文。**
- 手順書の合計は 136,912 バイト（約 137KB、17 ファイル）。うち `review-dialogue/runbook.md` が 47,274（35%）、`create-ccw-session/SKILL.md` が 11,776、`session-closeout/SKILL.md` が 10,967、`issue-inventory/SKILL.md` が 9,588、`review-dialogue/SKILL.md` が 8,394。数え方は「数え方」に書いた。
- 歪みの中心は、「規則の正本は 1 か所（スクリプト）に置き、文書に写さない」（[0008](../decisions/0008-counterpart-rule-lives-in-one-script.md)・[0010](../decisions/0010-dispatch-gate-lives-in-one-script.md)・[0018](../decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）と決めたのに、文書側に写しが残っていること。
- 経緯の掃除と、強制を `standards.md` から CI へ移すことは、0021 の現行版が決めている（I7）。手順書の経緯は見つけたら消し、追加行は CI（`scripts/ci/check_history_in_added_lines.py`）が止める。
- **今回の ID が止められるのは、経緯の再混入（M1）だけ。** 手順書に足すばかりで消す規律が無いこと・分ける規則が無いこと・外す契機が無いこと（C1・C2・C7）は、既存の ID では扱っていない。I8 として別に起票する。
- 起票単位は、片付いたものを除いて T4〜T8・T12〜T15 と調査 1 件が残る（番号は起票時のまま）。順序と衝突は「起票単位」に書いた。判断の変更を含むものは、基準表の「判断の新設・変更」に当たり、オーナーマージの対象になる。

## 数え方

- 手順書の範囲: `plugins/dev-workflow/skills/` 配下の `*.md` 全件（17 ファイル）。
  - 合計: `find plugins/dev-workflow/skills -name '*.md' -print0 | xargs -0 cat | wc -c` → 136,912（`review-dialogue/runbook.md` は 47,274）
  - 個別: `wc -c plugins/dev-workflow/skills/*/*.md`
- `<根>` の定義段落: `grep -n '^\*\*`<根>`\*\*' -r plugins/dev-workflow/skills` → 5 ファイル（`create-ccw-session/SKILL.md`・`child-review-dispatch.md`・`runbook.md`・`session-closeout/SKILL.md`・`retro-closeout/SKILL.md`）。`ready-merge/SKILL.md` は段落でなく文中の括弧で 1 回。
- runbook の節を逐語の見出しで引く呼び出し: `grep -rn 'runbook_section.py' plugins/dev-workflow/skills | wc -l` → 23 行。
- 結果語: `grep -vc '^#\|^$' plugins/dev-workflow/scripts/ready_wait_merge.words` → 24（全 29 行のうち先頭 5 行はコメント）。
- `ready_wait_merge.sh` の呼び方の注意（単独・`bash` 前置なし・バックグラウンド）: `grep -n '単独' plugins/dev-workflow/skills/*/*.md` → 5 行（`ready-merge/SKILL.md:13`・`review-dialogue/SKILL.md:108`・`review-dialogue/runbook.md` の 59・240・267 行）。
- 「Use this skill when」の行・「発動トリガー」節: `grep -rn 'Use this skill when\|発動トリガー' plugins/dev-workflow/skills` → 0 件（`804a1f2` が消した）。
- 利用側リポの状況は見えない。

## 調べ方と、確かめていないこと

- 読んだもの: `CLAUDE.md`、`plugins/dev-workflow/skills/` の全 `.md`、`docs/agents/*.md`、`docs/decisions/` の索引と 0021 の全文、0001〜0022 の「決めたこと」（先頭の数項目）、`README.md` の構成、`.github/workflows/ci.yml`、`hooks.json`、`tdd-seam-policy.sh`、`update-plugins.sh` の差し込み文の冒頭、runbook の主な節（全体の流れ・相手を引く・7-1・7-2c・修正側 4・環境の前提）。
- **読んでいないもの:** 各判断の「なぜか」「変えないもの」の節、`update-plugins.sh` の全文、`scripts/` と `tests/` の中身（一部を grep で確かめた）、runbook の読んでいない節。
- **no-op かどうかは、手順書を実際に走らせては確かめていない。** 読んだ内容からの判定。
- **レビューで直した点:** 行・個数・語数・範囲の誤りは、レビュー側の指摘を実物で確かめて直した。経緯は PR のスレッドにある。

## 問題と原因

### P1. 手順書が長く、必要な手順が埋もれる

- 現れ方: 1 つの文書に複数の役割と分岐が同居している。`retro-closeout` は `session-closeout` の手順 3〜6 に従うと書きながら、23KB 全体を読ませる。runbook は修正側・レビュー側・結果表（7-2c）が 1 ファイルで、`runbook_section.py` と `check_runbook_section_calls.py` と見出しの逐語引用 23 行で部分読みしている。
- 原因 C1: 改善案を足す経路はあるが、消す規律が無い（起票の基準は「足すもの」を絞るだけで、既存の文を減らす導線が無い）。
- 原因 C2: 文書を役割・分岐ごとに分ける規則が無く、`SKILL.md` に足され続ける。分けた先（`child-*.md`、`after-dispatch.md`）は一部にしか無い。

### P2. 同じ規則が複数の場所にある

- 現れ方（例）:
  - counterpart の `call` / `rerun` の手順: 正本は runbook「1. 相手を引く」。ほかに `session-closeout`・`create-ccw-session`・`child-review-dispatch.md`・`retro-closeout`・`after-dispatch.md` に再説明がある。**ただし 0008 は「`call` 行を呼んで同じコマンドを再実行する手順だけが prose に残る」と決めている**ので、この写しは決定どおりの形でもある（D8・I1）。
  - `ready_wait_merge.sh` の呼び方の注意: 5 行（数え方を参照。正本は runbook の 7-2b）。
  - `<根>` の定義: 5 つの段落と `ready-merge` の 1 文。
- 原因 C3: 規則の正本をスクリプトに置いたが、スクリプトの出力が「次にやること」を自己説明していないため、文書が補っている。
- 原因 C4: 文書側の写しを検出する仕組みが、一部（見出し一覧・結果語・リンク）にしか無い。

### P3. 経緯・その場限りの制約が残る

- 現れ方: 偽陽性への対策の重ね書き（「迷ったら付けない」が 3 か所、起票前の重複確認が 3 種 + 2 段フォールバック、「ready の間は push しない」の例外の例外）。起きていない事態への備え（runbook「環境の前提」の「チェックインまで焚かれなくなったら…」など）。
- 原因 C5（解消済み）: 0021 は「手順書・差し込み文に残る経緯は、見つけた書き換えのついでに消す」と定めた（`docs/decisions/0021-skill-docs-do-not-carry-history.md`「既存の経緯」）。
- 原因 C6（解消済み）: 0021 の強制は CI の追加行検査（`scripts/ci/check_history_in_added_lines.py`、`check_all.sh` の 1 項目）で、`review-dialogue/standards.md` に項目は無い。
- 原因 C7: 偽陽性や事故が起きるたびに、その場の制約を足し、不要になっても外す契機が無い。

### P4. コードや CI で強制できることを、散文で指示している

- 現れ方（例）: 「rebase・amend・force-push はしない」、「AskUserQuestion を出さない」、テストの検査（0007）を LLM レビューが見ている。
- 原因 C8: 散文に書くほうが手軽で、hook・lint に移す導線が無い。
- 原因 C9: hook は `hooks.json` への新しい登録がスナップショットが作り直されるまで効かない。そのため、既にある登録の本体を広げる回避策が取られ、新しい強制を足しにくい。

### P5. 環境の制約への回避策が、コードベースに根を張る

- 現れ方: 各リポに置く中継スクリプト 2 本・`gen.py`・`check_relays.py`・`stale-relay`・`--plugin-root`（[0017](../decisions/0017-relays-are-generated-and-merge-gate-takes-plugin-root.md)）。`tdd-seam-policy.sh` が 2 役を持ち、`pr-review-dispatch` と差し込みが重複している（コメントが「重複しても…」と自認）。「PR は bash の `gh api` で直接作る（python から呼ぶと拾われない）」を hook が毎回差し込む。
- 原因 C9（上と同じ）と、原因 C10: 許可ルールが固定パスを要するという制約を、仕組みで解かずに中継で受けた。

## 課題と解決方法

各行の最後の列は、問題（P）への対応。

### 削除（D）

| ID | 課題 | 解決方法 | 問題 |
|---|---|---|---|
| D1 | **解消済み。** 手順書: `grep -rnE '#[0-9]+' plugins/dev-workflow/skills` に残るのは例示の番号（`create-ccw-session/SKILL.md`・`create-session-args.md`・`session-closeout/landing.md`）だけで、`after-dispatch.md` の「例がある」も無い（`c54c83d`）。差し込み文: `plugins/dev-workflow/hooks/impl/update-plugins.sh` の出力する文に issue 番号は無く、「#234」は 6 行目と 21 行目のコメントにだけ残る（0021 はスクリプトのコメントを対象外とする） | 対応不要 | P3 |
| D2 | **解消済み。** `grep -rn '発動トリガー' plugins/dev-workflow/skills` が 0 件。`804a1f2` | 対応不要 | P2 |
| D3 | **解消済み。** `grep -rn 'Use this skill when' plugins/dev-workflow/skills` が 0 件。`804a1f2` | 対応不要 | P2 |
| D4 | `issue-inventory`「この設計の理由」（約 2.5KB）が、手順を変えない理由と否定の列挙 | 理由は 1 文までにし、残りは判断記録へ | P1・P3 |
| D5 | **解消済み。** `session-closeout/SKILL.md` に「スクリプトがやっていること」の節は無い（`grep -rn 'スクリプトがやっていること' plugins/dev-workflow/skills` が 0 件。`c54c83d`） | 対応不要 | P2 |
| D6 | runbook 7-2c 冒頭の「語彙:」行と `READY_MERGE_*` の説明が `ready_wait_merge.words` と二重 | 削除する。**ただし `scripts/ci/check_ready_wait_merge_words.py` の `vocabulary_line()` は「語彙:」行が無いと `ValueError` になり、この検査は `ci.yml` で走る。** 検査スクリプト（と `SECTION_HEADING`・`--runbook`）、`ci.yml`、テストも同時に直す。7-2c は S1 で移るので、T7 の後に行う | P2 |
| D7 | `<根>` の定義が 5 つの段落と 1 文 | 各 1 行にし、版の食い違いの説明は README に任せる | P2 |
| D8 | 再説明の統合。(a) `ready_wait_merge.sh` の呼び方の注意と「CI は draft では回らない」: 正本を 1 か所に決め、残りは 1 行のポインタ。(b) counterpart の `call` / `rerun` 手順: **0008 が prose に残すと決めた部分**なので、I1 と一緒に 0008 の該当項目を変える | (a) は通常の削除。(b) は I1 とセット（T7） | P2 |
| D9 | 環境が自分で拒否・訂正することの注意書き。`create-ccw-session/SKILL.md:150` の「`/` 始まりの prompt は `create_session` が拒む」、gh のポーセリン・GraphQL が使えないという説明 | 該当の文を削除。**判断との照合:** 0014 が「`create_session` は `/` で始まる prompt を拒む」という理由を持つので、理由の正本は 0014 に残り、0014 は直さない。0012 は「`gh api` の呼び方だけを書く」と決めているので、使えない理由の説明を消しても矛盾しない | P3 |
| D10 | 起きていない事態への備え（runbook「環境の前提」の逐次型への切り替え、autoMode の散文ルール、MCP connector 警告） | 削除。必要なら research に既にある | P3 |
| D11 | `ready-merge` の「何をするか」「手動確認手順」がスクリプトの写し。前提表も README・`agent-headings.json` と三重 | 呼び方と禁則だけ残す | P2 |
| D12 | 偽陽性対策の重ね書き（「迷ったら付けない」の 3 重、起票前の重複確認 3 種 + 2 段フォールバック、runbook 修正側 4 の ready 中の push の例外） | 各 1 つの規則に畳む | P3 |
| D13 | 旧名の移行期間の分岐（`## 払い出しを止めるラベル` の旧名フォールバック、`former_headings`） | 利用側の移行を確かめてから撤去。**要確認** | P3 |

### スキルへ分離（S）

| ID | 課題 | 解決方法 | 問題 |
|---|---|---|---|
| S1 | `runbook.md`（47,274 バイト）に修正側・レビュー側・共通・結果表が同居 | `reviewer.md`・`fixer.md`・`round-close.md`（共通）・`merge-results.md`（7-2c）に分ける。**節を読む仕組みを使う箇所は SKILL だけではない:** `scripts/pr_creation/__main__.py`（hook の差し込み。`read_section` を import）、`scripts/ci/check_ready_wait_merge_words.py`、`tests/test_hooks.py`。分割ではこれらの参照先も直す。分ければ `check_runbook_section_calls.py` と逐語の見出し引用（23 行）は要らなくなる | P1 |
| S2 | **解消済み。** `session-closeout/landing.md` があり、`retro-closeout/SKILL.md` と `session-closeout/SKILL.md` が参照する（`503a7f5`） | 対応不要 | P1 |
| S3 | **解消済み。** `create-ccw-session/create-session-args.md`・`flow-proposal.md` があり、`SKILL.md` が参照する（`503a7f5`） | 対応不要 | P1 |
| S4 | **解消済み。** `issue-inventory/no-label-mode.md`・`observations.md` があり、`SKILL.md` が参照する（`503a7f5`）。ラベル無しモードは消していない | 対応不要 | P1 |

### 機械的チェック（M）

| ID | 今の強制 | 解決方法 | 問題 |
|---|---|---|---|
| M1 | **解消済み。** 追加行だけを CI が検査する（`scripts/ci/check_history_in_added_lines.py`、`c155b63`。`check_all.sh` が呼ぶ）。同じ文が削除側にもある移動行は見ず、例示の番号 `#683` などは止めない。`review-dialogue/standards.md` に項目は無い | 対応不要 | P3 |
| M2 | **解消済み。** 追加・変更したテストを AST で検査する（`scripts/ci/check_test_file_reads.py`、`d75cca1`。`check_all.sh` が呼ぶ）。0007 の冒頭の引用ブロックが改めた「効かせ方」を正とする | 対応不要 | P4 |
| M3 | **解消済み。** 検査の一覧は `scripts/ci/check_all.sh` にだけあり、`.github/workflows/ci.yml` と `docs/agents/review-dialogue.md`「## push 前に流すコマンド」が同じ 1 本を呼ぶ | 対応不要 | P2 |
| M4 | 「rebase・amend・force-push はしない」を散文で指示 | `claude/issue-*` での PreToolUse hook で deny。**0001 の「hook では止めない」（同じリポの hook はレビュー用の子も読む）に当たるかを確かめる。** レビュー側は push しないので、止める対象を push 系に限れば当たらない見込み | P4 |
| M5 | 「AskUserQuestion を出さない」を tdd 発動時の文面で指示（0009） | dispatch された子での AskUserQuestion を hook で deny。**レビュー側も同じブランチ名で動くので、レビュー側にも効くことを確かめる**（0001 の注意）。0009 の手順の本文（`child-tdd-seam.md`）も直す | P4 |

**M6・M7 は取り下げた**（レビューの指摘を実物で確かめた結果）。

- 旧 M6（`skip`・`xfail`・`noqa`・`type: ignore` の追加行検査）: このリポ自身の `tests/` と `.github/actions/` に `type: ignore`・`noqa` の正当な使い方が 15 行ある。元の散文（`runbook.md:402`）が止めているのは「黙らせて緑にする」使い方だけで、一律の検査は正当な使い方を拒む。さらに、この散文は利用側リポで直す修正側への指示で、このリポの CI は利用側に届かない。**散文のまま残す。**
- 旧 M7（公開リポの禁止語）: 語リストは `ci.yml` の 1 か所だけで、`docs/agents/review-dialogue.md` も「語の一覧はそこにだけ置く」。README・`session-closeout`・`retro-closeout` の散文は、固定語でなく「非公開リポの名前・業務ドメインの語」という分類を、コミットメッセージ・PR 本文・コメント・起票に当てる指示で、このリポの `git grep` からは見えない。**散文のまま残す。**

### Issue 化（I）

| ID | 課題 | 解決方法 | 問題 |
|---|---|---|---|
| I1 | `call` / `rerun` の説明が文書に散るのは、スクリプトの出力が自己説明的でないため | 各 `call` 行の直後に「次にやること」を出す（0018 の延長）。D8(b) の写しが要らなくなる。**0008 の「手順だけが prose に残る」を変える判断の更新を伴う** | P2 |
| I2 | `ready_wait_merge` の結果語が 24 個、対応表が約 10KB | スクリプトが「次にやること」を出す、または `api-error` 系の語を統合する | P1・P2 |
| I3 | 「PR は bash の `gh api` で直接作る」を hook が毎回差し込む | `pr-review-dispatch` の検出側を直す | P5 |
| I4 | `tdd-seam-policy.sh` が 2 役で、`pr-review-dispatch` と差し込みが重複。コメントが経緯だらけ | 新しい登録が効く状態になったら分割する | P5 |
| I5 | **解消済み。** `docs/agents/ccw-dispatch.md` の `deferred` の行に「ラベルは未作成」は無い（`1bb9a90`） | 対応不要 | P3 |
| I6 | 中継スクリプト 2 本・`gen.py`・`check_relays.py`・`stale-relay`・`--plugin-root` の仕組み | プラグイン側の仕組みで代替できるかを調べる（**要調査。可否は断定しない**）。**0017 を取り消す・置き換える判断を伴う** | P5 |
| I7 | **解消済み。** (a) 既存の経緯: 0021「既存の経緯」が「見つけた書き換えのついでに消す」と定めた。(b) 受け皿: 一括の掃除をしないので不要。(c) hook の差し込み文: 0021「対象」に含まれる（`plugins/*/hooks/` と `plugins/*/scripts/pr_creation/`）。(d) 強制の手段: 0021「効かせ方」が CI の追加行検査に改め、0007 も AST 検査に改めた（`docs/decisions/0021-skill-docs-do-not-carry-history.md`・`0007-*.md` の冒頭の引用ブロック） | 対応不要 | P3・P4 |
| I8 | C1・C2・C7 への手当てが無い。改善案を足す経路はあるが、消す規律・分ける規則・外す契機が無く、掃除（T4〜T8）をしても再び肥大する | 起票・承認の流れで「足す文に対して消す文を示す」「手順書の長さに上限を置き、超えたら分ける」を求めるか、棚卸しを定期に回すかを決める。**案の段階。先に `/grill-with-docs`** | P1・P3 |

## 原因ごとの手当て

各原因に、どの ID が手当てをするかを対応させた。「未対応」は、今回の ID では扱わない。

| 原因 | 手当て |
|---|---|
| C1 消す規律が無い | I8（案の段階） |
| C2 分ける規則が無い | S1〜S4 は個別の分離だけ。規則は I8 |
| C3 スクリプトの出力が自己説明的でない | I1・I2 |
| C4 写しを検出する仕組みが一部だけ | M3 は解消済み（`check_all.sh`）。ほかの写しは検出しない（未対応） |
| C5 0021 の範囲と受け皿 | 解消済み（I7） |
| C6 強制が LLM レビュー頼み | 解消済み（M1・M2） |
| C7 外す契機が無い | I8（案の段階） |
| C8 hook・lint に移す導線が無い | M4・M5（M3 は解消済み）。導線そのものは I8 の検討に含める |
| C9 hook の新しい登録が効かない | I4（解消できる時点で分割）。制約自体は直せない |
| C10 許可ルールが固定パスを要する | I6（調査） |

## 判断との照合

0001〜0022 の「決めたこと」を読んで、各 ID が既存の判断と矛盾しないかを見た（「なぜか」「変えないもの」の節は全部は読んでいない）。

| ID | 関係する判断 | 結果 |
|---|---|---|
| M1 | 0021 | 解消済み（I7）。0020 が決めた差し込み文の文言を変えるときは 0020 も確かめる |
| D5・D8(a) | 0008・0010 | 「写さない」の方向と一致。変更不要 |
| D8(b)・I1 | 0008・0018 | 0008 の「手順だけが prose に残る」を変える。判断の更新が要る |
| D9 | 0012・0014 | 矛盾しない。理由の正本は 0014 に残る |
| M2 | 0007 | 解消済み。範囲は追加・変更したテストに限る |
| M4・M5 | 0001（hook では止めない）・0009 | 子のレビュー側にも効くかを確かめる。M5 は 0009 の手順の本文も直す |
| I3・I4 | 0009・0017 | `tdd-seam-policy` は 0009 の入口。登録名は変えられない（C9） |
| I6 | 0017 | 取り消し・置き換えの判断が要る |
| S1〜S4 | 0010・0013・0014 | 「本文は gate を流すだけ」「prompt は 1 文」などの決定は、分けても保たれる |

## 起票単位

| 単位 | 要約 | 含む ID |
|---|---|---|
| T4 | `<根>` の定義の段落を 1 行にする | D7 |
| T5 | スキルごとの写しと理由を消す（`issue-inventory`・`ready-merge`） | D4・D11 |
| T6 | no-op・備え・過剰な制約を消す | D9・D10・D12 |
| T7 | runbook を役割ごとのファイルに分け、`call` / `rerun` の説明をスクリプトの出力へ移す（判断 0008 の更新を含む）。**範囲が大きい。先に `/grill-with-docs`** | S1・D8・I1 |
| T8 | `ready_wait_merge` の結果語の語彙行と対応表を整理する（検査スクリプト・`ci.yml`・テストも直す） | D6・I2 |
| T12 | hook で `rebase`・`force-push`・AskUserQuestion を止める | M4・M5 |
| T13 | hook の検出の取りこぼしと 2 役を直す | I3・I4 |
| T14 | 旧名の移行期間の撤去 | D13 |
| T15 | 手順書を足すばかりにしない規律（消す・分ける・外す）を決める。**先に `/grill-with-docs`** | I8 |
| （調査） | 中継の仕組みをプラグイン側で代替できるか調べる。**先に `/grill-with-docs`** | I6 |

### 依存と衝突

同じファイルを触るもの・順序が決まっているものを書く。同時に dispatch しない。

| 関係 | 理由 |
|---|---|
| T6 と T7 | D10・D12 が runbook「環境の前提」と修正側 4 を変え、S1 がそこを分割する。T6 の runbook 部分は T7 の後 |
| T7 → T8 | 7-2c が移る。`check_ready_wait_merge_words.py` の `SECTION_HEADING` と `--runbook` を両方が変える |
| T7 と T13 | `scripts/pr_creation/` を両方が触る（T7 は `read_section` の参照先、T13 は `tdd-seam-policy.sh` が呼ぶ `render`） |
| T12 と T13 | `tdd-seam-policy.sh` の AskUserQuestion の文面を M5 が置き換え、I4 がファイルを分割する |
| T14 | `agent-headings.json` のみ。独立 |
| T15 → T4〜T8 | 掃除の後に同じ肥大を繰り返さないための規律。決定が先なら掃除の範囲が決まる |

## 要確認だった項目の結論

`retro-closeout` の `allowed-tools` にある `Skill(mattpocock-skills:writing-for-agents)`: 上流 `mattpocock-skills` の `retro/SKILL.md` が手順 1 で「Call the Skill tool with `writing-for-agents`」と書いている。`retro-closeout` は上流の `retro` を読んで従うので、**必要で no-op ではない。変更しない。**
