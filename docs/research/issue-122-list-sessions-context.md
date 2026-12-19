# `list_sessions` の結果を文脈に入れない方法（候補 A〜D）と、dev-workflow の構造（#122 の調査）

調べたのは 2026-12-08。issue #122 の調査結果で、プラグインのコード・スキル・hook・判断（ADR）は変えていない。採る方針と ADR はオーナーが決める。ここでは推奨案までを書く。

## 先に結論

- **前提は古くなっていた。** runbook（`plugins/dev-workflow/skills/review-dialogue/runbook.md`、[「環境の前提（実測状況）」](https://github.com/hayato1980/claude-skills/blob/main/plugins/dev-workflow/skills/review-dialogue/runbook.md#環境の前提実測状況)）の「実測」表 10 番の「1 行約 2.7KB（`session_context` / `external_metadata` / `usage` が全部乗る）、20 件で約 5.2 万字」は 2026-10-18 の実測（runbook を今の場所へ移したコミット 93ee267〔2026-11-15、#3〕に既にある。それより前は未調査）。今日の `list_sessions(mine=true, limit=20)` は **11,721 字・13,413 バイト・約 6.5k トークン**で、行に `session_context` / `external_metadata` / `usage` は**無い**。1 行の平均は 551 字。親の「20 件で約 13KB」と合う。
- **問題の大きさは、#100 の時点の約 4 分の 1 になっている。** #100 で測った 1 回約 26k トークン（`limit=100` の時代）は、#98 で `limit=20` になって約 6.5k になった。#92 tdd の残り 19 回の呼び出しに当てはめると、約 50 万から約 12 万に減る（セッションの入力合計の約 1%）。**トークンだけを見れば、もう優先度の高い問題ではない。** この issue の値打ちは、終了コード 2 / 3 の呼び足しや予備の手順をエージェントにさせている構造を軽くすることのほうにある。
- **A（PostToolUse hook で MCP の出力を差し替える）は、仕組みとしては動く。** この CCW コンテナの中で起こした `claude -p`（Claude Code 2.1.340）で、自作の MCP の出力を `updatedMCPToolOutput` でも `updatedToolOutput` でも差し替えられた。記録 jsonl に残ったのは**差し替えた後**で、元の出力は jsonl のどこにも残らなかった。ただし、**本物の `mcp__claude-code-remote__*` に効くかは未検証**（子の `claude -p` にはこの MCP が無く、このセッション自身の設定は変えなかった）。必要な項目だけに絞ると、20 件で 6.5k → 3.0k、`limit=100` で 25.4k → 11.8k トークン。半分弱にしかならない。
- **B（スクリプトが API を直接叩く）は、今は不可。** セッションの API（`api.anthropic.com/v1/code/sessions`）は認証なしで 401。コンテナにある認証は、権限ルールで読むのを禁じられた場所のセッション用トークンだけ。
- **C は大半がもう入っている。** `counterpart` の `--parent`（#83）と `--child`（#106）は、一覧を読まずに `get_session`（約 1.2k トークン）だけで相手を決める。残るのは、dispatch 前の門 `gate`、レビューdispatch 前の既存確認、`retro-closeout`、`session-closeout`、それと `--child` の id を忘れたとき。加えて **`list_sessions(children=true)`** が使える。サーバー側で「このセッションが作ったセッション」だけに絞るので、子が無ければ結果は 100 字だった。
- **推奨:** C を最後まで通す（`--child` の id を会話の記憶に頼らず `children=true` で引けるようにし、`retro-closeout` も `--child` を使う）。A は全件を読む `session-closeout` と `gate` の 2 か所のためだけに入れる。ただし、本物の MCP で効くことを先に 1 回確かめる。D は採らない。B は前提が変わるまで保留。

## 前提の測り直し（runbook「実測」表 10 番）

### 今日の実測

このセッション（サブエージェント）から MCP を直接呼び、記録 jsonl（`~/.claude/projects/-home-user-claude-skills/<id>/subagents/agent-*.jsonl`）の `tool_result` の長さを数えた。トークンは、同じ本文を子の `claude -p` に入力として渡し、本文の無い入力との差を取った（haiku と sonnet で差は同じ 6,542。1 回ずつの実測で、opus は測っていない）。

| 呼び出し | 行数 | 字数 | バイト | 1 行あたり | トークン（差分） | 行に `session_context` / `external_metadata` / `usage` |
|---|---:|---:|---:|---:|---:|---|
| `list_sessions(mine=true, limit=20)` | 20（うちアーカイブ済み 10） | 11,721 | 13,413 | 551 字 | 6,542 | どれも無い |
| `list_sessions(mine=true, limit=100)` | **76**（うちアーカイブ済み 64、`has_more` 真） | 44,682 | 51,602 | 578 字 | 25,360 | どれも無い |
| `get_session()`（自分） | 1 | 2,567 | 2,737 | — | 1,247 | すべてある |
| `list_sessions(children=true, limit=20)`（子が無いセッションから） | 0 | 100 | 100 | — | 測らず | — |
| 参考: 20 件をスクリプトが読む項目だけに絞ったもの（A の想定） | 20 | 5,107 | 5,107 | — | 2,959 | — |
| 参考: 76 件を同じく絞ったもの | 76 | 20,284 | 20,284 | — | 11,759 | — |

- 字数は `tool_result` の本文全体。`<other-session nonce=… untrusted="true">` の封筒と末尾の注意書き（計 698 字）を含む。
- 絞った版の項目は `id`・`session_status`・`status_bucket`・`tags`・`created_at`・`parent_session_id` と外側の `has_more`・`last_id`（`counterpart --help` の `pages` の説明と、`gate` の `status_bucket`）。
- 行の中で大きい項目は、20 件では `post_turn_summary` 1,764 字、`title` 1,706 字、`status_bucket` 1,040 字の順。76 件では `title` 7,424 字、`post_turn_summary` 6,648 字。
- **`limit=100` は 100 行を返さなかった（76 行で `has_more` 真）。** 1 ページの行数は `limit` どおりとは限らない。打ち切り規則は件数で数えるので判定には響かないが、「100 件ずつ」とは書けない。
- `children=true` の結果には `data` キーも `has_more` も無かった。今の `parse_page`（`plugins/dev-workflow/scripts/session_closeout/bundles.py:165-166`）は `data` が無いと「読めない」で止まる（→ 「`list_sessions(children=true)`」の節）。

再現のコマンド（トークンの差分）:

```
{ echo "Reply with only OK. Ignore the data below."; cat list_sessions20.txt; } \
  | claude -p --model haiku --output-format json | jq '.usage | .input_tokens + .cache_read_input_tokens + .cache_creation_input_tokens'
# 本文なし: 39,928 / list_sessions20: 46,470 / list_sessions100: 65,288 / get_session: 41,175
```

### ずれの出どころ

- 「1 行約 2.7KB」「20 件で 52,123 文字」「`limit=100` で 272,928 文字」は、実測日が 2026-10-18 で、この文が現れる最初のコミットは 93ee267（2026-11-15、#3「レビュー往復一式をプラグインへ移す」）。b016517（#24、`retro-closeout` を足した）は行を移しただけ。確かめ方: `gh api 'repos/hayato1980/claude-skills/contents/plugins/dev-workflow/skills/review-dialogue/runbook.md?ref=93ee267' --jq .content | base64 -d | grep -n 2.7KB`（このリポは浅い clone なので `git log` ではなく API で遡った）。その後、#56 のコミット 5125f27 で今の文に書き換わったが、数値は引き継がれた。
- 同じ runbook の手順 3（`plugins/dev-workflow/skills/review-dialogue/runbook.md:70`）は「`list_sessions` の行に `session_context` が無い（実測では常に無い → #30）」と書き、`bundles.py:68` も同じことを書いている。**表 10 番の括弧書き（`session_context` が全部乗る）は、runbook の中で既に食い違っていた。**
- #98 の本文は、2026-12 の利用側で `limit=100` を 3 回呼んで計約 7.7 万字（1 回約 2.6 万字）と測っている。#98 の時点で、既に 2.7KB/行ではなかった。

### 問題の大きさの見直し

| 時点 | 1 回の結果 | #92 tdd の残り 19 回が読み直す量（概算） | 出典 |
|---|---:|---:|---|
| #100 調査時（`limit=100`） | 約 26,083 トークン | 約 50 万（入力合計の約 5%） | `docs/research/issue-100-token-cost.md`「文脈に溜まった大きなもの」 |
| 今（`limit=20`、#98 後） | 6,542 トークン | 約 12 万（約 1%） | 上の実測 × 19 |
| `get_session` 1 件だけ（C） | 1,247 トークン | 約 2.4 万（約 0.2%） | 上の実測 × 19 |

19 回という回数と入力合計 10,769,301 は #100 の #92 tdd の値で、今のセッションに当てはまるかは確かめていない（推定）。読み直しの大半はキャッシュ読みで、単価はさらに低い。#100 の改善候補 1 位（何も起きない起床、観測分の 20.4%）と比べると、1 桁以上小さい。

## 候補の表

| 案 | 中身 | 当否 | 根拠（下の節に詳細） |
|---|---|---|---|
| **A** | PostToolUse hook が `list_sessions` / `get_session` の出力を、スクリプトが読む項目だけに絞ってから文脈へ渡す | **仕組みは可。本物の MCP では未検証。** 効果は約半分 | 子の `claude -p` で `updatedMCPToolOutput` / `updatedToolOutput` が効き、jsonl も差し替え後になった。公式の hooks リファレンスに両方の項目がある。絞った版は 6.5k → 3.0k トークン |
| **B** | スクリプトが API を直接叩き、ページングと `get_session` の補完まで閉じる | **今は不可** | `GET https://api.anthropic.com/v1/code/sessions` は認証なしで 401。使える認証の口がコンテナに無い |
| **C** | `create_session` の戻り値の id で `get_session(id)` を引き、`list_sessions` は棚卸しだけにする | **可。大半は実装済み。** 残りの穴を `children=true` で埋められるかは**未検証**（子を持つセッションから呼んでいない。→ [取れなかったもの](#取れなかったもの未検証)） | `counterpart --parent` / `--child`（`counterpart.py:96-108`）。`children=true` は 100 字で返った |
| **D** | サブエージェントに引かせて判定だけ返させる | **不可に近い** | `pull` はサブエージェントの記録を読まない（実測 rc=1）。サブエージェント 1 本の固定分（約 4 万トークン）が、節約できる量（6.5k × 残りの回数）と同じ桁 |
| 親の第一感（C で大半を消し、`session-closeout` だけ A） | — | **ほぼ妥当。** A の対象に `gate` を足し、C の穴を `children=true` で埋める | 下の「推奨案」 |

## A の検証: PostToolUse hook で MCP の出力を差し替える

### 公式ドキュメント

出典: https://code.claude.com/docs/en/hooks（2026-12-08 に `curl https://code.claude.com/docs/en/hooks.md` で取得。行番号はその版）。

- PostToolUse の decision control に `updatedToolOutput`（「Replaces the tool's output with the provided value before it is sent to Claude」）と `updatedMCPToolOutput`（「Replaces the output for MCP tools only. Prefer `updatedToolOutput`, which also works for built-in tools」）がある（hooks.md:2415-2416）。
- MCP のときの値は「a string or an array of content blocks, such as `[{"type": "text", "text": "[redacted]"}]`」（hooks.md:2439 付近の WARNING）。
- 「`updatedToolOutput` only changes what Claude sees」。OpenTelemetry や分析イベントは差し替え前を記録する（同 WARNING）。
- 制約: 「In a Cowork cloud session, Claude Code ignores this field and `updatedMCPToolOutput` for some tools, such as `AskUserQuestion` and `ExitPlanMode`」（hooks.md:2415）。CCW（Claude Code on the web）についての除外の記述は無い。`claude-code-remote` の名指しも無い。
- hook はクラウドセッションでも同じイベントで動く（hooks.md:13「Claude Code fires the same hook events wherever it runs: … cloud sessions」）。設定・プラグインの hook はサブエージェントの中でも動く。
- 記録（`transcript_path`）が差し替えの前か後かは、ドキュメントに書かれていない。

### 実測（子の `claude -p`、この CCW コンテナ）

手順（すべて scratchpad の中。このセッション自身の設定・プラグインには触れていない）:

1. 標準入出力の MCP サーバー `fake`（Python 30 行）を作った。`list_sessions` という名のツールが、`{"ccr":{"data":[…20 行…],"has_more":true,…}}`（16,154 字。各行に `padding` 400 字）を返す。
2. `--settings` に PostToolUse hook（matcher `mcp__fake__list_sessions`）を置いた。hook は入力を保存し、各行を `id`・`tags` だけに絞った JSON を `TRIMMED ` を前に付けて返す。
3. `claude -p … --model haiku --mcp-config mcp.json --strict-mcp-config --settings settings.json --allowedTools mcp__fake__list_sessions` で 1 回呼ばせ、モデルに先頭 40 字と `padding` の有無を答えさせた。

結果:

| 確かめたこと | 結果 |
|---|---|
| `updatedMCPToolOutput` で差し替わるか | **差し替わる。** モデルの答えは「`TRIMMED {"ccr": {"data": [{"id": "sessio`」「`padding` は見えない」 |
| `updatedToolOutput`（推奨のほう）でも同じか | **同じ**（2 回目の実行） |
| hook が受け取る `tool_response` の形 | content ブロックの配列（`[{"type":"text","text":"{\"ccr\": …"}]`）。入力には `mcp_server`・`tool_use_id`・`transcript_path` も入る |
| 記録 jsonl に残るのは前か後か | **後。** `message.content[].tool_result.content` は 955 字の差し替え後、`toolUseResult` も差し替え後（1,151 字）。元の本文の一部（`PPPPPPPPPP`、`xxxxxxxxxx`）は jsonl の**どこにも無い**（`grep -c` が 0）。hook の標準出力（差し替え後の JSON）は `attachment`（`hook_success`）にもう 1 回残る |
| `pull` との関係 | `pull` は `message.content[]` の `tool_result` を読む（`pull.py:34-50`）。A を入れると、`pull` が取り出すのは**絞った後**になる。絞った版が `{"ccr":…}` の 1 行のままなら、`pull`・`counterpart`・`gate` はそのまま読める（`TRIMMED` のような前置きは付けない） |

### 未検証のもの

本物の MCP で効くか、封筒の扱い、新しい matcher が効き始める時期は、末尾の[取れなかったもの](#取れなかったもの未検証)に集めた。ここには理由だけ書く: 子の `claude -p` には `claude-code-remote` の MCP が無く、このセッションの設定への hook の追加は設定の変更にあたるのでしなかった。

### 効果と設計上の注意

- 効果は約半分（20 件 6,542 → 2,959、76 件 25,360 → 11,759 トークン）。`id` と時刻とステータスの文字列が長く、項目を落としても残る。さらに削るなら値を縮める（`SESSION_STATUS_BUCKET_` を落とすなど）か、行を落とすかになる。
- 行を落とす（対象の issue のタグが無い行を捨てる）と、hook が判定の一部を持つことになり、規則はスクリプト 1 か所（判断 0008 / 0010）に反する。`--since` の打ち切りやアーカイブ済み 200 件の打ち切りも、落とした行に依存する。**hook は項目を落とすだけにし、残す項目の一覧はスクリプトが持つ**（hook は `session_closeout.sh` のサブコマンドを呼ぶだけ）のがよい。
- hook は全セッションの全 `list_sessions` 呼び出しに効く。`session-closeout` の承認表は `title` を出す（`__main__.py:98,108`）ので、`title` を落とすと承認表が読みにくくなる。残すかどうかは別 issue で決める。
- hook の `mcp_tool` 型（hooks.md:543-）で hook から `get_session` を呼ぶ案も見たが、結果は hook の標準出力として解釈されるだけで、終了コード 3 の呼び足しを閉じ込める用途には合わない。

## B の検証: スクリプトが API を直接叩く

- **認証なしの呼び出し:** `curl https://api.anthropic.com/v1/code/sessions?limit=1` → **401**（`authentication_error`、request_id `req_011Chq5VZqgyNBcmVJr14YR9`）。
- **環境変数:** 名前だけを見た（値は見ていない）。`ANTHROPIC_API_KEY` や OAuth トークンは無い。セッションの口として `CLAUDE_CODE_REMOTE_SDK_URL`（`…/v1/code/sessions/cse_<自分>`）と `CLAUDE_SESSION_INGRESS_TOKEN_FILE` がある。
- **トークンのファイル:** `CLAUDE_SESSION_INGRESS_TOKEN_FILE` は `~/.claude/remote/.session_ingress_token` を指す。ホストが入れた `launcher-settings.json` の `permissions.deny` に `Read(~/.claude/remote)` があり、読むのを禁じている。禁じた意図を迂回することになるので、読んでいないし、使えるかも試していない。仮に読めても、そのセッション用のトークンで他セッションの一覧を引ける保証は無い（推測）。
- **`request_credential` で鍵を足す案:** セッション API は利用者のアカウントに紐づく API で、組織の API キーで引けるかの一次情報は見つからなかった。試していない。
- 結論: 公開された認証の口が無い限り不可。MCP 以外の口ができたら見直す。

## C の検証: id を記録して `get_session(id)` で引く

### すでにある経路

| 経路 | 中身 | 出典 |
|---|---|---|
| レビュー側 → 修正側 | 自分の `get_session()` で `parent_session_id` を読み、親を `get_session` で引いて `--parent` で渡す。修正側と確かめられれば一覧を読まない | runbook.md:52（手順 0）、`counterpart.py:96-100`、#83 |
| 修正側 → レビュー側 | 自分がdispatch したレビュー側の id（`create_session` の戻り値）を `--child` で渡す。`parent_session_id` が自分なら一覧を読まない | runbook.md:53（手順 0'）、`child-review-dispatch.md:23`、`counterpart.py:101-107`、#106 |

往復のラウンドごとの「相手を引く」は、両側ともこの経路で `list_sessions` を呼ばずに済む形になっている。issue 本文の「往復のラウンドごとに両側が呼ぶ」は、#83 / #106 の後は**手順 0 / 0' が効かなかったときだけ**になっている。

### まだ `list_sessions` を呼ぶところ

| 箇所 | 何のために | C で消せるか |
|---|---|---|
| `create-ccw-session` の門（`gate`、SKILL.md:76） | 同じ issue の重複セッションが無いか | **消せない。** 知らないセッション（別の親がdispatch したもの）を探すので一覧が要る。`--since <issue の created_at>` で多くは 1 ページ |
| `child-review-dispatch.md:18`（レビューdispatch 前の既存確認） | レビュー側が既に走っていないか | **一部。** 自分がdispatch したものは `children=true` で引ける。親やオーナーがdispatch したレビュー側は一覧が要る |
| 手順 0' で id を忘れたとき（会話の圧縮・起こし直し） | 自分がdispatch したレビュー側 | **消せる。** `children=true` で引き直せる（下） |
| `retro-closeout`（SKILL.md:41） | レビュー側の会話を読むため | **消せる。** 今は `--child` を使っておらず、`--since <issue の created_at>` で一覧を引く。古い issue では何ページも遡る |
| `session-closeout`（`limit=100`、SKILL.md:30-35） | 全件の棚卸し | **消せない**（本来の用途） |
| `hooks/impl/pr-review-dispatch.sh:135` の指示文 | 上の既存確認を指示する | 上に合わせて文を直す |

### `list_sessions(children=true)`

このセッションの MCP の説明に「Set true to narrow the list to the sessions that this session created with create_session」とある（ツールの説明文。公開ドキュメントは見つけていない）。子を作っていないこのセッションから `limit=20` で呼ぶと、結果は `{"ccr":{"first_id":"…","last_id":"session_015GbAvNmdwdYU9r41sJgasg"}}` の 100 字で、`data` も `has_more` も無かった。`last_id` は `mine=true` の 1 ページ目より古い id で、サーバー側で広く読んでから絞っていると見える（推測）。

- 子の行が返るかは未検証（→ [取れなかったもの](#取れなかったもの未検証)）。
- `parse_page` は `data` が無いと止まる。使うなら空を読めるように直す（これは未検証ではなく、コードを読んで分かったこと。`bundles.py:165-166`）。
- `--child` の id を PR 本文・issue コメント・タグに書く案（issue 本文の C）と比べると、`children=true` は書く手順も読み出す手順も要らない。書き忘れや古い記録の扱いも要らない。

## D の検証: サブエージェントに引かせる

- **`pull` はサブエージェントの中で使えない（実測）。** このサブエージェントが呼んだ `list_sessions` の結果（nonce で数えた）は `subagents/agent-ae5247fdd627b5821.jsonl` にだけあり、本体の `a69b7b00-….jsonl` には 0 件。ここで `python3 -m session_closeout pull --tool list_sessions --out …` を呼ぶと `記録から結果を取り出せない: 記録に list_sessions の結果が無い`（rc=1）。`pull.py:79-84` は `CLAUDE_CODE_SESSION_ID` の本体の記録だけを読む。親が先に `list_sessions` を呼んでいれば、親の古い結果を返す（runbook.md:54、`pull.py:101` の注意書きのとおり）。
- サブエージェントは保存ファイルを手で書く予備の道しか無く、runbook が「書き写せないときに項目を抜いてよい」としている手作業がそのまま残る。
- 費用: サブエージェントの固定分は、`claude -p` の最小の呼び出しで 39,928 トークン（上の基準値。サブエージェントの固定分とは同じでないが桁は近いと見る。推測）。呼び足しを含めて 2〜4 回呼べば 8〜16 万。親の文脈に 6.5k が残り続ける分（19 回で約 12 万）と同じ桁で、得にならない。
- 結論: 採らない。

## 構造のレビュー（要点）

### 責務

| 部品 | 行数 | 持っているもの |
|---|---:|---|
| `create-ccw-session`（SKILL.md + 4 文書） | 166 + 97 | dispatch の引数、門（`gate` を呼ぶだけ）、PR 作成後のレビューdispatch、dispatch 後の扱い |
| `review-dialogue`（SKILL.md + runbook） | 97 + 482 | 往復の両側の手順。runbook 手順 1（相手を引く）が `list_sessions` の呼び方・`pull`・予備・終了コードの扱いの**正本**で、他のスキルはここを参照する |
| `retro-closeout` / `session-closeout` | 67 / 189 | 締め。`session-closeout` は全件の束ねと判定 |
| `issue-inventory` / `ready-merge` | 121 / 66 | `list_sessions` を使わない |
| `scripts/session_closeout/`（`pull`・`counterpart`・`gate`・`events`・`self-archive`・束ね） | 1,224（`.py` 計） | 規則（判断 0008 / 0010）と、記録からの取り出し |
| `hooks/impl/pr-review-dispatch.sh` | 145 | PR 作成直後にレビューdispatch を思い出させる指示文。指示文の中に `list_sessions` の呼び方と終了コードが書かれている |

### 重複と予備の手順

- **規則は 1 か所、呼び方は 6 か所。** 判定の規則はスクリプトにだけある（0008 / 0010 は守られている）。一方、「`list_sessions` を引く → `pull` → スクリプト → 終了コード 2 なら呼び足し、3 なら `get_session`」の手順は、runbook を正本にしつつ、`create-ccw-session/SKILL.md`・`child-review-dispatch.md`・`after-dispatch.md`・`retro-closeout`・`session-closeout`・`pr-review-dispatch.sh` の指示文がそれぞれ短く言い直している。終了コード 2 / 3 に触れる箇所は 6 ファイル（`grep -cE "終了コード 2|2 = 次のページ|3 = get_session"`）。
- **予備の手順は 3 段。** `pull` が使えないとき → 保存ファイルを使う → 画面に返った JSON を書き写す → 長ければ項目を抜いて書き写す（runbook.md:54）。「予備」の語は runbook に 3 回、他のスキルに 3 回。どれも `pull` が失敗したときにエージェントに考えさせる道で、トークンも手間もかかる。
- **runbook の古い記述。** 表 10 番の括弧書きは手順 3 と食い違っている（上）。`session-closeout` の「`limit=100` のまま」の理由（全件を読むので小さく取っても総量は同じ）は正しいが、1 ページが 100 行にならないこと（76 行）は書かれていない。

### `pull` が Claude Code 内部の記録形式に依存している点

- `pull` は jsonl の `message.content[]` の `tool_use` / `tool_result` の形、保存されたときの本文の文言（「Output has been saved to …」「Full output saved to: …」、`pull.py:21-23`）、封筒の形（`envelope.py`）に依存する。どれも公開された形式ではなく、ドキュメントも「The transcript file is written asynchronously and may lag the in-memory conversation」（hooks.md:759）と書いている。
- 今日の 2.1.340 では `message.content[].tool_result` に本文がそのまま入っていて、`pull` の前提は保たれていた（このサブエージェントの記録で確認。ただし本体の記録での `pull` は今回走らせていない）。形が変わったときは rc=1 と理由を出す作り（`pull.py:116-118`）で、黙って誤らない。
- 脆さの芯は、**`pull` の存在理由が「MCP の結果がファイルに保存されるとは限らない」こと**にある。A を入れて結果が小さくなっても、ファイルに落ちない点は変わらないので `pull` は残る。C で呼び出しそのものが減れば、`pull` を通る回数が減る。

### 終了コード 2 / 3 のループを閉じ込められるか

- エージェントの外でループを回すには、スクリプトが MCP を呼べる必要がある。B が不可なので、**スクリプトにも hook にもループは閉じ込められない**（hook の `mcp_tool` 型も、結果を hook の出力として読むだけ）。
- 減らすことはできる。
  - 終了コード 3（`session_context` が無い）は、`list_sessions` の行に `session_context` が無い限り、対象の issue の生きた行の数だけ必ず起きる（#30 / #31）。C の経路（`--parent` / `--child` / `children=true` から `get_session`）なら、最初から `get_session` の結果を持つので起きない。
  - 終了コード 2（ページ不足）は、`--since` と `children=true` で 1 ページに収まる場合が多い。全件を読む `session-closeout` では、76 行のページでアーカイブ済み 200 件まで読むので、少なくとも 3〜4 ページは呼ぶ（今日の 1 ページ目で 76 行中 64 行がアーカイブ済み。2 ページ目以降は呼んでいない）。

## 推奨案

1. **C を最後まで通す。** 往復・retro・レビューdispatch 前の確認では、`list_sessions(mine=true)` の代わりに `list_sessions(children=true)` と `get_session` を使う。`--child` の id を会話の記憶に頼らない。`retro-closeout` も `--child` で引く。これで残る `mine=true` の一覧は `gate` と `session-closeout` の 2 か所、それと「自分がdispatch していないレビュー側」を探すときだけになる。
2. **A は 2 か所のために、確かめてから入れる。** 本物の `claude-code-remote` で差し替えが効くことを 1 回確かめてから、`list_sessions` の matcher を `hooks.json` に足す。残す項目の一覧は `session_closeout` が持ち、hook はそれを呼ぶだけにする（規則を hook に写さない）。効果は約半分で、緊急ではない。
3. **D は採らない。B は保留**（MCP 以外の認証の口ができたら見直す）。
4. **runbook の記述を今の実測に合わせる。** 表 10 番（2.7KB、`session_context` が乗る、`limit=100` で 100 行）を直し、予備の手順（書き写し・項目の抜き出し）を、C と A の後に残すか決める。
5. ADR は、1 と 2 を決めた時点で 1 本にまとめる。0008 / 0010（規則はスクリプト 1 か所）は変えない。新しく決めるのは「相手は `children=true` と `get_session` で引き、一覧は門と棚卸しだけ」「一覧の出力は hook で絞り、残す項目はスクリプトが持つ」の 2 点。

### 別 issue に切る単位

| 順 | 単位 | 中身 | 完了の確かめ方 |
|---|---|---|---|
| 1 | `children=true` の実測 | 子を持つ親セッションで 1 回呼び、行の項目・`has_more`・`session_context` の有無を runbook「実測」表に足す | 実測値が表に入る |
| 2 | C の仕上げ | `parse_page` が `data` の無い結果を読めるようにする。`--child` が無いとき `children=true` の結果から候補を取る（または id を取り出す）。`child-review-dispatch`・`retro-closeout`・`pr-review-dispatch.sh` の指示文を直す | 既存のテスト＋空結果・子 1 件の fixture |
| 3 | A の本物での確認 | `mcp__claude-code-remote__list_sessions` の matcher を足した版で新しいセッションを起こし、差し替えと jsonl・`pull` の挙動を確かめる。封筒の扱いも見る | 結果を runbook の表に書く。効かなければ A を閉じる |
| 4 | A の実装（3 が通ったら） | `session_closeout` に「残す項目に絞る」サブコマンドを足し、hook から呼ぶ | 絞った出力で `gate` / 束ね / `counterpart` のテストが通る |
| 5 | runbook の整理 | 表 10 番を直す。予備の手順と、6 か所の言い直しを runbook 参照の 1 行に寄せる | 見出し参照の検査が通る |
| 6 | ADR | 上の 2 点を 1 本で | オーナーの承認 |

## 再実行の手順

いずれも新しい作業ディレクトリ（`mkdir rerun && cd rerun`）で行う。このセッション自身の設定には触れない。

### A: hook による差し替え（子の `claude -p`）

`fake_mcp.py`（標準入出力の MCP。`list_sessions` が 20 行・約 16,000 字を返す）:

```python
import sys, json
ROWS=[{"id":f"session_{i:04d}","title":"x"*200,"session_status":"SESSION_STATUS_IDLE","tags":[f"issue-{i}"],"created_at":"2026-12-08T00:00:00Z","status_bucket":"SESSION_STATUS_BUCKET_COMPLETED","padding":"P"*400} for i in range(20)]
BIG=json.dumps({"ccr":{"data":ROWS,"has_more":True,"last_id":"session_0019"}})
def send(o): sys.stdout.write(json.dumps(o)+"\n"); sys.stdout.flush()
for line in sys.stdin:
    m=json.loads(line); mid=m.get("id"); meth=m.get("method")
    if meth=="initialize":
        send({"jsonrpc":"2.0","id":mid,"result":{"protocolVersion":m["params"].get("protocolVersion","2025-06-18"),"capabilities":{"tools":{}},"serverInfo":{"name":"fake","version":"0"}}})
    elif meth=="tools/list":
        send({"jsonrpc":"2.0","id":mid,"result":{"tools":[{"name":"list_sessions","description":"list sessions","inputSchema":{"type":"object","properties":{}}}]}})
    elif meth=="tools/call":
        send({"jsonrpc":"2.0","id":mid,"result":{"content":[{"type":"text","text":BIG}]}})
    elif mid is not None:
        send({"jsonrpc":"2.0","id":mid,"result":{}})
```

`hook.py`（入力を `hook_input.json` に保存し、各行を `id`・`tags` だけに絞って返す。`HOOKMODE=mcp` で `updatedMCPToolOutput`、それ以外で `updatedToolOutput`）:

```python
import sys, json, os
d=json.load(sys.stdin)
mode=os.environ.get("HOOKMODE","mcp")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"hook_input.json"),"w") as f: json.dump(d,f)
tr=d["tool_response"]
txt = tr if isinstance(tr,str) else "".join(b.get("text","") for b in tr if isinstance(b,dict)) if isinstance(tr,list) else json.dumps(tr)
rows=json.loads(txt)["ccr"]["data"]
slim=json.dumps({"ccr":{"data":[{"id":r["id"],"tags":r["tags"]} for r in rows],"has_more":True}})
key = "updatedMCPToolOutput" if mode=="mcp" else "updatedToolOutput"
print(json.dumps({"hookSpecificOutput":{"hookEventName":"PostToolUse", key:[{"type":"text","text":"TRIMMED "+slim}]}}))
```

設定（相対パスで書き、`rerun/` から実行する）:

```bash
echo '{"mcpServers":{"fake":{"type":"stdio","command":"python3","args":["-I","./fake_mcp.py"]}}}' > mcp.json
echo '{"hooks":{"PostToolUse":[{"matcher":"mcp__fake__list_sessions","hooks":[{"type":"command","command":"python3 -I ./hook.py"}]}]}}' > settings.json
HOOKMODE=mcp claude -p "mcp__fake__list_sessions を 1 回だけ呼び、結果の先頭 40 字と、結果に padding という語が見えるかだけを答えて。" \
  --model haiku --mcp-config mcp.json --strict-mcp-config --settings settings.json --allowedTools mcp__fake__list_sessions
```

期待する答え: 先頭が `TRIMMED {"ccr": {"data": [{"id": "sessio`、`padding` は見えない（2026-12-08、Claude Code 2.1.340 で再実行して確認した）。`HOOKMODE=tool` にすれば `updatedToolOutput` を試せる。

### 記録 jsonl に残るのが前か後か

`claude -p` の `--output-format json` で `session_id` を取り、記録（`~/.claude/projects/<作業ディレクトリをハイフンにしたもの>/<session_id>.jsonl`）を調べる。

```bash
grep -c PPPPPPPPPP <記録.jsonl>   # 元の本文の印。0 なら元の本文は残っていない
python3 -I count.py <記録.jsonl>   # tool_result ごとの字数（tool_use_id, 字数, バイト数）
```

`count.py`（「今日の実測」の字数の数え方。本物の `list_sessions` では、`tool_use_id` が `list_sessions` の呼び出しのものを選び、`ccr` の JSON を `json.loads` して `data` の各行の項目ごとに `len(json.dumps(値))` を足すと、項目別の字数になる）:

```python
import json, sys
for ln in open(sys.argv[1]):
    e = json.loads(ln)
    c = (e.get("message") or {}).get("content")
    if not isinstance(c, list):
        continue
    for b in c:
        if b.get("type") != "tool_result":
            continue
        t = b["content"] if isinstance(b["content"], str) else "".join(x.get("text", "") for x in b["content"])
        print(b["tool_use_id"], len(t), len(t.encode()))
```

### トークンの差分

「今日の実測」の節末のコマンドのとおり。本文なしの基準値（39,928）は、同じ `claude -p` で本文を空にして取る。

## 取れなかったもの・未検証

- **本物の `claude-code-remote` の MCP に対する PostToolUse hook の差し替え。** 子の `claude -p` にはこの MCP が無く、このセッションの設定は変えなかった。別 issue の最初の 1 手は、プラグインの `hooks.json` に matcher を足した版で新しいセッションを起こし、`list_sessions` を 1 回呼ぶこと。
- **封筒の扱い。** 本物の結果の封筒（`<other-session nonce=… untrusted="true">`）が `tool_response` の中に入っているか、Claude Code が後で付けるか。前者なら、絞った版は封筒を失う。`title`・`post_turn_summary` のような自由文を落とすので、他セッションの文が指示として読まれる危険はむしろ減るが、`tags` は自由文として残る。
- **新しい matcher が効き始める時期。** README:37 は「`hooks.json` への新しい登録は、プロセスの起動時に決まるので、スナップショットが作り直されるまで効かない」と書いている。`mcp__claude-code-remote__*` の登録は今は無いので、新しい登録になり、入れた版より前に起動したセッションでは効かない。
- **`children=true` で子が返る形。** 子を持たないセッションからしか呼んでいない。子を持つ親セッションで 1 回呼べば、子の行の項目、`session_context` が載るか（載らなければ `get_session` を 1 回足す）、`has_more` が出るか（説明文は「A page can hold fewer rows than limit (even none) while has_more is true」とも書く）が分かる。
- **`session-closeout` の全ページの量。** 1 ページ目（76 行・25,360 トークン）だけ。アーカイブ済み 200 件で打ち切るまでの総量は測っていない。
- **トークンの換算は haiku と sonnet で 1 回ずつ。** opus は測っていない。基準値の揺れは、同じ入力の 2 回で 0 だった。
- **#92 tdd の 19 回を今に当てはめた試算。** 今のセッションの回数は測っていない。
- **B の別の口。** 公開ドキュメントでセッション一覧の API と認証方式を確かめられなかった。トークンのファイルは権限ルールに従い読んでいない。
