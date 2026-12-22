---
name: session-closeout
description: "仕事を終えた CCW セッションを締める。会話にしか無い知見を issue へ着地させ、後続タスクを起票・dispatch し、最後にアーカイブする（承認表 1 枚で一括）。「セッションを締めて」「アーカイブして後続を dispatch して」で発動。"
argument-hint: "[#NNN ...]"
allowed-tools: Skill(dev-workflow:create-ccw-session), mcp__claude-code-remote__list_sessions, mcp__claude-code-remote__get_session, mcp__claude-code-remote__list_events, mcp__claude-code-remote__create_session, mcp__claude-code-remote__archive_session, mcp__claude-code-remote__unarchive_session, Bash(scripts/ci/session_closeout.sh*), Bash(gh api:*), Bash(grep:*), Bash(jq:*), Bash(ls:*), Bash(sort:*), Bash(tail:*), Read
---

マージ済みの子は自分で [`retro-closeout`](../retro-closeout/SKILL.md) を回して閉じる。このスキルはそこから漏れた束を拾う。

**親セッションで走らせる。** 直接開いたセッションなら `/model opus` に上げてから回す。

**`<根>`**: このスキルの base directory の `../..`（プラグインの根）の絶対パス。

**引数の規約（正準はここ）**: 引数は issue 番号に加えて、issue を持たない PR を `PR#<番号>` で取る（スクリプトの `--pr <番号>`）。番号があれば、その `issue-<番号>` / `pr-<番号>` タグを持つセッションだけが対象になる。番号が無ければ、archive されていない dispatch 済みセッションの全件が対象になる。どちらのタグも持たないセッション（オーナーが手で開いたもの）は対象にしない。

---

## 手順

### 1〜2. 対象を引き、束ねて判定する（スクリプト）

**エージェントがやるのは、スクリプトが頼む MCP 呼び出しを呼んで再実行することだけ。** 束ね・判定・ページ送り・`get_session` の補完の要否はスクリプトが決め、結果は記録（jsonl）から読む。

```bash
scripts/ci/session_closeout.sh --plugin-root <根> [--issue NNN ...] [--pr NNN ...] [--repo owner/repo] [--format json]
```

- 終了コード 2 の間は標準エラーの `次:` 行に従って再実行する（`list_sessions` の続きのページも `get_session` の補完も同じ。初回は `--cursor` を付けない）
- 終了コード 0 で判定の表が出る。1 は人へ渡す（stderr に理由）
- 全ページを読む。ただし**アーカイブ済みの行が末尾から 200 件続いたら打ち切る**（一覧は新しい順）。打ち切りは出力に「打ち切り: …」と出る（json は `truncated_after_archived_sessions`）。件数は固定
- 役割（レビュー側 / 修正側）は、`get_session` の `revision` が `claude/issue-<番号>` そのものかで決める（`list_sessions` の行には無いので、スクリプトが `call` 行で頼む）。フロー語のタグでは決めない
- 記録を読めないとき（サブエージェントの中など）の予備の入口は、[判断 0018](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md) §2 と `--help` が正本
- 引数の issue 番号は `--issue`、`PR#<番号>` は `--pr` で渡す（どちらかを渡したら、渡していない側の種類は対象にしない）。対象のリポは `git remote origin` から読む（`--repo` で上書き）。自分自身は `CLAUDE_CODE_REMOTE_SESSION_ID` から除外する（`--self-id` で上書き）
- 出力は束ごとの 1 行（判定・理由・issue と PR の状態・セッションの役割と `status_bucket`）と、対象外にしたセッションの理由。この行を承認表（手順 5）の下書きにする
- GitHub は `GH_TOKEN`（無ければ `GITHUB_TOKEN`）で REST を直接読む。許可ルール `Bash(scripts/ci/session_closeout.sh*)` が無いと止まる（導入は README「各リポに置く中継スクリプト」）
- `status_bucket` が欠けている・既知の 5 値以外のセッションがあれば、その id と値を出して終了コード 1 で止まる

束ね方:

- archive 済み・自分自身・別リポのセッション・`issue-<番号>` / `pr-<番号>` のどちらのタグも持たないセッションは対象外
- `issue-<番号>` タグで束ねる。同じ番号の修正側とレビュー側は**1 つの束**
- `pr-<番号>` タグ（issue を持たない PR のレビュー dispatch）は **PR 束**として別に束ねる。判定は PR の state だけで行う（open / draft は未了、merged と未マージの closed は終了。「残作業の候補」は出さない）。レビュー側は `revision` が PR の head ブランチ名のもの
- PR は head `claude/issue-<番号>`（`state=all`）で引き、下の 2 つの表を当てる

先に下の 2 行を当てる。どれかに当たればその判定で確定する。

| 判定 | 条件 | この後 |
|---|---|---|
| **未了** | PR が open（draft を含む）／`status_bucket` が `working`／オーナーへの質問に答えが付いていない | 何もしない。承認表には「残す」として理由だけ載せる |
| **要確認** | `status_bucket` が `failed` か `blocked` | アーカイブしない。承認表で状況を書いてオーナーに判断を仰ぐ |

どちらにも当たらなければ、PR と issue の状態の組で決める。

| PR | issue | 判定 | この後 |
|---|---|---|---|
| merged | closed | **終了** | 手順 3 へ |
| merged | open | **終了** | 手順 3 へ。issue そのものを手順 4 の候補に入れる（残作業があれば dispatch し、無ければクローズを提案する行を承認表に置く） |
| closed（未マージ） | closed | **終了** | 手順 3 へ（見送りや重複で閉じたもの） |
| closed（未マージ） | open | **要確認** | 作業を捨てたのか、作り直す途中なのかを会話から書き出して判断を仰ぐ |
| 無し | closed | **終了** | 手順 3 へ（grilling・research などで閉じたもの） |
| 無し | open | スクリプトは **会話で判定** を返す。最後のターンで成果（結論・調査結果）を出し切っていれば **終了**、読み取れなければ **要確認** | 終了なら手順 3 へ。issue は手順 4 の候補に入れる |

「オーナーへの質問に答えが付いていない」だけは会話を読まないと分からないので、スクリプトは見ない。手順 3 で見つけたら、その束を**未了**に戻す。

完了条件: スクリプトが終了コード 0 で返り、対象の全セッションが、どれかの束に入っているか「対象外（理由つき）」になっている。

**束は丸ごと判定する。** 修正側が終わっていてもレビュー側が往復の途中なら、束全体が未了になる。CI が赤い PR やコンフリクトを抱えた PR は未了で、直すのは修正側（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)）。このスキルは直さない。

### 3. そのセッションにしか無い知見を拾う

終了と判定した束の各セッションについて、会話の最後のほうを読む。

```
mcp__claude-code-remote__list_events(session_id=<id>, kinds=["user", "assistant", "result"], limit=100)
```

結果がファイルに保存されたら [runbook](../review-dialogue/runbook.md#list_events-の保存ファイルの読み方) の 1 行で読む。最後のユーザー指示から最終ターンまでを読み、足りなければ `before_id=<first_id>` で遡る。読み終えたら、[`landing.md`](./landing.md)「1. 拾う」で書き出して突き合わせる。未回答の問いが見つかったら、その束を**未了**に戻す。

完了条件: 終了と判定した束のセッションを全部読み終え、拾ったものそれぞれに着地先が決まっている。

### 4〜5. 着地先を決め、承認表を 1 枚出す

[`landing.md`](./landing.md)「2. 着地先を決める」「3. 承認表を出す」に従う。

後続の issue を dispatch するかどうか・どのフローかは、[`create-ccw-session`](../create-ccw-session/flow-proposal.md) の「フロー案の出し方」で issue ごとに案を出し、`gate`（フロー語の実在・重複セッション等）も同スキルどおり通す。承認表の dispatch 行の model と effort は、[`dispatch-args`](../create-ccw-session/create-session-args.md#create_session-の引数) の出力から写す（まだ起票していない issue の行は、`--issue` を付けずに流す）。

### 6. OK が出た行だけを、この順で実行する

1. **コメント**（**記録**の再発コメントを含む。書き方は [`landing.md`](./landing.md)「4. 書き込む」）
2. **起票**（**記録**の新規観察 issue を含む。書き方は同上）。採番された番号を、その issue を指す dispatch 行に入れる
3. **dispatch**（`mcp__claude-code-remote__create_session`）。issue の番号が決まってから [`dispatch-args`](../create-ccw-session/create-session-args.md#create_session-の引数) を流し、`do` 行の引数のまま呼ぶ
4. **アーカイブ**（`mcp__claude-code-remote__archive_session`）。**束の行がすべて成功したときだけ**行う。どれかが失敗した束はアーカイブせず、失敗した行と一緒に報告する

アーカイブを最後に回すのは、コンテナが解放されて取りこぼした知見を拾い直せなくなるため。

### 7. 報告する

実行した行ごとに結果を 1 行で返す（起票した issue の URL、dispatch したセッションの `session_id`、アーカイブしたセッション）。未了・要確認として残した束は、理由と一緒に並べる。dispatch したセッションの監視はしない（→ `create-ccw-session` の手順 7）。

---

## 使うツール

| やること | ツール |
|---|---|
| 対象を引く・判定する | `scripts/ci/session_closeout.sh --plugin-root <根>` が `call` 行で頼む `list_sessions` / `get_session` |
| 会話を読む | `list_events`（`kinds` で絞る） |
| issue・PR を読む | `gh api repos/{owner}/{repo}/issues/<番号>`、`pulls`、`pulls/<番号>`、`gh api -X GET search/issues` |
| 重複を確かめる | → [`landing.md`](./landing.md)「重複の確認」 |
| 着地させる | `gh api repos/{owner}/{repo}/issues/<番号>/comments`（コメント）、`issues`（起票）、`issues/<番号>/labels`（ラベル） |
| dispatch する | `create_session`（引数は `session_closeout.sh dispatch-args` の出力） |
| 片付ける | `archive_session`（戻すときは `unarchive_session`） |
