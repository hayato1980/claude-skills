# 0016: 相手は `children=true` と `get_session` で引き、`list_sessions` の一覧は知らないセッションを探すときだけ読む

> 一覧を読む場所のうち、dispatch 前の門（`gate`）の部分は [判断 0019](./0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md) で変えた。`gate` は一覧を読まない（決めたこと 1・2 と「なぜか」の A から `gate` を外し、A の hook が `counterpart` の読む一覧にも効くことを書いた）。`gate` の効かせ方は 0019 を正とする。

## 背景

`list_sessions` の結果は文脈に残り、往復のたびに読み直される。#122 でこれを減らす 4 案を比べた（数字と再現手順は[調査](../research/issue-122-list-sessions-context.md)）。

| 案 | 中身 |
|---|---|
| A | PostToolUse hook で一覧の出力を、スクリプトが読む項目だけに絞る |
| B | スクリプトがセッションの API を直接叩き、ページングと `get_session` の呼び足しまで閉じる |
| C | 一覧を読まず、`list_sessions(children=true)` と `get_session(id)` で相手を引く |
| D | サブエージェントに引かせ、判定だけを返させる |

2026-12-08 の実測では、`list_sessions(mine=true, limit=20)` 1 回が約 6.5k トークンで、#100 の頃（`limit=100`、約 26k）の約 4 分の 1 だった。トークンだけを見れば急ぐ問題ではない。値打ちは、終了コード 2 / 3 の呼び足しや予備の手順をエージェントにさせている構造を軽くすることにある（#148 で終了コード 2 / 3 は 2 に統合）。

## 決めたこと

オーナーが 2026-12-08 に決めた 5 点。

1. **C を最後まで通す。** 往復・`retro-closeout`・レビュー dispatch 前の確認は、`list_sessions(children=true)` と `get_session` で相手を引く。`--child` の id を会話の記憶に頼らない。`list_sessions(mine=true)` の一覧を読むのは、`session-closeout` の棚卸しと、自分が dispatch していないレビュー側を探すときだけにする（#127、#128）。
2. **A は、一覧を読む場所（決めたこと 1 の 2 つ）のために、本物の `claude-code-remote` で効くことを確かめてから入れる**（#129 が通ったら #130）。効かなければ A を閉じる。hook は呼び手を見分けないので、`session-closeout` の棚卸しにも、`counterpart` がレビュー側を探して読む一覧にも効く。残す項目は、どちらか一方でも読むものをすべて含める。hook は項目を落とすだけにし、残す項目の一覧はスクリプトが持つ（規則を hook に写さない）。
3. **D は採らない。** 固定費（約 4 万トークン）が節約量と同じ桁。
4. **B は保留する。** MCP 以外の認証の口ができたら見直す。
5. **判断 0008 / 0010（規則はスクリプト 1 か所）は変えない。** 関係は「変えないもの」に書く。

## なぜか

- **C:** 一覧は「知らないセッション」を探すためのもので、自分が作った相手を探すのには要らない。`get_session` 1 件は約 1.2k トークンで、一覧の約 5 分の 1。`get_session` の結果は `session_context` を持つので、終了コード 3（`session_context` が無いので `get_session` を呼び足す）も起きない見込み（#148 で 3 は 2 に統合された。→ [0018](./0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md)）。ただし `children=true` で返る行の形（`session_context`・`has_more` が載るか）は調査の時点で未検証で、#127 / #128 で確かめる。`--child` の id を PR 本文やタグに書く案より、書く手順も読み出す手順も、古い記録の扱いも要らない。
- **A を一覧を読む場所に使う:** 棚卸しと、自分が dispatch していないレビュー側を探すときは、知らないセッションを探すので一覧を消せない。ただ、絞っても効果は約半分（20 件で 6.5k → 3.0k）にとどまり、子の `claude -p` と自作の MCP でしか確かめていない。調査の結論では、hook は行も落とさず、残す項目の一覧を `session_closeout` から呼ぶだけにする。行を落とすと hook が判定の一部を持ち、規則が 2 か所に割れる（0008 / 0010 に反する）。
- **D を採らない:** サブエージェント 1 本の固定費（約 4 万トークン）が、節約できる量と同じ桁で得にならない。`pull` はサブエージェントの記録を読まないので、予備の手作業も残る。
- **B を保留する:** セッションの API は認証なしで 401 で、コンテナに使える認証の口が無い。唯一のセッション用トークンは権限ルールで読むのを禁じられており、迂回しない。

## 見直す条件

- **C:** #127 / #128 で、`children=true` の行から相手を決められない（`session_context` が無く `get_session` の呼び足しが要る、ページが閉じないなど）と分かったら、C で消えるとした呼び足しの見込みを直す。
- **A:** 2026-12-12 の #129 で、本物の `claude-code-remote` の出力を hook が差し替えられると確かめ（結果は [`review-dialogue-environment-facts.md`](../research/review-dialogue-environment-facts.md) 表 14 番）、#130 で入れた。以下は、取り消す条件として残す: #129 で、本物の `claude-code-remote` の出力を hook が差し替えられないと分かったら、A を閉じる（「決めたこと」の 2 を取り消す）。
- **B:** MCP 以外にセッションの一覧を引ける認証の口ができたら見直す。できれば、終了コード 2 の呼び足しをスクリプトの中に閉じ込められる（#148 以降、呼び足しは `call` 行で頼む）。

## 変えないもの

- [0008](./0008-counterpart-rule-lives-in-one-script.md) / [0010](./0010-dispatch-gate-lives-in-one-script.md): 相手引きと門の規則は、スクリプトの 1 か所に置く。C は相手を引く入力を変えるだけで、判定は `counterpart` / `gate` が持つ。A の hook については「決めたこと」の 2 のとおり。
- [0012](./0012-github-operations-use-gh-api-rest.md): GitHub の操作は `gh api`（REST）を正とする。セッションの操作には REST の口が無いので、MCP のまま呼ぶ（B を保留する理由と同じ）。
