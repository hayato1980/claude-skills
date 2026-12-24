# 0019: dispatch の重複確認（`gate`）は、issue に残した dispatch の記録を読み、`list_sessions` の一覧を読まない

> 決めたこと 1「書く側」の呼び手は、PostToolUse hook `record-dispatch`（`create_session` の成功を記録する）に変えた。この点は「書く側を hook にする」を正とする。
>
> [判断 0016](./0016-session-lookup-avoids-list-sessions.md) が `gate` について決めた「一覧を読む」は、この判断で変えた。`gate` の重複確認は 0019 を正とする。
>
> 決めたこと 3（記録の無い issue は一覧読みで判定する、という移行の経路）は廃止し、記録の無い issue は重複なしと判定する形に改めた（実装は #542）。合わせて節「許容する抜け」も改めた。廃止した後の版を正とする。

## 背景

`gate` は同じ issue の重複セッションを探すのに `list_sessions` を 20 件ずつ、issue を作った日まで遡って読んでいた。2 週間前の issue では 7〜9 往復かかった（#211）。判断 0016 は一覧を読む場所を「門と棚卸しの 2 か所」としていたが、門が数えるのは `issue-<番号>` タグの付いたセッションだけで、そのタグは `create-ccw-session` と子のレビュー dispatch（`child-review-dispatch.md`）の 2 か所の `create_session` でしか付かない。

## 決めたこと

1. **書く側:** `create_session` が成功したら、`session_closeout dispatch-record --issue <番号> --session <id> --flow <フロー語>` が対象の issue に記録のコメントを 1 件残す（人が読む行と、機械が読む隠しタグ `<!-- dispatch-record {...} -->`）。呼ぶのは `create-ccw-session` と `child-review-dispatch.md` の 2 か所（→ 下の「書く側を hook にする」で hook に変えた）。
2. **読む側:** `gate` は issue の取得と同じ REST でコメントを読み、**記録された id だけを `get_session` で確かめる**。`list_sessions` の一覧は、記録の有無によらず頼まない。記録のコメントの形は `dispatch_record.py` の 1 か所に置く。
3. **記録の無い issue:** 重複なしと判定する。
4. 判断 0016 の「一覧を読むのは `gate` と棚卸し」から **`gate` を外す**。0010（門の規則はスクリプトの 1 か所）は変えない。

## なぜか

- 一覧を遡る理由は「記録の無いセッションを見落とさない」ためだったが、門が数える対象は上の 2 か所で作ったセッションだけで、その 2 か所に記録を書かせれば、同じ集合を issue から直接引ける。手で開いたセッションは、今も門には見えない。
- 記録を issue に置くのは、親セッションの記憶や記録（jsonl）に頼らないため。別の親・別の日のセッションからも同じ記録が見える。
- 記録の無い issue の一覧読みを廃止したのは、初めて dispatch する issue のすべてがこれに当たり、1 件に十数回の往復がかかっていたから（#542）。記録の無い古いセッションが残っていないことは、このリポの push 済みのブランチでしか確かめていない。残っていた分は、下の抜けとして許容する。

## 許容する抜け

`gate` の `pass` が言うのは「記録のある重複が無い」ことまで。記録の無いセッションは、動いていても `gate` に映らず、二重の dispatch を止められない。当たるのは次のもの。

- この仕組みより前に dispatch したセッション（修正側・レビュー側とも）。その issue に、後から別の dispatch の記録が付いても映らない。
- 記録を書けなかった dispatch の子（→ 下の「書く側を hook にする」）。
- 手で開いたセッション。

一覧で補うと一覧読みが残り、この判断の目的に反するので、**この抜けは許容する**。

## 書く側を hook にする

`create_session` の PostToolUse hook（`record-dispatch`）が、`tool_input.tags` の `issue-<番号>` と先頭のフロー語、`tool_response` の session id から、`dispatch-record` と同じ形のコメントを 1 件書く。呼び手（親・子・`session-closeout`）は記録を意識しない。

- 書き込み先のリポは `tool_input.source_url`（dispatch 先。issue のリポと一致する）から取り、読めなければ利用側のプロジェクトの `git remote origin`。hook はプラグインの置き場所で動くので、そこの git を引かない。

- `issue-<番号>` タグが無い呼び出し（`pr-<番号>` の dispatch を含む）、結果に session id が無い呼び出し（子が作られていない）は何も書かない。`SESSION_STATUS_PENDING` でも id は返るので書く。
- GitHub に書けないときは、黙って成功にせず stderr に出して終了コード 1（hook は non-blocking）。
- 許容する抜け: `hooks.json` への新しい登録は、プロセスの起動時に決まる。登録より前に起動した親・子のセッションが `create_session` を呼んでも、記録は書かれない（手順書の写しは消えている）。そのセッションが dispatch した子は、次の `gate` に映らない。新しいセッションからは書かれる。
- なぜか: 記録の手順を手順書の写しに頼ると、`session-closeout` の dispatch のように、写しの無い呼び手が記録を落とす。呼び手が増えても抜けないよう、`create_session` を見張る側に 1 か所で置く。記録の形と読み側は変わらない。

## 採らなかった案

- オーナーが「重複なし」を宣言して確認を省く引数。記憶に頼らないための門なので、宣言で通れるようにしない。
- 1 ページを 100 件にする案。呼び出しは減るが、読む量は同じ。
- `counterpart` の呼び足しの削減。#234（古い版のプラグインが読まれる問題）を直してから測り直して決める。この判断の範囲外。

## 変えないもの

- [0010](./0010-dispatch-gate-lives-in-one-script.md): 門の規則は `gate` の 1 か所。記録の読み書きもスクリプトが持ち、スキルの本文には呼び方だけを書く。
- [0004](./0004-merge-gate-calls-the-github-api-directly.md): GitHub は REST を直接叩く。「書き込みはしない」への例外は `dispatch-record` の issue コメント 1 件だけ（0004 の 6 に注記）。
- [0016](./0016-session-lookup-avoids-list-sessions.md): 相手引き（`counterpart` など）は `children=true` と `get_session` のまま。
