---
name: ready-merge
description: "draft PR を ready 化 → CI 完了待ち → 判定 → （成功時のみ）マージする。オーナーが /ready-merge [PR番号] と打ったときだけ動く。"
argument-hint: "[--no-merge] [--skip-local-gate \"<理由>\"] [PR番号]"
disable-model-invocation: true
allowed-tools: Bash(scripts/ci/ready_wait_merge.sh*)
---

Use this skill when: the owner types `/ready-merge [--no-merge] [--skip-local-gate "<理由>"] [PR番号]` to run the PR merge gate by hand.

対象: $ARGUMENTS

`scripts/ci/ready_wait_merge.sh --plugin-root <根> …` を実行する（`<根>` は、このスキルが読み込まれたときに示される base directory の `../..`＝プラグインの根の絶対パス）。`--plugin-root <根>` は常に先頭。続けて PR 番号・`--no-merge`・`--skip-local-gate "<理由>"` を、指定されたものだけ順不同で渡す。PR 番号を省略するとスクリプトが現在のブランチの open PR を解決する。

**先頭に `bash` を付けず、ほかのコマンドと `&&` でつながず、単独で呼ぶ。** 許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` に一致するのはこの形だけで、外れると auto mode の分類器に回り `[Merge Without Review]` として拒否されうる。CI 待ちは最大 40 分で Bash の前面実行の上限（10 分）を超えるので、**必ずバックグラウンドで起動し、終了通知で起きる。**

標準出力・標準エラーはそのままユーザーに見せる。結果は stdout の最後の `^result: ` で始まる行の語で読む（無ければ runbook 7-2c の表の「`result:` で始まる行が stdout に無い」の行に従う）。非ゼロ終了なら「マージしていない」ことと、出力の失敗ジョブ・ログ URL（またはエラー内容）をそのまま伝える。

## 前提

| 前提 | 内容 |
|---|---|
| 各リポの `scripts/ci/ready_wait_merge.sh` | プラグイン本体への**中継**。無ければ雛形（プラグインの `templates/ready_wait_merge.sh`）から作る |
| 各リポの `docs/agents/pr-merge-gate.md` の `## CI で止めるジョブ` | 止める対象のジョブ名を `- \`名前\`` で列挙する。**無い・空なら、スクリプトは何もせず非ゼロで終わる** |
| 同上（任意）`## ready 前に実行するコマンド` | ``- `コマンド` `` の箇条書き。draft → ready 化の前に、書いた順に `REPO_ROOT` で `bash -c` 実行し、最初に失敗したところで止めて ready にしない。見出しが無ければ何もしない。見出しがあって箇条書きが空ならエラー |
| 同上（任意）`## マージ後に main で流すコマンド` | 同じ書き方。**マージ成功の後**に、マージでできた main のコミットを一時 worktree に取り出して書いた順に実行する（新しい worktree なので依存（venv・node_modules 等）は無く、要るコマンドは依存を自分で用意する形に書く。1 コマンド 10 分でタイムアウト）。赤でも結果（`result:` 行は `merged-post-merge-red`、終了コード 0）は変えず、`マージ後の確認が失敗しました` と落ちたコマンド・コミット SHA を標準エラーに出す。流せなかったときは `マージ後の確認を実行できませんでした` / `マージ後の確認の設定を読めませんでした`。`--no-merge` では流さない。見出しが無ければ何もしない |
| 環境変数 `GH_TOKEN`（無ければ `GITHUB_TOKEN`） | マージゲートは GitHub の API を直接叩く（→ [判断 0004](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0004-merge-gate-calls-the-github-api-directly.md)） |

## 何をするか

1. （draft の PR だけ・設定のあるリポだけ）手元ゲートを実行する。手元の HEAD が PR の head と一致し、作業ツリーに未コミットの変更が無いことを先に確かめ、満たさなければコマンドを走らせず ready にしない。いずれかのコマンドが非 0 でも ready にしない。すでに ready の PR では実行しない
2. PR を ready 化する（GraphQL。agent proxy が 403 で止めたときだけ REST shim へフォールバック）
3. 30 秒間隔・最大 40 分で CI の check run を見て、`pr-merge-gate.md` のジョブがすべて success になるのを待つ
4. `--no-merge` が無く green なら、判定した head SHA を指定して squash マージする（待機中に head が変わっていたら GitHub が 409 を返し、マージしない）

`--no-merge` 付きでは、手順 3 の green で「CI green。マージせずに止めます。」と出して終了コード 0 で終わる。赤・タイムアウト等は付けないときと同じ。赤・タイムアウト・判定不能のときはマージしない。draft へ戻すのはスクリプトの仕事ではない（戻すのは CI 側のジョブか `review-dialogue` のレビュー側）。

## 手元ゲートの抜け道 `--skip-local-gate "<理由>"`

理由は必須。無い・空・空白だけ・`--` で始まるときは、何もせず非 0 で拒否する。使うと ready 化の**前**に PR へ `[ready-merge] 手元ゲートを省略しました: <理由>` をコメントし、投稿に失敗したら ready にしない。設定の無いリポでは省略するものが無いので、コメントは投稿せずその旨を出して続ける。

## 誰が叩くか

- `review-dialogue` のレビュー側。分岐は runbook 7-2a（`needs-owner-merge` は `--no-merge`）・7-2b・7-2c に従う。
- オーナーが手元で `/ready-merge` と打つ。このスキルは `disable-model-invocation: true` なので、モデルは `Skill(ready-merge)` を呼ばずスクリプトを直接叩く。

## 手動確認

- draft PR に対して実行し、「ready 化 → CI green → マージ」まで通ること
- CI を意図的に失敗させた draft PR に対して実行し、「報告して非ゼロ終了（マージしない）」こと
