# エージェント向け文書の棚卸し: 問題・原因・課題・解決方法

調べたのは 2026-12-19。`/retro` の改善案を反映し続けた結果、手順書が肥大・歪曲していないかを、`writing-for-agents` の原則（常時ロードの節約・単一の正本・no-op の削除・段階的開示）で読んだ。**この文書は調べた結果と整理案で、手順書・スクリプト・hook・CI は変えていない。**

## 先に結論

- ルートの `CLAUDE.md` は 1 行（判断 0021 へのポインタ）で、`AGENTS.md` は無い。**肥大しているのは `plugins/dev-workflow/skills/` の手順書と、hook の差し込み文。**
- 手順書の合計は 176,560 バイト（約 177KB）。うち `review-dialogue/runbook.md` が 70,606（40%）、`session-closeout/SKILL.md` が 23,320、`create-ccw-session/SKILL.md` が 19,444、`issue-inventory/SKILL.md` が 14,728、`review-dialogue/SKILL.md` が 13,430。数え方は「数え方」に書いた。
- 歪みの中心は、「規則の正本は 1 か所（スクリプト）に置き、文書に写さない」（[0008](../decisions/0008-counterpart-rule-lives-in-one-script.md)・[0010](../decisions/0010-dispatch-gate-lives-in-one-script.md)・[0018](../decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）と決めたのに、文書側に写しが残っていること。
- 経緯の掃除と、強制を `standards.md` から CI へ移すことは、どちらも 0021 の範囲・方針に触れる。**判断の変更になるので、先に I7 で決める。**
- **今回の ID が止められるのは、経緯の再混入（M1）だけ。** 手順書に足すばかりで消す規律が無いこと・分ける規則が無いこと・外す契機が無いこと（C1・C2・C7）は、既存の ID では扱っていない。I8 として別に起票する。
- 起票単位 15 件（T1〜T15）と調査 1 件に分けた。順序と衝突は「起票単位」に書いた。判断の変更を含むものは、基準表の「判断の新設・変更」に当たり、オーナーマージの対象になる。

## 数え方

- 手順書の範囲: `plugins/dev-workflow/skills/` 配下の `*.md` 全件（12 ファイル）。
  - 合計: `find plugins/dev-workflow/skills -name '*.md' -print0 | xargs -0 cat | wc -c` → 176,560
  - 個別: `wc -c plugins/dev-workflow/skills/*/*.md`
- `<根>` の定義段落: `grep -n '^\*\*`<根>`\*\*' -r plugins/dev-workflow/skills` → 5 ファイル（`create-ccw-session/SKILL.md`・`child-review-dispatch.md`・`runbook.md`・`session-closeout/SKILL.md`・`retro-closeout/SKILL.md`）。`ready-merge/SKILL.md` は段落でなく文中の括弧で 1 回。
- runbook の節を逐語の見出しで引く呼び出し: `grep -rn 'runbook_section.py' plugins/dev-workflow/skills | wc -l` → 23 行。
- 結果語: `grep -vc '^#\|^$' plugins/dev-workflow/scripts/ready_wait_merge.words` → 24（全 27 行のうち先頭 3 行はコメント）。
- `ready_wait_merge.sh` の呼び方の注意（単独・`bash` 前置なし・バックグラウンド）: `grep -n '単独' plugins/dev-workflow/skills/*/*.md` で、`ready-merge/SKILL.md`・`review-dialogue/SKILL.md`（§7 の 2 項目）・runbook の 7-2a・7-2b・7-2c の表の 1 行・「使うツール」・「環境の前提」に出る。
- 「Use this skill when」の行: `grep -n '^Use this skill when' plugins/dev-workflow/skills/*/SKILL.md` → 6 スキルすべて。英文は 3 つ（`create-ccw-session`・`ready-merge`・`review-dialogue`）、日本語は 3 つ（`issue-inventory`・`retro-closeout`・`session-closeout`）。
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
  - `ready_wait_merge.sh` の呼び方の注意: 6 か所以上（数え方を参照）。
  - `<根>` の定義: 5 つの段落と `ready-merge` の 1 文。
  - `session-closeout` の「スクリプトがやっていること」と判定表: スクリプトの実装の写し。
  - 「push 前に流すコマンド」12 行: `ci.yml` の `test` ジョブのコピー。**すでにずれている**（`ci.yml` にある `check_absolute_paths.py` が `docs/agents/review-dialogue.md` の一覧に無い）。
  - 各スキルの「発動トリガー」節と、6 スキルの "Use this skill when:" 行: frontmatter の `description` の写し。
- 原因 C3: 規則の正本をスクリプトに置いたが、スクリプトの出力が「次にやること」を自己説明していないため、文書が補っている。
- 原因 C4: 文書側の写しを検出する仕組みが、一部（見出し一覧・結果語・リンク）にしか無い。

### P3. 経緯・その場限りの制約が残る

- 現れ方: 手順書に issue 番号や実測値（`#90`・`#98`・`#31`・「実測では 201 件目以降…」・`after-dispatch.md` の「起動し直しかけ…例がある」）。SessionStart の差し込み文（`update-plugins.sh` の版の食い違い通知）にも「（#234）」。偽陽性への対策の重ね書き（「迷ったら付けない」が 3 か所、起票前の重複確認が 3 種 + 2 段フォールバック、「ready の間は push しない」の例外の例外）。起きていない事態への備え（runbook「環境の前提」の「チェックインまで焚かれなくなったら…」など）。
- 原因 C5: 0021 は新しい経緯の追加を止める判断で、既存の掃除は #259 に回した。**#259 の範囲は review-dialogue の `runbook.md` だけ**（「環境の前提」を外へ移し、runbook の中の経緯を寄せる。closed / completed）。`create-ccw-session`・`session-closeout`・`after-dispatch.md` の経緯は、片付いていないのではなく、受け皿が一度も無かった。
- 原因 C6: 0021 の強制がレビュー側の LLM 判断（`standards.md`）頼みで、機械的に止まらない。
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
| D1 | 経緯の文。手順書: `create-ccw-session/SKILL.md:80` の「→ #90」、`session-closeout/SKILL.md` の #98 の段落・「#31」・「実測では 201 件目以降…」、`after-dispatch.md:15`。差し込み文: `update-plugins.sh:118` の「（#234）」 | 理由 1 文だけ残して削除。経緯は判断記録・research・issue に置く。**手順書以外（hook の差し込み文）を 0021 の対象に含めるか、既存を一括で掃除してよいかは I7 で決める** | P3 |
| D2 | 4 スキルの「## 発動トリガー」節（description の写し。「dispatch して」と「払い出して」の旧名の二重書き） | 節を削除。description は枝ごとに 1 語へ | P2 |
| D3 | 6 スキルの "Use this skill when:" 行（description の写し。英文 3・日本語 3） | 6 行とも削除 | P2 |
| D4 | `issue-inventory`「この設計の理由」（約 2.5KB）が、手順を変えない理由と否定の列挙 | 理由は 1 文までにし、残りは判断記録へ | P1・P3 |
| D5 | `session-closeout` の「スクリプトがやっていること」と判定表の再説明 | 削除し、判定はスクリプトの出力に従うとだけ書く（意味の定義 3 語は残す）。0008・0010 の方向と一致するので判断の変更は要らない | P2 |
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
| S1 | `runbook.md`（70,606 バイト）に修正側・レビュー側・共通・結果表が同居 | `reviewer.md`・`fixer.md`・`round-close.md`（共通）・`merge-results.md`（7-2c）に分ける。**節を読む仕組みを使う箇所は SKILL だけではない:** `scripts/pr_creation/__main__.py`（hook の差し込み。`read_section` を import）、`scripts/ci/check_ready_wait_merge_words.py`、`tests/test_hooks.py`。分割ではこれらの参照先も直す。分ければ `check_runbook_section_calls.py` と逐語の見出し引用（23 行）は要らなくなる | P1 |
| S2 | `retro-closeout` が `session-closeout` の手順 3〜6 のために 23KB 全体を読む | 着地先・起票基準・観察記録・重複確認・承認表（約 12KB）を `landing.md` に切り出し、両方が参照する | P1 |
| S3 | `create-ccw-session`（19KB）に引数・モデル・effort、フロー案、並行 PR 重なりが同居 | `create-session-args.md`（約 6KB）と `flow-proposal.md`（約 4KB）に分け、親の入口と手順を本体に残す | P1 |
| S4 | `issue-inventory`（14.7KB）に、該当するときだけ使う手順 6b とラベル無しモードが同居 | 別ファイルに分ける。**ラベル無しモードは利用側リポのための分岐（SKILL が「repo 非依存。…無ければ劣化して動く」と書く）なので、消さずに分離だけ行う** | P1 |

### 機械的チェック（M）

| ID | 今の強制 | 解決方法 | 問題 |
|---|---|---|---|
| M1 | 0021 の経緯の混入を `standards.md`（LLM レビュー）が見る | CI で、追加行だけを検査する。**検出の定義を 0021 に合わせる:** 検出するのは issue・PR への参照（`→ #NNN`・`（#NNN）` の形）、日付つきの実測値、「以前は」「〜で見つかった」「例がある」。「実測」だけでは検出しない（0021 が許す理由の 1 文に当たる。例: `runbook.md:101`）。日付入りファイル名の research リンクは対象外。**組み合わせの問題:** 例示の番号（`create-ccw-session/SKILL.md` の `#683`、`session-closeout/SKILL.md` の `#1601`、`issue-inventory/SKILL.md` の `#729`・`#195`）は、T7・T8 でファイルを分けると追加行になって当たる。先に例示を `#<番号>` の形へ置き換えるか、移動した行を差分の移動検出で除く。**0021 の「効かせ方」が `standards.md` を強制手段として名指ししているので、`standards.md` の該当節を消すなら 0021 の書き換えも要る（I7）** | P3 |
| M2 | 0007（テストがファイルの中身を regex で読まない）を `standards.md` が見る | テストコードを AST で検査する。**範囲は追加・変更したテストだけ**（0007 は「既存のテストは、触るときに移す。新しく書くテストからは禁止する」）。0007 の「効かせ方」が `standards.md` を名指ししているので、書き換えも要る（I7 と同じ形） | P4 |
| M3 | 「push 前に流すコマンド」が `ci.yml` のコピーで、**すでにずれている**（`check_absolute_paths.py` が一覧に無い） | `scripts/ci/check_all.sh` 1 本にして、CI と `docs/agents/review-dialogue.md` の両方が呼ぶ。契約の見出し `## push 前に流すコマンド` は残す。**ずれが現に起きているので、機械的チェックの中で優先度が高い** | P2 |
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
| I5 | `docs/agents/ccw-dispatch.md:11` の `deferred` の行に「（ラベルは未作成）」とあるが、**ラベルは既にある**（`gh api repos/hayato1980/claude-skills/labels` で確認） | 古い記述を直す。`issue-inventory` の「ラベル無しモード」は利用側リポのための分岐なので、ラベルの有無では消さない | P3 |
| I6 | 中継スクリプト 2 本・`gen.py`・`check_relays.py`・`stale-relay`・`--plugin-root` の仕組み | プラグイン側の仕組みで代替できるかを調べる（**要調査。可否は断定しない**）。**0017 を取り消す・置き換える判断を伴う** | P5 |
| I7 | 0021 の範囲と方針の決定。**この文書で「0021 の例外にするか」を決める場所はここだけ。** 決めるのは次の 4 点: (a) 既存の経緯を一括で掃除してよいか（0021 は「既存の文は一括で書き換えない。別 issue で」）。(b) 受け皿は #259 の再オープンか新規か（#259 の範囲は runbook だけ）。(c) hook の差し込み文（`update-plugins.sh` の「#234」）を対象に含めるか。(d) 強制の手段を `standards.md` から CI（M1・M2）へ移し、0021 と 0007 の「効かせ方」を書き換えるか | 判断記録を更新する issue にする。D1・M1・M2 の前提 | P3・P4 |
| I8 | C1・C2・C7 への手当てが無い。改善案を足す経路はあるが、消す規律・分ける規則・外す契機が無く、掃除（T3〜T9）をしても再び肥大する | 起票・承認の流れで「足す文に対して消す文を示す」「手順書の長さに上限を置き、超えたら分ける」を求めるか、棚卸しを定期に回すかを決める。**案の段階。先に `/grill-with-docs`** | P1・P3 |

## 原因ごとの手当て

各原因に、どの ID が手当てをするかを対応させた。「未対応」は、今回の ID では扱わない。

| 原因 | 手当て |
|---|---|
| C1 消す規律が無い | I8（案の段階） |
| C2 分ける規則が無い | S1〜S4 は個別の分離だけ。規則は I8 |
| C3 スクリプトの出力が自己説明的でない | I1・I2 |
| C4 写しを検出する仕組みが一部だけ | M3（push 前の一覧のずれ）。ほかの写しは検出しない（未対応） |
| C5 0021 の範囲と受け皿 | I7 |
| C6 強制が LLM レビュー頼み | M1・M2（I7 の決定が前提） |
| C7 外す契機が無い | I8（案の段階） |
| C8 hook・lint に移す導線が無い | M4・M5・M3。導線そのものは I8 の検討に含める |
| C9 hook の新しい登録が効かない | I4（解消できる時点で分割）。制約自体は直せない |
| C10 許可ルールが固定パスを要する | I6（調査） |

## 判断との照合

0001〜0022 の「決めたこと」を読んで、各 ID が既存の判断と矛盾しないかを見た（「なぜか」「変えないもの」の節は全部は読んでいない）。

| ID | 関係する判断 | 結果 |
|---|---|---|
| D1・M1 | 0021 | 判断の変更が要る（I7）。0020 が決めた差し込み文の文言を変えるときは 0020 も確かめる |
| D5・D8(a) | 0008・0010 | 「写さない」の方向と一致。変更不要 |
| D8(b)・I1 | 0008・0018 | 0008 の「手順だけが prose に残る」を変える。判断の更新が要る |
| D9 | 0012・0014 | 矛盾しない。理由の正本は 0014 に残る |
| M2 | 0007 | 範囲を追加・変更したテストに限る。「効かせ方」の書き換えが要る（I7） |
| M4・M5 | 0001（hook では止めない）・0009 | 子のレビュー側にも効くかを確かめる。M5 は 0009 の手順の本文も直す |
| I3・I4 | 0009・0017 | `tdd-seam-policy` は 0009 の入口。登録名は変えられない（C9） |
| I6 | 0017 | 取り消し・置き換えの判断が要る |
| S1〜S4 | 0010・0013・0014 | 「本文は gate を流すだけ」「prompt は 1 文」などの決定は、分けても保たれる |

## 起票単位

| 単位 | 要約 | 含む ID |
|---|---|---|
| T1 | 0021 と 0007 の強制を CI に移す前提を決める（判断の更新） | I7 |
| T2 | 経緯の混入を CI で止める（追加行のみ）。例示の番号の置換を含む | M1（と、T1 で決めた 0021 の更新） |
| T3 | 手順書の経緯を掃除する（`create-ccw-session`・`session-closeout`・`after-dispatch.md`・差し込み文） | D1 |
| T4 | 定型の重複を消す（発動トリガー節・"Use this skill when:" 行・`<根>` の段落） | D2・D3・D7 |
| T5 | スキルごとの写しと理由を消す（`issue-inventory`・`session-closeout`・`ready-merge`） | D4・D5・D11 |
| T6 | no-op・備え・過剰な制約を消す | D9・D10・D12 |
| T7 | runbook を役割ごとのファイルに分け、`call` / `rerun` の説明をスクリプトの出力へ移す（判断 0008 の更新を含む）。**範囲が大きい。先に `/grill-with-docs`** | S1・D8・I1 |
| T8 | `ready_wait_merge` の結果語の語彙行と対応表を整理する（検査スクリプト・`ci.yml`・テストも直す） | D6・I2 |
| T9 | `session-closeout`・`create-ccw-session`・`issue-inventory` を分ける | S2・S3・S4 |
| T10 | push 前のコマンドを共有スクリプトにする。**すでにずれているので早めに** | M3 |
| T11 | テストの検査を AST にする（追加・変更分のみ） | M2 |
| T12 | hook で `rebase`・`force-push`・AskUserQuestion を止める | M4・M5 |
| T13 | hook の検出の取りこぼしと 2 役を直す | I3・I4 |
| T14 | 古い記述の訂正（`deferred` の行）と、旧名の移行期間の撤去 | I5・D13 |
| T15 | 手順書を足すばかりにしない規律（消す・分ける・外す）を決める。**先に `/grill-with-docs`** | I8 |
| （調査） | 中継の仕組みをプラグイン側で代替できるか調べる。**先に `/grill-with-docs`** | I6 |

### 依存と衝突

同じファイルを触るもの・順序が決まっているものを書く。同時に dispatch しない。

| 関係 | 理由 |
|---|---|
| T1 → T2・T3 | 範囲と手段の決定が前提 |
| T2 → T7・T9 | 先に例示の番号を置換しないと、分割で移した行が追加行になって M1 に当たる |
| T3 と T4 | どちらも `create-ccw-session/SKILL.md`・`session-closeout/SKILL.md` の同じ節を触る |
| T6 と T7 | D10・D12 が runbook「環境の前提」と修正側 4 を変え、S1 がそこを分割する。T6 の runbook 部分は T7 の後 |
| T7 → T8 | 7-2c が移る。`check_ready_wait_merge_words.py` の `SECTION_HEADING` と `--runbook` を両方が変える |
| T7 と T13 | `scripts/pr_creation/` を両方が触る（T7 は `read_section` の参照先、T13 は `tdd-seam-policy.sh` が呼ぶ `render`） |
| T2・T10・T11 | どれも `ci.yml` を触る。T2 と T11 は `standards.md` も触る |
| T12 と T13 | `tdd-seam-policy.sh` の AskUserQuestion の文面を M5 が置き換え、I4 がファイルを分割する |
| T4・T5・T9 | `skills/` の同じファイルを触る |
| T14 | `docs/agents/ccw-dispatch.md` と `agent-headings.json` のみ。独立 |
| T15 → T3〜T9 | 掃除の後に同じ肥大を繰り返さないための規律。決定が先なら掃除の範囲が決まる |

## 要確認だった項目の結論

`retro-closeout` の `allowed-tools` にある `Skill(mattpocock-skills:writing-for-agents)`: 上流 `mattpocock-skills` の `retro/SKILL.md` が手順 1 で「Call the Skill tool with `writing-for-agents`」と書いている。`retro-closeout` は上流の `retro` を読んで従うので、**必要で no-op ではない。変更しない。**
