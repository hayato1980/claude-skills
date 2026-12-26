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

- 終了コード 1 は人へ渡す（stderr に理由。`次:` 行があれば従う）
- 許可ルール `Bash(scripts/ci/session_closeout.sh*)` が無いと止まる（導入は README「各リポに置く中継スクリプト」）
- 引数の issue 番号は `--issue`、`PR#<番号>` は `--pr` で渡す（どちらかを渡したら、渡していない側の種類は対象にしない）
- 出力の束ごとの行と、対象外にしたセッションの理由を、承認表（手順 5）の下書きにする

判定の規則は [`judge.py`](../../scripts/session_closeout/judge.py) が持つ。判定ごとにすること:

| 判定 | この後 |
|---|---|
| **未了** | 何もしない。承認表には「残す」として理由だけ載せる |
| **要確認** | アーカイブしない。承認表で状況を書いてオーナーに判断を仰ぐ。未マージで closed の PR と open の issue の組なら、作業を捨てたのか、作り直す途中なのかを会話から書き出す |
| **終了** | 手順 3 へ。issue が open なら、issue そのものを手順 4 の候補に入れる（残作業があれば dispatch し、無ければクローズを提案する行を承認表に置く） |
| **会話で判定** | 最後のターンで成果（結論・調査結果）を出し切っていれば **終了**、読み取れなければ **要確認** |

例外: オーナーへの質問に答えが付いていない束も**未了**。会話を読まないと分からないので、スクリプトは見ない（手順 3 で見る）。

完了条件: スクリプトが終了コード 0 で返り、対象の全セッションが、どれかの束に入っているか「対象外（理由つき）」になっている。

**束は丸ごと判定する。** 修正側が終わっていてもレビュー側が往復の途中なら、束全体が未了になる。CI が赤い PR やコンフリクトを抱えた PR は未了で、直すのは修正側（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)）。このスキルは直さない。

### 3. そのセッションにしか無い知見を拾う

終了と判定した束の各セッションについて、会話の最後のほうを読む。

```
mcp__claude-code-remote__list_events(session_id=<id>, kinds=["user", "assistant", "result"], limit=100)
```

結果がファイルに保存されたら [`landing.md`](./landing.md#list_events-の保存ファイルの読み方) の 1 行で読む。最後のユーザー指示から最終ターンまでを読み、足りなければ `before_id=<first_id>` で遡る。読み終えたら、[`landing.md`](./landing.md)「1. 拾う」で書き出して突き合わせる。未回答の問いが見つかったら、その束を**未了**に戻す。

完了条件: 終了と判定した束のセッションを全部読み終え、拾ったものそれぞれに着地先が決まっている。

### 4〜5. 着地先を決め、承認表を 1 枚出す

[`landing.md`](./landing.md)「2. 着地先を決める」「3. 承認表を出す」に従う。

後続の issue を dispatch するかどうか・どのフローかは、[`create-ccw-session`](../create-ccw-session/flow-proposal.md) の「フロー案の出し方」で issue ごとに案を出し、`gate`（フロー語の実在・重複セッション等）も同スキルどおり通す。承認表の dispatch 行の model と effort は、[`dispatch-args`](../create-ccw-session/create-session-args.md#create_session-の引数) の出力から写す（まだ起票していない issue の行は、`--issue` を付けずに流す）。

### 6. OK が出た行だけを、この順で実行する

1. **コメント**（書き方は [`landing.md`](./landing.md)「4. 書き込む」）
2. **起票**（書き方は同上）。採番された番号を、その issue を指す dispatch 行に入れる
3. **dispatch**（`mcp__claude-code-remote__create_session`）。issue の番号が決まってから [`dispatch-args`](../create-ccw-session/create-session-args.md#create_session-の引数) を流し、`do` 行の引数のまま呼ぶ
4. **アーカイブ**（`mcp__claude-code-remote__archive_session`。戻すときは `unarchive_session`）。**束の行がすべて成功したときだけ**行う。どれかが失敗した束はアーカイブせず、失敗した行と一緒に報告する

アーカイブを最後に回すのは、コンテナが解放されて取りこぼした知見を拾い直せなくなるため。

### 7. 報告する

実行した行ごとに結果を 1 行で返す（起票した issue の URL、dispatch したセッションの `session_id`、アーカイブしたセッション）。未了・要確認として残した束は、理由と一緒に並べる。dispatch したセッションの監視はしない（→ `create-ccw-session` の手順 7）。
