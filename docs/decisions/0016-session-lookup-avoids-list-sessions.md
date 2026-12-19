# 0016: 相手は `children=true` と `get_session` で引き、`list_sessions` の一覧は知らないセッションを探すときだけ読む

> 一覧を読む場所のうち、dispatch 前の門（`gate`）の部分は [判断 0019](./0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md) で変えた。`gate` の効かせ方は 0019 を正とする。

## 背景

`list_sessions` の結果は文脈に残り、往復のたびに読み直される。これを減らす 4 案を比べた（数字と再現手順は[調査](../research/issue-122-list-sessions-context.md)）。

| 案 | 中身 |
|---|---|
| A | PostToolUse hook で一覧の出力を、スクリプトが読む項目だけに絞る |
| B | スクリプトがセッションの API を直接叩き、ページングと `get_session` の呼び足しまで閉じる |
| C | 一覧を読まず、`list_sessions(children=true)` と `get_session(id)` で相手を引く |
| D | サブエージェントに引かせ、判定だけを返させる |

## 決めたこと

1. **C を採る。** 往復・`retro-closeout`・レビュー dispatch 前の確認は、`list_sessions(children=true)` と `get_session` で相手を引く。`--child` の id を会話の記憶に頼らない。`list_sessions(mine=true)` の一覧を読むのは、`session-closeout` の棚卸しと、自分が dispatch していないレビュー側を探すときだけにする。
2. **A は `session-closeout`（スキル）と `gate`（スクリプト `session_closeout` のサブコマンド）の 2 か所に限る。** hook は項目を落とすだけで、行は落とさない。残す項目の一覧はスクリプトが持つ（規則を hook に写さない）。
3. **D は採らない。**
4. **B は保留する。** MCP 以外の認証の口ができたら見直す。
5. **判断 0008 / 0010（規則はスクリプト 1 か所）は変えない。**

## なぜか

- **C:** 一覧は「知らないセッション」を探すためのもので、自分が作った相手を探すのには要らない。`get_session` 1 件は一覧よりずっと小さく、`session_context` も持つので、呼び足しも減る。`--child` の id を PR 本文やタグに書く案は、書く手順も読み出す手順も古い記録の扱いも要る。
- **A を 2 か所に限る:** 門と棚卸しは知らないセッションを探すので、一覧を消せない。絞っても効果は約半分で、行まで落とすと hook が判定の一部を持ち、規則が 2 か所に割れる（0008 / 0010 に反する）。
- **D を採らない:** サブエージェント 1 本の固定費が、節約できる量と同じ桁で得にならない。
- **B を保留する:** セッションの API には、コンテナから使える認証の口が無い。唯一のセッション用トークンは権限ルールで読むのを禁じられており、迂回しない。

## 見直す条件

- **B:** MCP 以外にセッションの一覧を引ける認証の口ができたら見直す。できれば、呼び足しをスクリプトの中に閉じ込められる。

## 変えないもの

- [0008](./0008-counterpart-rule-lives-in-one-script.md) / [0010](./0010-dispatch-gate-lives-in-one-script.md): 相手引きと門の規則は、スクリプトの 1 か所に置く。C は相手を引く入力を変えるだけで、判定は `counterpart` / `gate` が持つ。
- [0012](./0012-github-operations-use-gh-api-rest.md): GitHub の操作は `gh api`（REST）を正とする。セッションの操作には REST の口が無いので、MCP のまま呼ぶ。
