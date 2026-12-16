# 0018: 呼び足しは `call` 行で頼み、結果は記録の起点以降から読む

## 背景

`counterpart` の interface は 11 個の引数と終了コード 0/1/2/3 で、それを駆動する runbook「ラウンドの閉じ方」手順 0・0'・1〜3（約 32 行）が実装と同じくらい重かった。エージェントは `get_session` → `pull` → `list_sessions` → `pull` → `counterpart` → rc 2 なら `after_id` → `pull --last N` → … と手で回し、`--last` の数え違い・間に挟まった別の呼び出し・拒否された呼び出しで古い結果を拾っても気づけなかった（`pull` は `tool_use.input` も `is_error` も見ない）。#144（`list-call`）は「次に呼ぶ呼び出しをスクリプトが出す」方向の第一歩だった。

## 決めたこと

1. **呼び足しはスクリプトが `call <tool> <json>` 行で頼む。** 結果が足りないとき `counterpart` は終了コード 2 で、呼んでほしい呼び出しを `call` 行にして出し、最後に `rerun --cursor <uuid>` を出す。呼び手は `call` 行を全部呼び、その引数を付けて同じコマンドを再実行するだけ。旧 3（`get_session` の補完）は 2 に統合し、3 は出さない。
2. **結果は既定で記録（jsonl）から読む。** 初回は記録の最後のイベントの uuid を起点にし、以後も同じ起点を出し直す。起点より後の呼び出しのうち、`tool_use.input` が頼んだ引数と**完全一致**するものの結果だけを数える。状態はディスクに置かず、毎回解き直す。結果ファイルを引数で渡す入口は、記録を読めないとき（サブエージェントの中など）の予備として残す（`rerun` の代わりに `append-file`）。
3. **安全側は終了コード 1（人へ渡す）。** 呼び足しの結果が `is_error`、同じ呼び足しを 3 回頼んでも合う結果が無い、起点が記録に無い、引数が書き換えられた（実際の input を表示）。古い結果を黙って使わない。
4. **`--parent` / `--child` / `--children` / reviewer 時の `--since` はスクリプトが自分で引く。** 自分の `get_session {}` から `parent_session_id` と `created_at` を読み、子は判断 0016 のとおり `list_sessions(children=true)` から引く。引数は上書き用に残す。
5. **内部構成:** `loop.py` に `Need(tool, args)`、`Results` の Protocol（adapter は `TranscriptResults` と `FileResults`）、`drive(solve, results) -> int`。`counterpart` は `solve(results, opts)` の純粋関数にする。
6. **互いに独立な呼び足しは 1 回の出力にまとめる（#204）。** `roundtrip close` と `counterpart` は、自分の `get_session {}`・払い出した子の一覧（`children`）・`list_triggers` の先頭ページ（と、自分の結果が見えていれば親の `get_session`）を、足りない分だけ 1 度の `call` 行の列にして頼む。何が独立かの規則は、相手引きの分（自分の `get_session`・`children`・親）は `counterpart.independent_needs`、`list_triggers` の先頭ページは `roundtrip close` が足す（判断 0008 の対象は相手引きの規則だけ）。結果に依存する呼び足し（ページの続き・候補の詳細）は、従来どおり結果が見えてから頼む。

## なぜか

- 手順書の約 32 行は、エージェントが保存・数え・突き合わせる作業そのもので、数え違いや古い結果の拾い違いはそこで起きた。頼むのをスクリプトに寄せれば、手順は「`call` 行を呼んで再実行」の 1 文になる。
- 記録の起点と引数の完全一致で、「どの結果が今回のものか」をエージェントの記憶ではなく記録から決められる。ディスクに状態を置かないので、中断・再開・圧縮に強い。
- 判断 0008（規則は 1 か所）は変えない。判定の規則（`group` と役割の判定）はそのまま、入力の取り方だけが変わる。

## 見直す条件

- MCP の結果が次の Bash より前に jsonl に書かれる、という前提（CCW の 1 セッションで n≈6 の実測で成り立った。runbook「実測」表 13 番）が崩れたとき。崩れても 3 回で終了コード 1 になり、黙って古い結果を使うことはない。記録の形（Claude Code 内部）が変わったときも同じ。
