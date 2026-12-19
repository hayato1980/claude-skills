# 往復で使う 4 ツールの auto モード拒否と許可範囲（#139 の調査）

調べたのは 2026-12-09。対象は [#139](https://github.com/hayato1980/claude-skills/issues/139)。[#125 の調査](./issue-125-auto-mode-create-session-permission.md)（以下「#125 ノート」）の続きで、手順書・設定・スクリプトは変えていない（調査ノートのみ）。公式ドキュメントは https://code.claude.com/docs/en/ の各ページを 2026-12-09 に取得して読んだ。取得が長いページは先頭 100,000 字までしか読めておらず、読めていない部分に依存する主張は「未確認」と書いた。ツールの副作用の記述は、このセッションに渡されたツール説明（`mcp__claude-code-remote__*`）による。

## 先に結論

- **拒否が記録で確かめられたのは 4 ツールのうち `delete_trigger` の 1 件だけ。** 2026-12-08 23:52:51 UTC、#125 の調査側セッション（`session_015GbAvNGv4Qf5ARQidHKGVP`）の呼び出しが `non_execution_kind: automode-blocked`、`remedy: {kind: allow_rule, tool: mcp__claude-code-remote__delete_trigger}`、理由 `[Destructive or Unwanted Actions]` で拒否された。`create_trigger` / `send_later` / `send_message` は、読めた範囲で **0 件**。ただし読めた範囲は一部で、「0 件」は「その範囲に無い」の意味にとどまる（→ 「計測」）。
- **同じセッションで `create_session` の拒否がもう 1 件見つかった**（23:39:55 UTC、#125 ノートに無い）。`create_session` の拒否は #122 の 1 件と合わせて少なくとも 2 件になった。
- **`delete_trigger` が約 6 分後に通った理由の有力な説明は、`retro-closeout` の `allowed-tools`。** 通った呼び出し（23:58:34 UTC）の `permission_decision` は `reason_type: rule`（拒否側は `classifier`）。`retro-closeout` は `allowed-tools` に `delete_trigger` を持つが、往復の本体（`review-dialogue`）は `allowed-tools` を持たない。skill の `allowed-tools` が MCP ツールにも効くことは公式ドキュメントに書かれておらず、これは記録からの推測にとどまる。
- **許可ルールは 4 ツールのどれにも、いま置かない案を推す。** 理由: 拒否の実測が 1 件しかない。許可は引数で絞れず、`send_message` と `create_trigger` は他セッションに指示を送れる。`delete_trigger` はアカウントの予約を消せる。`send_later` だけは副作用が自分宛てに限られ、置いても害が小さい（置くのは拒否が出てから）。
- **README の案内は、`create_session` だけ書いてある現状のまま足りないとは言えない。** 往復が呼ぶ他ツールの拒否は実測 1 件で、README に足すなら許可ルールではなく「他のツールも拒否されうる。同じく迂回せず止まる」の 1 文が相応（→ 「推奨」）。

## 1. 4 ツールは実際に拒否されるか

### 公式ドキュメントで確かめたこと

| # | 事実 | 出典 |
|---|---|---|
| 1 | 判定の順は固定で、最初に当たった段が勝つ。許可・確認・拒否ルールに当たれば即決（例外あり）、読み取り専用とワーキングディレクトリ内の編集は自動承認、残りは分類器。分類器が止めれば理由（例: `[Destructive or Unwanted Actions]`）が返る | https://code.claude.com/docs/en/permission-modes （「How the classifier evaluates actions」） |
| 2 | 分類器の既定の遮断一覧に、MCP ツールやスケジュール（予約）の個別の項目は、読めた範囲（先頭 100,000 字）に無い。他のエージェントへの `SendMessage` は分類器が審査する、とある。ツール名ごとの既定の可否は文書から決められない | 同上（「What the classifier blocks by default」） |
| 3 | 分類器が `[Destructive or Unwanted Actions]` など 5 つの広い方針名で止めたとき、方針名は「分類」にすぎず、直すには、その 1 回だけ会話で名指しで頼む／`autoMode.environment` に信頼先を足す／`autoMode.allow` に自然文で書く、のいずれか | https://code.claude.com/docs/en/auto-mode-config （「Fix `Destructive or Unwanted Actions` and other policy denials」） |
| 4 | 3 回連続か累計 20 回で auto モードが一時停止する。対話の無い `-p` 実行は、行為が実行されず作業を続ける | permission-modes（「Denial fallback」）。CCW の修正側は人が見ていないので、拒否は黙って「実行されなかった」で終わりうる |
| 5 | 分類器が `autoMode` を読むのは、`~/.claude/settings.json`・管理設定・`--settings` だけ。プロジェクトの `.claude/settings.json` は読まない | auto-mode-config（「Where the classifier reads configuration」） |

### 記録の計測

[#125 ノートの「再実行の手順」](./issue-125-auto-mode-create-session-permission.md#再実行の手順)を土台にしたが、**同じ手順ではない**。違いは次の 2 点（#125 ノートの手順は文字列の数え上げと、`issue-<番号>` タグを持ち `review-dialogue` を持たない行の全件）。

- **選び方**: 全修正側ではなく、#125 に関わる 2 セッション（下の表）だけを読んだ。
- **数え方**: `tool_result_meta` の `non_execution_kind` と `remedy.tool` を JSON の入れ子の形で数えた（文字列の `automode-blocked` を含む本文は、PR コメントや手順書の引用にも出るので数えない。`tool_use` の id で重複を除いた）。

同じ母集団で数え直す手順は、下の「再実行の手順」にある。

**全件を読まずに止めた理由**: 記録は大きく（#125 ノートの実測で 1 ページが 90〜185 KB）、全修正側セッションを `has_more` が偽になるまで遡るのは、この調査のコストに見合わないと判断した。残りの計測は #139 に残す（→ 「残りの確認」）。このため、4 ツール中 3 ツールの「0 件」は、**読めた範囲に限った値**で、「他に無い」ことは言っていない。

| セッション | 読めた範囲（`kinds=["user"]`、3 ページ） | 範囲の外 | `automode-blocked` |
|---|---|---|---|
| #125 調査側 `session_015GbAvNGv4Qf5ARQidHKGVP` | 2026-12-08 23:39:55 〜 2026-12-09 01:29:09 UTC | 作成（23:34:54）から 23:39:55 の前までは未読（`has_more` が真） | **2 件**: `create_session`（23:39:55）、`delete_trigger`（23:52:51） |
| #125 修正側 `session_015GbAvQzD3V2XVSKHgvV3Fa` | 2026-12-09 14:56:59 〜 16:02:20 UTC | 作成（14:56:48）から 14:56:59 までの 11 秒間は未読（`has_more` が真）。この範囲に呼び出しが無いことは確認していない | **0 件** |
| 他のセッション（#122 側 `session_015GbAvPZnqAyVhkf2FHzknB`、#131・#133 の tdd 等） | **今回は読んでいない** | 全部 | **計測不能** |

- 4 ツール別の件数は次のとおり。「0 件」は、上の 2 セッションの読めた範囲に限る。

| ツール | 拒否（読めた範囲） | 通った記録で確かめられたもの |
|---|---|---|
| `delete_trigger` | **1 件**（23:52:51 UTC） | 23:58:34 UTC に同じセッションで通過、`reason_type: rule`（下の「通った理由」） |
| `create_trigger` | 0 件 | 呼び出し自体を、読めた範囲の assistant 記録では確認できていない（assistant 側は直近 100 件しか読めていない） |
| `send_later` | 0 件 | 同上 |
| `send_message` | 0 件 | 往復の手順書は使わない（下の節 3）。使われた記録も確認していない |

- **分母が出せない。** `tool_result_meta` は結果側にあり、ツール名は `tool_use` 側（assistant の記録）にしか無い。assistant 側は直近 100 件しか読んでいないので、「何回呼んで何回拒否されたか」は出せない。「拒否された率」は計測不能で、確かめられたのは上の件数（分子）だけ。
- **`create_session` の 2 件目。** 23:39:55 UTC の拒否の `remedy.tool` は `mcp__claude-code-remote__create_session`。約 9 分半後の 23:49:11 に、#125 のレビュー側 `session_015GbAvNiSTyCDjmLerNUDC1` が作られている（dispatch の成否と許可の経緯は、この範囲の記録からは決められない。未確認）。

### #125 のコメントの `delete_trigger` 事例（原文）

出典: `gh api repos/hayato1980/claude-skills/issues/125/comments`（コメント https://github.com/hayato1980/claude-skills/issues/125#issuecomment-7537074424）。

> 同じ修正側セッション（#125 の調査側）で、2026-12-08 23:52 UTC ごろ `mcp__claude-code-remote__delete_trigger`（自分の往復チェックインの削除）が auto モードの分類器に `[Destructive or Unwanted Actions]` で拒否された。同じ呼び出しは、約 3 分後（マージ後の retro-closeout 中）に通った。その間にオーナーの許可の発言は無い。

記録で確かめられたこと: 拒否は 23:52:51 UTC（コメントの「23:52 UTC ごろ」と一致）。「約 3 分後」は、通った `delete_trigger` が 23:58:34 UTC の記録なので、**約 5 分 40 秒後**で、コメントと少しずれる（別の呼び出しを指している可能性も排除できない）。「オーナーの許可の発言が無い」は、23:52〜23:58 の `user` 記録から読み取れる範囲では矛盾しない（注: 取得したのは `kinds=["user"]` で、`user` 種別にはオーナーの発言も入る。ただし発言の有無までは数えていない）。

### 通った理由（推測）

- 拒否側（23:52:51）: `permission_decision: {decision: reject, reason_type: classifier}`。
- 通った側（23:58:34）: `{decision: accept, reason_type: rule}`。同じ時刻帯の `list_triggers` も `reason_type: rule` で通っている。`retro-closeout` の `allowed-tools` は `list_triggers` と `delete_trigger` を持つ（[`SKILL.md`](../../plugins/dev-workflow/skills/retro-closeout/SKILL.md) の frontmatter、:5）。`review-dialogue` の `SKILL.md` は `allowed-tools` を持たない。
- したがって、「`retro-closeout` の発動中は `allowed-tools` が `rule` として効き、分類器を飛ばした」のが最も素直な読み。ただし、公式ドキュメントは skill の `allowed-tools` について「使える道具を、承認を求めずに使える」「分類器は `allowed-tools` に並べた Bash / PowerShell のコマンドを止めうる」と書くだけで、MCP ツールが載るかは書いていない（https://code.claude.com/docs/en/skills 「Pre-approve tools for a skill」。先頭 100,000 字まで）。**実測が、書かれていない部分を補っている。** 記録の `rule` 判定が `allowed-tools` 由来であることまでは、確かめていない（settings の許可ルールのような別の経路は、このセッションの設定では見当たらないが、確認はしていない）。
- #125 ノートが「`create_session` の拒否は、skill の許可が親（dispatch する側）にしか無い」と推測した根拠と同じ構図が、`delete_trigger` にも出る。

## 2. 拒否されるものに許可ルールを置くか

### 許可ルールの性質（確認済み）

- MCP ツールの許可は `mcp__<server>__<tool>`（1 ツール）か `mcp__<server>__*`（サーバー全体）。**引数で絞れない。** 「一部の呼び出しだけ許す目的で指定子を付けると、どの呼び出しにも当たらない」。設定読み込み時に括弧付きの `mcp__` ルールは捨てられる。出典: https://code.claude.com/docs/en/permissions （「MCP」「Match by input parameter」）。
- 評価順は deny → ask → allow。許可は分類器より先。auto モードで捨てられる許可は、任意コード実行に当たる広いもの（`Bash(*)`、`Agent`、`Monitor` 等）で、MCP の許可は列挙に無い。出典: permission-modes（「Broad allow rules on entering auto mode」）。
- 共有 `.claude/settings.json` の `permissions.allow` は、フォルダを信頼したあとにだけ有効。出典: permissions（「Project allow rules and workspace trust」）。CCW でこの信頼がどう扱われるかは**未確認**（#125 ノートと同じ。#125 の修正（PR #138）で `create_session` の許可は置かれたが、CCW で効いたかの実測は、まだ無い）。
- `mcp__claude-code-remote__*` は書き込み系を一括で許す（`create_session`・`send_message`・`archive_session`・`create_trigger` 等）ので、範囲が広すぎる。

### ツールごとの副作用（ツール説明による）

| ツール | 何ができるか | 往復での使い方 | 許可を広げたときに外れるもの |
|---|---|---|---|
| `send_later` | **このセッション宛て**に、未来の時刻にメッセージを届ける（内部では 1 回きりの予約）。キャンセルは `delete_trigger` | 自己チェックイン（`[往復] PR #<N> チェックイン`） | 影響は自分に限られる。大量に張ると起床が増え、コストになる。最も害が小さい |
| `create_trigger` | `persistent_session_id` で**別セッション**へ、または `create_new_session_on_fire` で**新しいセッション**へ、任意の `prompt` を定期・1 回で届ける。`cron_expression` なら繰り返す | 相手を起こすポーク（`persistent_session_id` ＋ `run_once_at`）。runbook は +1 分の 1 回きりしか使わない | 任意のセッションへ任意の指示を、後で、繰り返し送れる。新しいセッションを定期に作れる。`create_session` と同じ「子が孫を作る」型で、予約として残るぶん、`create_session` より追いにくい |
| `delete_trigger` | 予約を消す。**予約が起こしたセッションも消える**（ツール説明に「Deleting a scheduled task also deletes every session it started」）。`trigger_id` を指す | 古いチェックインの張り替え（消してから張る）、マージ後の後始末 | アカウント上の任意の予約を消せる（引数で自分の予約に絞れない）。分類器が `[Destructive or Unwanted Actions]` で止めた理由と整合する。取り返しがつかない |
| `send_message` | **別セッション**へ「同僚からのデータ」として届く追加指示（`priority: now` なら今のターンを割り込める） | 往復の手順書は使わない。使うのは dispatch した親の「追加指示を送る」（[`after-dispatch.md`](../../plugins/dev-workflow/skills/create-ccw-session/after-dispatch.md):8） | 任意のセッションへ指示を送れる。受け側は「許可設定を変えるな・新しい破壊的行為を単独でするな」と告げられるが、その歯止めは受け側の実装次第。公式ドキュメントも、他エージェントへの `SendMessage` は分類器が審査すると別扱いにしている（permission-modes）。4 つのうち最も強い |

### 判断の材料

| ツール | 拒否の実測 | 許可しない場合の損失 | 許可した場合の広がり | 結論（案） |
|---|---|---|---|---|
| `send_later` | 0 件 | 自己チェックインが張れず、往復の「保証」が欠ける（→ [判断 0002](../decisions/0002-review-rounds-wake-the-counterpart-directly.md)） | 自分宛てのみ。小 | 拒否が出てから置く。置いても害は小さい |
| `create_trigger` | 0 件 | ポークが飛ばず、チェックインだけで往復が進む（遅くなる） | 他セッション宛ての指示。中〜大 | 拒否が出てから、必要なら置く。置くかは別途判断 |
| `delete_trigger` | **1 件** | 古いチェックインが残る → 起床が増え、「待っている予約は常に 1 本」が崩れる。`self-archive` が自分を残す判定にも響く（[`runbook.md`](../../plugins/dev-workflow/skills/review-dialogue/runbook.md):123・124 の注記） | アカウント上の任意の予約と、その予約が起こしたセッションを消せる。大 | **置かない。** 代わりに、`allowed-tools` が効く skill の中から呼ぶ形にできるかを確かめる（下） |
| `send_message` | 0 件 | 往復では使わないので、損失なし | 他セッションへの指示。大 | **置かない** |

- `delete_trigger` を許すと失うもの（歯止め）は、分類器が見ている「何を消すか」の審査。「自分の往復チェックインだけ」という範囲は、許可ルールでも、引数でも表せない。
- 代替: skill の `allowed-tools` は、その skill が発動している間だけ効く。`retro-closeout` の中の `delete_trigger` は通った（上の「通った理由」）。往復の途中（`review-dialogue` の runbook 手順 3「自己チェックインを張り直す」）の `delete_trigger` は、`review-dialogue` が `allowed-tools` を持たないので、同じ保証が無い。`review-dialogue` の `SKILL.md` に、往復で呼ぶツール（`delete_trigger` と `send_later` と `create_trigger`）を `allowed-tools` として足せば、利用側リポの設定を触らずにプラグインだけで届くが、**(1) MCP ツールの `allowed-tools` が分類器より先に効くことの実測、(2) 往復のターン（ポークやチェックインで起きるターン）で、`allowed-tools` の効く期間が足りるか**（公式ドキュメントは「メインの会話では、skill を発動したターンの次のメッセージを送ると、許可が切れる」と書く。ポークで起きるターンが「次のメッセージ」に当たるか未確認）が要る。どちらも**未確認**。
- 許可ルールの代案としての `autoMode.allow`（自然文）は、プロジェクトの設定から読まれないので、CCW の子には効かない（上の事実 5。#125 ノートと同じ）。

## 3. README と plugins/dev-workflow での使われ方

`grep -rnE 'create_trigger|delete_trigger|send_later|send_message' README.md plugins` の結果を、手順ごとに整理した。

| ツール | どこで・誰が | 往復で呼ぶか |
|---|---|---|
| `create_trigger` | [`runbook.md`](../../plugins/dev-workflow/skills/review-dialogue/runbook.md):102（ポーク。`persistent_session_id` ＋ `run_once_at`） | **往復で毎ラウンド**（レビュー側・修正側とも） |
| `send_later` | `runbook.md`:120（自己チェックイン、5 → 10 → 20 → 40 分） | **往復で毎ラウンド**（待つ側） |
| `delete_trigger` | `runbook.md`:119（張り替え）、:271（マージせず止まるとき）、[`retro-closeout/SKILL.md`](../../plugins/dev-workflow/skills/retro-closeout/SKILL.md):29（マージ後の後始末。`allowed-tools` に有り） | 往復で毎ラウンド（張り替え）＋締め |
| `send_message` | [`after-dispatch.md`](../../plugins/dev-workflow/skills/create-ccw-session/after-dispatch.md):8（dispatch した親が子に追加指示を送る） | **往復では呼ばない**。`runbook.md` にも hook にも、`send_message` は無い（grep の該当は `after-dispatch.md` の 2 行、:8 の表と :14 の「`send_message` で起こさない」で、どちらも往復の手順ではない） |

そのほか往復が呼ぶ MCP ツール（今回の 4 つに入らないもの）: `list_sessions` / `get_session`（相手を引く）、`subscribe_pr_activity` / `unsubscribe_pr_activity`、`list_triggers`、`list_events`、`archive_session`、`create_session`（レビューdispatch）。

README 側の現状: 「各リポに置く中継スクリプト」節の、`session_closeout` 中継の段落と、太字の「自動レビューdispatch を使うリポ…」の段落（README.md:109）は、`.claude/settings.json` の `permissions.allow` に `Bash(scripts/ci/session_closeout.sh*)` と、自動レビューdispatch を使うリポは `mcp__claude-code-remote__create_session` を足すよう案内する。「許可は `create_session` 全体に効き、レビューdispatch だけには絞れない」「拒否されたときの子の動き（迂回せず止まり、オーナーに伝えて待つ）は `child-review-dispatch.md`」とある。`create_trigger` / `delete_trigger` / `send_later` / `send_message` の許可には触れていない。このリポ自身の [`.claude/settings.json`](../../.claude/settings.json) の `permissions.allow` は、`Bash(scripts/ci/ready_wait_merge.sh*)`、`Bash(scripts/ci/session_closeout.sh*)`、`mcp__claude-code-remote__create_session` の 3 件で、4 ツールは無い。

`child-review-dispatch.md`:24 は `create_session` の拒否だけを扱う。`delete_trigger` などが拒否されたときに、往復の手順がどう動くか（迂回しない・PR 本体に書いて人へ渡す、など）を書いた箇所は、読んだ範囲に無い。

## 再実行の手順

上の表と同じ母集団を数え直す手順。全件に広げるときは、手順 1 の選び方を #125 ノートのもの（`issue-<番号>` タグを持ち `review-dialogue` を持たない行）に替える。

1. **セッションを選ぶ。** この表の 2 セッションは、id で直接指定する（#125 の調査側 `session_015GbAvNGv4Qf5ARQidHKGVP`、修正側 `session_015GbAvQzD3V2XVSKHgvV3Fa`）。全件に広げるなら `list_sessions(mine=true, limit=100)` を `has_more` が偽になるまで引き、`tags` に `issue-<番号>` を持ち `review-dialogue` を持たない行を選ぶ。
2. **記録を古い方へ全ページ読む。**

```
list_events(session_id=<id>, kinds=["user"], limit=100)
list_events(session_id=<id>, kinds=["user"], limit=100, before_id=<前ページの first_id>)   # has_more が偽になるまで
```

3. **保存ファイルから、拒否を入れ子の形で数える。** 文字列の数え上げ（#125 ノートの `grep -o 'automode-blocked'`）は、本文の引用も拾うので、ここでは使わない。`tool_result_meta` が見つかる行だけを `jq` で読む（保存ファイルの形によっては、先に JSON 行へ取り出す）。

```
jq -r '.. | objects | select(.tool_result_meta?.non_execution_kind == "automode-blocked") | [.tool_use_id, .tool_result_meta.remedy.tool] | @tsv' <保存ファイル>... | sort -u | cut -f2 | sort | uniq -c
```

   `tool_use` の id（`toolu_…`）で重複を除く（ページの重なりで同じ拒否が 2 回出うる）。`remedy.tool` が `mcp__claude-code-remote__delete_trigger` などのものを、ツール別に数える。キー名（`tool_use_id` の位置）は保存ファイルの形で変わりうるので、最初の 1 件は目で確かめてから集計する。
4. **通った呼び出しを確かめる。** 同じ `tool_result_meta` の `permission_decision`（`decision` と `reason_type`）を読む。`reason_type: rule` が `allowed-tools` 由来かは、記録からは決められない。
5. **分母（呼び出し数）を出すには**、`kinds=["assistant"]` も同じく遡り、`tool_use` の `name` を数える。今回は直近 100 件までしか読んでいない。
6. **issue コメント**: `gh api repos/hayato1980/claude-skills/issues/125/comments`（`delete_trigger` の原文）。

**注意**: 上の `jq` は、この PR の作成時に実際に流したコマンドではない。表の数字は、手順 3 と同じ「入れ子の形で数える」方針で得たが、使ったスクリプトは残していない。再実行するときは、最初に表の 3 件（`create_session` 23:39:55、`delete_trigger` 23:52:51、同 23:58:34 の通過）が再現できるかで、数え方の正しさを確かめる。

## 推奨

**この PR では決めない。決めるのはオーナーで、判断待ちの項目として #139 に残す。** 決めない理由: (1) 拒否の実測が `delete_trigger` の 1 件だけで、他 3 ツールは「読めた範囲に無い」にとどまる（全件計測が未了）。(2) 通った理由の `allowed-tools` 説が未確認。(3) 許可は引数で絞れず、広げた範囲の受け入れはオーナーの判断（issue が求める「承知のうえで決める」）。下は、その判断に渡す案。

1. **4 ツールに許可ルールを置かない（いまは）。** 根拠: 実測の拒否は `delete_trigger` の 1 件で、通過の理由も `allowed-tools` の可能性が高い。許可は引数で絞れないので、`delete_trigger`（予約と、予約が起こしたセッションを消す）・`send_message`・`create_trigger`（他セッション宛ての指示）に置けば、範囲が「往復」を大きく超える。
2. **README に足すなら、許可ルールではなく 1 文。** 「`create_session` 以外の往復のツール（`create_trigger` / `delete_trigger` / `send_later`）も auto モードの分類器に拒否されうる（`delete_trigger` で 1 件確認）。拒否されたら、`child-review-dispatch.md` と同じく迂回せず止まり、オーナーに伝えて待つ」。`send_message` は往復では呼ばないので書かない。実測が 1 件だけなので、「必ず拒否される」とは書かない。**この PR では README を変えない**（採否がオーナーの判断待ちで、この PR は調査ノートのみと決めているため）。採るなら別の PR で足す。
3. **`delete_trigger` の保証は、skill の `allowed-tools` に寄せる案を、実測してから採る。** 実測は、(a) `review-dialogue` に `allowed-tools: mcp__claude-code-remote__delete_trigger` などを足した版で、往復の張り替えが `reason_type: rule` で通るか、(b) ポークや 5 分チェックインで起きたターンでも通るか、の 2 点。
4. **`child-review-dispatch.md` の拒否時の手順を、`create_session` 限定から、往復のツール全般へ広げるかは、実測の件数が増えてから決める。** いまは 1 件で、手順を増やす根拠として弱い。

## 残りの確認

- 件数の計測は、上の 2 セッションの読めた範囲だけ。**他の修正側セッション（#122・#131・#133 の tdd など）は未読**で、4 ツールの拒否が他にあるかは計測不能。数え方はこのノートの「再実行の手順」。assistant の記録も遡れば、ツール別の呼び出し数（分母）が出せる。
- #125 の修正 PR（#138）で置いた `create_session` の許可ルールが、CCW で効くか（workspace trust が満たされるか）。マージ後の最初の自動 dispatch で確かめる、と #138 の側が述べている（未実施）。
- skill の `allowed-tools` が MCP ツールに効く条件（発動中のみか、ターンをまたぐか）。
- `delete_trigger` の `reason_type: rule` が `allowed-tools` 由来か。
- 23:39:55 の `create_session` 拒否の後、23:49:11 の dispatch が通った経緯（オーナーの許可の有無）。
- `permission-modes` と `skills` と `permissions` のページは先頭 100,000 字までしか読めていない（`permissions` は大きいので、必要な節を検索して読んだ）。残りに、上の主張と食い違う記述がある可能性は排除できていない。
- 4 ツールが分類器の既定の遮断に当たる理由（`[Destructive or Unwanted Actions]` の中の何か）は、公式ドキュメントに載っていない（`claude auto-mode defaults` は本文の一部を出すが、サーバー側の規則は出さない）。
