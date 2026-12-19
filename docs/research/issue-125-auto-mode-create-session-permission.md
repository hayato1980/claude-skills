# 修正側の create_session が auto モードで拒否される件（#125 の調査）

調べたのは 2026-12-08。対象は [#125](https://github.com/hayato1980/claude-skills/issues/125)。手順書・設定・スクリプトは変えていない（調査ノートのみ）。公式ドキュメントは https://code.claude.com/docs/en/ の各ページを 2026-12-08 に取得して読んだ。取得が長いページは先頭 100,000 字までしか読めておらず、読めていない部分に依存する主張は「未確認」と書いた。

## 先に結論

- **拒否は実在し、1 件を記録で確かめた。** #122 の修正側セッション（`session_015GbAvPZnqAyVhkf2FHzknB`）が 2026-12-08 22:59:03 UTC に `create_session` を呼び、`permission_decision: reject / reason_type: classifier`、`non_execution_kind: automode-blocked`、理由 `[Destructive or Unwanted Actions]` で拒否された。結果には `remedy: {kind: allow_rule, tool: mcp__claude-code-remote__create_session}` が付き、本文も「`mcp__claude-code-remote__create_session` の許可ルールを設定に足せ」と案内している。
- **(a) 許可ルールを置く: 仕組みとしては成立する。** 許可ルールは分類器より先に評価される（出典は下）。ただし (1) CCW（クラウドセッション）でこのリポの `.claude/settings.json` の `permissions.allow` が効くか、(2) 効くための workspace trust の扱いは、実走で確かめていない。
- **(a) の範囲を「レビュー払い出し限定」に絞る方法は、許可ルール単体では無い。** MCP ツールの許可ルールは引数の指定子（`title` や `tags` での絞り込み）を持てない。括弧付きの `mcp__` ルールは設定読み込み時に捨てられる。絞れるのは「`create_session` 全体」か「何も許さない」のどちらか。PreToolUse hook で `tags` / `prompt` を見て絞れる可能性はあるが未確認（→ 「公式ドキュメントで確かめたこと」2 節、「確認」3）。
- **(b) `extra_allowed_tools`: 条件付きで成立しうるが、確かめていない。** ツール説明に「親が事前承認していない分は捨てられる」とある。親（払い出しスキル）は `allowed-tools` に `create_session` を持つので渡せる見込みはあるが、その「事前承認」に skill の一時的な許可が数えられるか、渡した分が分類器より先に効くかは、どちらも未確認。
- **(c) 拒否時の手順を書く: 常に成立する。** 拒否文自体が「ここで止まり、ユーザーに理由を説明して判断を委ねよ」と指示している。手順書側にそれを受ける文言が無いのが、#125 の「手順と権限が噛み合わない」の実体。
- **頻度は計測不能。** 確かめられたのは #122 の 1 件。他の修正側セッションは、記録の末尾しか読めず、全体の件数は出せない（→ 「頻度」）。

## 現象の記録（確認済み）

出典: `list_events(session_id=session_015GbAvPZnqAyVhkf2FHzknB, kinds=["user"])` の記録。

| 時刻(UTC) | 出来事 |
|---|---|
| 22:59:03 | `create_session` 呼び出し（tool_use `toolu_01BX5VQ4…`）が拒否。`tool_result_meta`: `non_execution_kind: automode-blocked`, `permission_decision: {decision: reject, reason_type: classifier, source: config}`, `refused_by: auto_mode`, `remedy: {kind: allow_rule, tool: mcp__claude-code-remote__create_session}` |
| 23:33:04 | オーナーがスマホから「許可します。その権限がないのも何回も起きてそうだから起票して」と送信（`client_platform: ios`） |
| 23:33:14 | 同じ `create_session` が通り、レビュー側 `session_015GbAvRUMTzPf6ZZz3U3RfE` が作られた（`decision: accept, reason_type: classifier`） |
| 23:34:55 | 同セッションがもう 1 回 `create_session`（この #125 の調査セッションの払い出し）。これも `accept`。オーナーの新しい発言は無い |

拒否文（原文の要旨）: 「この操作は auto モードの分類器に拒否された。他に依存しない作業は続けよ。別の道具で同じ目的を迂回するな。この能力が必須なら、できる所まで進めて**止まり**、何をしたくて何の権限が要るかをユーザーに説明し、判断を委ねよ。今後許すには `mcp__claude-code-remote__create_session` の許可ルールを設定に足す」。

読み取れること（推測を含む）:

- 呼び出しの引数ではなくツール名の単位で止まっている（remedy がツール名だけ）。
- 23:33:14 の通過は、オーナーの明示的な許可の発言の直後。公式ドキュメントの「会話で述べた承認は分類器のブロックを解除しうる」（下の表の 3）と整合する。23:34:55 の 2 回目が新しい発言なしで通った理由は、記録からは決められない（推測: 先の許可が会話の文脈に残っていた）。

## 公式ドキュメントで確かめたこと

### 1. 許可ルールは分類器より先に評価される（確認済み）

| # | 事実 | 出典 |
|---|---|---|
| 1 | auto モードの判定順は固定で、最初に当たった段が勝つ。1 段目: allow / ask / deny ルールに当たる行為は即決する（例外あり）。2 段目: 読み取り専用とワーキングディレクトリ内の編集は自動承認。3 段目: 残りは分類器へ。4 段目: 分類器が止めれば理由が返る | https://code.claude.com/docs/en/permission-modes （「How the classifier evaluates actions」） |
| 2 | 1 段目の例外は「保護パスへの書き込み」「`rm`/`rmdir` の重要パス削除」等。MCP ツールは、`requiresUserInteraction` を付けたものと、組織が `ask` にしたコネクタのツールだけが、許可ルールに当たっても分類器へ回らず人へ問い合わせる | 同上（「MCP tools and connectors」） |
| 3 | 会話での承認: 「承認 1 回は破壊的な行為 1 つを覆う」。恒久にするには `autoMode.allow` へ。「別の道具での迂回」は分類器が見る | 同上、https://code.claude.com/docs/en/auto-mode-config.md |
| 4 | 評価順は deny → ask → allow。最初に当たったものが決める。許可は deny の例外にならない。設定の各階層のルールは合算される | https://code.claude.com/docs/en/permissions （「Manage permissions」「Settings precedence」） |
| 5 | auto モードに入った時点で捨てられる許可ルールは、任意コード実行に当たる広いもの（`Bash(*)`、インタプリタ付きワイルドカード、`Agent`、`Monitor` 等）。MCP ツールの許可は列挙に無い | permission-modes（「Broad allow rules on entering auto mode」） |

`create_session` が例外（`requiresUserInteraction` や組織の `ask`）に当たるかは**未確認**。今回の拒否は「ルールが無いので分類器へ回り、そこで拒否」という経路と読めて、例外に当たる経路なら remedy に allow_rule は出ない、というのが根拠の推測。

### 2. MCP ツールの許可ルール構文と、範囲の絞り込み

出典: https://code.claude.com/docs/en/permissions （「MCP」の節と「Match by input parameter」）

- 書き方: `mcp__<server>__<tool>` で 1 ツール、`mcp__<server>__*` でサーバー全体。ここでは `mcp__claude-code-remote__create_session`（サーバー名 `claude-code-remote`。remedy の表記と一致）。
- **引数での絞り込みはできない。** 「MCP ツールの許可ルールは指定子（`ruleContent`）なしで書け。一部の呼び出しだけ許す目的で付けると、どの呼び出しにも当たらない」。「設定ファイルを読み込むとき、括弧付きの `mcp__` ルールは捨てる」。引数で当てられるのは deny ルールを `--disallowedTools` で渡す場合だけ。
- 許可側のツール名グロブは `mcp__<server>__` の後ろだけ。`mcp__claude-code-remote__*` は、`create_session` 以外（`send_message`、`archive_session`、`create_trigger` 等の書き込み系）も一括で許してしまうので、範囲が広すぎる。
- したがって、**「レビュー払い出しだけ許す」を許可ルールで書く道は無い。** 絞れる範囲は次のとおり。
  - `create_session` だけを許す（最小）。実装の払い出し（親が行う）と、レビューの払い出し（修正側が行う）の区別は付かない。
  - 絞りが要るなら別の仕組み。**PreToolUse hook**（matcher は `mcp__claude-code-remote__create_session`、`tool_input` の `tags` や `prompt` を検査して許可を返す）が候補だが、hooks のページは PreToolUse の決定制御の節を読めておらず、「hook の allow が auto モードで分類器を飛ばすか」「MCP ツールの `tool_input` が渡るか」は**未確認**。permissions の文書に「PreToolUse hook の判定は deny / ask のルールを覆さない」「SendMessage の分類器の審査は、当たる許可ルールか allow の PreToolUse hook で飛ばせる」とあるので、飛ばせる可能性はあるが、`create_session` で効くとは言えない。
  - `autoMode.allow`（自然文）は、プロジェクトの `.claude/settings.json` からは**読まれない**（「リポジトリに入った設定が自分で許可を注入できてしまうため」。読むのは `~/.claude/settings.json`・管理設定・`--settings`）。出典: https://code.claude.com/docs/en/auto-mode-config.md （「Where the classifier reads configuration」）。このリポの [`runbook.md`](../../plugins/dev-workflow/skills/review-dialogue/environment-facts.md)「環境の前提（実測状況）」（:472）の「`autoMode` の散文ルールはプロジェクトの settings からは読まれない」と同じ結論。さらにクラウドセッションは `~/.claude/settings.json` を読まない（下の 4）ので、CCW の子には効かない。

### 3. 分類器が見るもの

- 分類器の入力に、ユーザーの発言・CLAUDE.md・ツール呼び出しが入る。ユーザーが「そのものずばり」を頼んだ行為は、soft_deny に当たっても通る（`auto-mode-config.md`「Override the block and allow rules」）。#122 の通過は、オーナーの「許可します」の後だった（上の記録）。
- 分類器が止めたときの挙動: 3 回連続か累計 20 回で auto モードが一時停止し、プロンプトに戻る（設定不可）。対話の無い `-p` 実行では「その行為は実行されず、Claude は作業を続ける」。出典: permission-modes（「Denial and fallback behavior」）。CCW の修正側は人が見ていないので、拒否は黙って「実行されなかった」で終わりうる。
- skill の `allowed-tools` は一時的な許可。skills のページが分類器に止められると明記しているのは「`allowed-tools` に並べた Bash / PowerShell のコマンド」（インラインのコマンド実行の節。2026-12-08 に取得して確認）だけで、MCP ツールの `allowed-tools` が分類器に覆されるかは、このページに書かれていない（**未確認**）。（https://code.claude.com/docs/en/skills）本リポの `create-ccw-session` は `allowed-tools` に `mcp__claude-code-remote__create_session` を持つ（[`SKILL.md`](../../plugins/dev-workflow/skills/create-ccw-session/SKILL.md) の frontmatter、:5）が、これは**親（払い出す側）が skill を発動している間**の許可。子（修正側）が `child-review-dispatch.md` を読んで `create_session` を呼ぶ時点では、この skill は発動していないので、効かない（推測。記録でも拒否された事実と矛盾しない）。

### 4. 設定ファイルが CCW に届くか

出典: https://code.claude.com/docs/en/settings （「Settings in cloud sessions」）

- 1 リポジトリのクラウドセッション（プロジェクトの外）は、クローンに含まれる `.claude/settings.json` を読む。コミットすればクラウドにも届く。
- 複数リポジトリのセッションは、各リポの `.claude/settings.json` から `enabledPlugins` と `extraKnownMarketplaces` しか読まない（許可ルールは読まない）。プロジェクト内のクラウドスレッドも、リポの許可ルール・hooks・env を適用しない。払い出しの構成（`source_url` 1 本）なら前者に当たる見込みだが、利用側がプロジェクト運用だと効かない。
- ユーザー設定・ローカル設定はクラウドでは読まれない。
- 共有 `.claude/settings.json` の `permissions.allow` は、各人がフォルダを信頼した後にだけ有効（https://code.claude.com/docs/en/permissions 「Project allow rules and workspace trust」）。CCW でこの信頼がどう扱われるかは**未確認**。本リポは既に `Bash(scripts/ci/ready_wait_merge.sh*)` と `Bash(scripts/ci/session_closeout.sh*)` をこの方式で置いており（[`.claude/settings.json`](../../.claude/settings.json)）、[`runbook.md`](../../plugins/dev-workflow/skills/review-dialogue/runbook.md) の「レビュー側の手順」（:281）と [`environment-facts.md`](../../plugins/dev-workflow/skills/review-dialogue/environment-facts.md) の表 11 行目（:472）はこの許可ルールが効く前提で手順を組んでいるが、「CCW で許可ルールが効いて分類器を飛ばした」ことを記録で確かめた記述は、読んだ範囲に無い。

## 候補ごとの成否

### (a) 対象リポの `.claude/settings.json` に許可ルールを置く

```json
{ "permissions": { "allow": ["mcp__claude-code-remote__create_session"] } }
```

- 成立する条件（公式ドキュメントで確認済み）: ルール形が正しい。MCP の許可は auto モード突入時に捨てられる種類ではない。許可ルールは分類器より先。
- 未確認: CCW で workspace trust が満たされて効くか。`create_session` が上の例外（`requiresUserInteraction` 等）に当たらないか。
- 範囲: ツール単位。レビュー払い出し限定にはできない。広がるもの: 修正側・レビュー側とも、そのリポの全セッションが、確認なしで任意の子セッション（任意の `source_url`・`prompt`・`model`）を作れる。リスクは「子が孫を作り続ける」「別リポの子を作る」。分類器の審査（「作られるセッションの中身」）が外れる点が代償。
- 副作用: 親の払い出し手順（[`SKILL.md`](../../plugins/dev-workflow/skills/create-ccw-session/SKILL.md) の同段落、:16）が求める「オーナーの承認表」は、手順の約束であって権限の仕組みではない。許可ルールを置いても承認表は残る（置いた後も親は承認を取る）が、権限側の歯止めはなくなる。
- 配布: 利用側リポごとに、そのリポの `.claude/settings.json` へ置く必要がある。プラグインがこの許可ルールを同梱できるかは未調査。

### (b) 親が `extra_allowed_tools` に入れる

- 根拠: `create_session` のツール説明に「`extra_allowed_tools`: 事前承認する追加のツール名。呼び出し元セッションが自分で事前承認していない分は捨てられる。子は親に無い権限を持たない」。
- 成立の見込み: 親は `create-ccw-session` を発動している間、`allowed-tools` で `create_session` を持つ。渡せば残る可能性はあるが、(1) skill の一時的な許可が「事前承認」に数えられるか、(2) 親自身が auto モードで、その許可が分類器に覆されうるか（skills のページは Bash / PowerShell についてしか述べておらず、MCP ツールは未確認。上の 3 節）、(3) 渡した分が子で分類器より先の許可として働くか、は説明文からは決められない。**実走で確かめていない。**
- 範囲: ツール単位（(a) と同じ）。ただし**その子だけ**に効くので、(a) よりリポ全体への広がりは小さい。
- 注意: 今の `create_session` の引数表（[`SKILL.md`](../../plugins/dev-workflow/skills/create-ccw-session/SKILL.md)「`create_session` の引数」）には `extra_allowed_tools` が無い。足すなら[判断 0014](../decisions/0014-dispatch-arguments-pin-title-source-and-branch.md)（引数を固定する）に沿った変更になる。子が持つ権限が増えるので、渡す対象を `create_session` 1 つに限る。
- 注意: 同じ説明に「`effort` は、`create_session` が事前承認済みの場では拒否される」とあり、事前承認の扱いが引数ごとに絡むことが示唆される。

### (c) 拒否時の手順を `child-review-dispatch.md` に明記する

- 成立する。拒否文自体が「止まって説明せよ。迂回するな」と求めているので、書く内容はそれと矛盾しない。
- いまの手順は、拒否に触れていない。節の冒頭「オーナーの指示を待たず」（[`child-review-dispatch.md`](../../plugins/dev-workflow/skills/create-ccw-session/child-review-dispatch.md)「PR 作成後の自動レビュー払い出し」:16）は、拒否されたときの分岐を持たない。手順 1 の失敗時の「人へ渡す」（同節 :21）は `list_sessions` 側の失敗にしか書かれていない。同種の既存の書式が [`runbook.md`](../../plugins/dev-workflow/skills/review-dialogue/runbook.md)「レビュー側の手順」の表（:293）にある（`ready_wait_merge.sh` の拒否: 単独にして 1 回だけやり直し、それでも拒否なら迂回せず、PR 本体に拒否文の `Reason:` を書き、`ready-for-human` を付けて人へ渡す）。
- 書くべき要素（案）: (i) 結果が `Permission for this action was denied by the Claude Code auto mode classifier` なら、`create_session` は走っていない。(ii) 引数を変えての再試行・別の道具での迂回（`ccr/…` の REST や、`send_message` で別セッションに頼む等）をしない。(iii) PR 本体に `[修正] レビューの自動払い出しが権限判定で拒否された` と拒否文の `Reason:` を書き、`ready-for-human` を付けて人へ渡す。(iv) 人が許可を返したら 1 回だけ再実行する（#122 の 23:33 の流れと同じ）。
- 限界: 人が来るまでレビューが走らない状態は変わらない。権限の根を直すものではない。

## 頻度

| 範囲 | 結果 |
|---|---|
| 拒否を確認したセッション | **1 件**。#122 の修正側（22:59:03 UTC）。オーナーが口頭で許可し、23:33:14 に通った |
| #122 の修正側セッション自身の他の拒否 | 読めた範囲（`kinds=["user"]` の最新 100 件ずつ 3 ページ、22:54:45〜23:36:08 UTC）に、上の 1 件以外の `automode-blocked` は無し。ただし、22:54 より前は読んでいない |
| 他の修正側セッション | 本日の `[tdd]` セッション 3 本（#2774・#2778・#2776、いずれも利用側リポ）の記録の**末尾 100 件**を読み、`automode-blocked` は 0 件。ただし、読めたのは各セッションの最後の 約 10〜14 分分だけで、`has_more` が真。PR 作成後の払い出しがその範囲にあったかは確かめていない |
| issue / PR コメント | `gh api` で #125 と #122 のコメントを引いたが、どちらも 0 件。リポ内の `docs/`・`plugins/`・`scripts/` を `classifier` / `automode-blocked` / `Destructive` で検索すると、`create_session` の拒否の記述は無く、`ready_wait_merge.sh` 起動の拒否（[`runbook.md`](../../plugins/dev-workflow/skills/review-dialogue/environment-facts.md)「環境の前提（実測状況）」:472）だけが出る（別のツール・別の件） |

結論: **件数は計測不能。** 「何回も起きていそう」（オーナーの発言）は推測で、裏は取れていない。数えるには、修正側セッションごとに `list_events` を全ページ（`before_id` で遡る）読んで、`non_execution_kind: automode-blocked` かつ `remedy.tool` が `create_session` のものを数える必要がある。今回は、記録が大きく（1 ページが 90〜185 KB）、全セッション分を読み切れなかった。数え方は下の「再実行の手順」。

## 再実行の手順

`list_events` の結果は、大きいとファイルに保存され、小さいと画面に返る。画面に返ったときは、その JSON をファイルに書いて渡す（兄弟ノート [`issue-103-idle-wakes.md`](./issue-103-idle-wakes.md) の「再実行の手順」と同じ扱い）。下のコマンドは文字列の数え上げで、イベントの入れ子の形に依存しない。

1. 修正側セッションの id を引く。`list_sessions(mine=true, limit=100)` を `after_id=<前ページの last_id>` で `has_more` が偽になるまで送り、`tags` に `issue-<番号>` を持ち、`review-dialogue` を持たない行（修正側）を選ぶ。
2. 各セッションの記録を、古い方へ全ページ読む。

```
list_events(session_id=<id>, kinds=["user"], limit=100)
list_events(session_id=<id>, kinds=["user"], limit=100, before_id=<前ページの first_id>)   # has_more が偽になるまで
```

3. 保存されたファイル（ページごとに 1 つ）から、拒否を数え、拒否されたツールを取り出す。

```
grep -o 'automode-blocked' <保存ファイル>... | wc -l
grep -o '"remedy"[^}]*mcp__claude-code-remote__[a-z_]*' <保存ファイル>... | grep -o 'mcp__claude-code-remote__[a-z_]*' | sort | uniq -c
```

   同じ拒否はページの重なりで 2 回出うるので、拒否 1 件の確認は、`tool_use` の id（`toolu_…`）で重複を除いてから数える。`remedy.tool` が `mcp__claude-code-remote__create_session` のものが対象。
4. 「現象の記録」の 1 件は、#122 の修正側 `session_015GbAvPZnqAyVhkf2FHzknB` の `list_events(kinds=["user"])` を上の 2〜3 で読み、`automode-blocked` を含む行の `tool_result_meta`（`permission_decision`・`remedy`）を見て確かめた。
5. 「頻度」の表の 3 行目（他の修正側 3 本）は、2 の最新ページ（`limit=100`、`before_id` なし）だけを読んで 3 を流したもの。全ページを読めば表の「計測不能」は数字に変わる。
6. issue / PR コメントと文書検索の行:

```
gh api repos/hayato1980/claude-skills/issues/125/comments --jq length
gh api repos/hayato1980/claude-skills/issues/122/comments --jq length
grep -rnE 'classifier|automode-blocked|Destructive' docs plugins scripts
```

## 推奨順位

1. **(c) 拒否時の手順を書く（先にやる）。** 理由: (i) 常に成立し、他の候補の成否に依存しない。(ii) 拒否文が求める動作そのもの。(iii) 次の (a)(b) が効かなかった・利用側の運用（プロジェクト／複数リポ）で届かなかったときの最後の受け皿になる。(iv) 既に同形の書式（上記 :293）があり、写しやすい。ただし「自動で払い出す」という手順の目的は満たさないので、これだけで #125 を閉じない。
2. **(a) 許可ルールを置く（確かめた後）。** 理由: 実際に払い出しを自動にできるのはこれが本命で、拒否文自身がこれを指している。仕組みも公式ドキュメントで確認できる（許可は分類器より先）。ただし、(1) CCW で効くか、(2) 範囲がツール単位でレビュー限定にできない、の 2 点がある。置く前に下の確認を 1 回やる。範囲の広さは、承認表（[`SKILL.md`](../../plugins/dev-workflow/skills/create-ccw-session/SKILL.md) の「フローはオーナーの承認が必須」の段落、:16）と、`source_url` / `outcome_branch` を固定する[判断 0014](../decisions/0014-dispatch-arguments-pin-title-source-and-branch.md)で補う前提で受け入れるかを、オーナーが決める。
3. **(b) `extra_allowed_tools`（最後）。** 理由: 子ごとに効くので範囲は (a) より狭いが、「親が持つ権限しか渡せない」条件の成否が説明文だけでは決まらず、実走するまで見込みが立たない。しかも (a) が成立するなら要らない。(a) を採らない（リポ全体に広げたくない）と決めた場合の代替として、確認してから採る。

### (a) / (b) を採る前の確認（1 回ずつ）

1. (a): 利用側の修正側セッションで、許可ルールを足した `.claude/settings.json` をコミットした上で、同じ操作（PR 作成後の `create_session`）が許可を待たずに通るか。記録の `tool_result_meta.permission_decision`（`decision` と `source`）を見る。通らなければ、trust またはプロジェクト運用で届いていない。
2. (b): 親が `extra_allowed_tools: ["mcp__claude-code-remote__create_session"]` を付けて払い出した子（auto モード）で、同じ操作が通るか。通らない・引数が捨てられるなら、結果に出るか。
3. 範囲を絞りたい場合の hook 案は、PreToolUse の決定制御（hooks のページの未読部分）を読んでから、`tool_input` に `tags` が出るかと allow が分類器を飛ばすかを、実走で確かめる。

## 残りの確認の置き場

この PR は `Refs #125` で #125 を閉じない。残りの確認（上の「頻度」の件数計測と、(a)(b) の実走確認、hook 案）は、**#125 に残して続ける**（別の issue には切り出さない）。(c) の手順書への反映は、オーナーが採否を決めてから別の PR で行う。

## 取れなかったもの・未確認

- CCW で `.claude/settings.json` の `permissions.allow` が効く（workspace trust が満たされる）ことの実測。
- `create_session` が `requiresUserInteraction` や組織の `ask` に当たるか。
- `extra_allowed_tools` の「事前承認」に、skill の `allowed-tools` や settings の許可ルールが数えられるか。
- PreToolUse hook の `allow` が auto モードの分類器を飛ばすか（hooks のページの該当節を読めていない）。
- 拒否の件数（上の「頻度」）。
- permission-modes と hooks のページは、先頭 100,000 字までしか読めていない。残りに、上の主張と食い違う記述がある可能性は排除できていない。
