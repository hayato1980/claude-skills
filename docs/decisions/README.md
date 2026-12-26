# 判断の記録

`dev-workflow` の手順として今も効いている判断。1 判断 1 ファイル。経緯の細部は書かず、**何を決め、なぜか**だけを残す。後の判断で変えられた判断は、索引の括弧書きと本文冒頭の引用ブロックで、どの判断が何を変えたかを両側から辿れる。同じ判断の中で改めたときも同じ扱いで、何を改めたかを索引の括弧書きと本文冒頭の引用ブロックに足す。

| 番号 | 判断 |
|---|---|
| [0001](./0001-review-runs-in-a-separate-session-and-model.md) | レビューは実装と別セッション・別モデルで行う |
| [0002](./0002-review-rounds-wake-the-counterpart-directly.md) | レビュー往復の起床は相手を直接起こし、ポーリングは保証として残す（相手の引き方は 0016 で変更。修正側が打ち切る前にレビュー側の状態を見て、未起動なら起動の依頼を 1 通送る例外を追加。役割判定の `revision` は、対象リポの source から読むように変更。往復中のポークを、両側からではなく、修正側からレビュー側へだけ撃つ形に改めた（実装は #626）） |
| [0003](./0003-findings-land-through-a-wrapper-skill.md) | 指摘は、上流 code-review を包むスキル経由で 1 件 1 スレッドに着地させる（修正側がラダーを使い切って人へ渡す前の動きに、0002 で例外を追加） |
| [0004](./0004-merge-gate-calls-the-github-api-directly.md) | マージゲートは GitHub API を直接叩く（`session-closeout` の読み取りも同じ方式。判定に `--presence`（run の有無だけを見るモード）と `--baseline`（境目の id を返すモード）を、既に ready の PR で前サイクルの run を除く境目の決め方とともに足し、ready 化する直前の境目を求める `--newest-id`（今ある run の最大 id を返すモード）も足した（実装は #613）。中継は 0017 で `--plugin-root` を受ける形に、「書き込みはしない」の例外は 0019 で追加。許可ルールの置き場（クラウドではユーザー設定）と、効いたときに人の確認なしで進むこと、ユーザー設定に置いているのは今は `ready_wait_merge.sh` のルールだけであることも足した） |
| [0005](./0005-model-follows-whether-errors-surface-immediately.md) | dispatch のモデルは「誤りが即座に可視化されるか」で選ぶ（例外の語の一覧は外し、モデルと effort の表の正本を `create-session-args.md` からコードの `dispatch_args.py` へ移した） |
| [0006](./0006-config-tests-evaluate-with-the-tool.md) | 設定・IaC のテストは、ソースを正規表現で読まず、ツール自身に評価させた値で確かめる（0007 で全テストに拡大） |
| [0007](./0007-tests-do-not-read-file-contents-with-regex.md) | テストコードは、ファイルの中身を grep・正規表現で読んで確かめない（止める手段は AST 検査に改めた） |
| [0008](./0008-counterpart-rule-lives-in-one-script.md) | 相手引きの規則はスクリプトの 1 か所だけ。中継が無ければ人へ渡し、文書の写しは残さない（入力の取り方は 0016・0018 で変更。prose に残すものは、出力が次の動きを言う形に合わせ 0018 で判断だけに狭めた。レビュー側の親は issue・PR のタグが無くても修正側と認める例外を追加し、対象のタグを持つ修正側がいないときだけに狭めた） |
| [0009](./0009-dispatched-tdd-records-seams-instead-of-asking.md) | dispatch された tdd は、シームをオーナーと合意せず、issue に記録して進む（PR を開くフローの一覧に `writing-for-agents` を 0023 で追加。マージ済みの PR のブランチでは差し込まない例外を追加） |
| [0010](./0010-dispatch-gate-lives-in-one-script.md) | dispatch する前の門（ラベル以外）はスクリプト `gate` の 1 か所だけに置く（重複の探し方は 0019 で、結果の渡し方は 0018 で変更） |
| [0011](./0011-consumer-ci-does-not-run-on-draft-prs.md) | 利用側の CI は draft の PR では回さず、共有の検査（`check-agent-headings`）で揃える |
| [0012](./0012-github-operations-use-gh-api-rest.md) | GitHub の操作は `gh api`（REST）を正とし、MCP は併記しない |
| [0013](./0013-parent-proposes-flow-and-owner-decides.md) | フローは親が案を出し、オーナーが決める（`ask-matt` はファイルとして読む。その前に変えるものの種類で決める段を 0023 で追加） |
| [0014](./0014-dispatch-arguments-pin-title-source-and-branch.md) | dispatch の引数で、title・prompt・source_url・outcome_branch を固定する |
| [0015](./0015-reviewer-does-not-subscribe-to-the-pr.md) | レビュー側は PR を購読しない（起床はポークとチェックインで持つ。ラウンドの閉じ方は、往復中に修正側へポークしない形に 0002 で変更） |
| [0016](./0016-session-lookup-avoids-list-sessions.md) | 相手は `children=true` と `get_session` で引き、`list_sessions` の一覧は知らないセッションを探すときだけ読む（`gate` の部分は 0019 で変更。一覧を読む場面に、親が対象のタグを持つ修正側でないときに修正側を探す場面を、0008 に合わせて追加） |
| [0017](./0017-relays-are-generated-and-merge-gate-takes-plugin-root.md) | 中継は生成物。マージゲートにも `--plugin-root` |
| [0018](./0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md) | 呼び足しは `call` 行で頼み、結果は記録の起点以降から読む（出力が状態ごとの次の動きを言う形を追加。合わせて 0008 を変更。呼び足しの次の動きの行は `loop.py` に乗る全サブコマンドに広げた。結果ファイルを渡す予備の入口は廃止し、記録からだけ読む（実装は #612）。合わせて 0010 を変更。再実行の引数を写し誤った「呼び方の誤り」の次の動きの行を足した（実装は #563）。`--cursor` の値に初回の引数の指紋を足し、初回と違う引数の再実行も呼び方の誤りにした（実装は #685）） |
| [0019](./0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md) | dispatch の重複確認（`gate`）は、issue に残した dispatch の記録を読み、`list_sessions` の一覧を読まない（記録は `create_session` の PostToolUse hook が書く。記録の無い issue を一覧で判定する移行の経路は廃止し、重複なしと判定する） |
| [0020](./0020-plugin-update-hook-waits-and-reports-stale-version.md) | 更新 hook は更新を待ち、読み込んだ版が古ければ新しい版の置き場所を文脈で渡す（`dev-workflow:*` のスキルの発動時にも比べて知らせる節と、版の前後を確かめてから知らせる節を追加） |
| [0021](./0021-skill-docs-do-not-carry-history.md) | 手順書（`plugins/*/skills/`）と hook の差し込み文に経緯を書かず、理由は 1 文までにして、経緯は判断記録・research・issue に置く（止める手段は CI に改めた） |
| [0022](./0022-parent-routes-work-requests-to-dispatch.md) | 作業の依頼を受けた親は、自分で始めず dispatch に回す（SessionStart の差し込みで指し示す。観察を issue に残す部分は 0025 で変更） |
| [0023](./0023-doc-changes-go-to-writing-for-agents-and-get-reviewed.md) | 文書を直す依頼は `writing-for-agents`（ADR・GLOSSARY は `domain-modeling`）に回し、`tdd` はコードと実行できるテストがあるときだけ。`writing-for-agents` もレビュー dispatch の対象にする（「レビューの重さ」の項は `small-diff` の仕組みを消したため外した） |
| [0024](./0024-context-size-budget-is-checked-against-the-base-branch.md) | 手順書と hook の差し込み文の合計サイズに予算を置き、超えたら CI が落とす。予算は `main` の値と比べ、上げられるのはオーナーのラベルだけ（許容幅の読み方とラベルの名前を決め、上げる量の指定をラベルから PR 本文の 1 行に改めた。セッションが付けたラベルは検査で見分けられない限界と、セッションは付けない決まりを追加） |
| [0025](./0025-observations-are-files-in-the-repo-being-worked-on.md) | 観察の記録は、GitHub の issue・コメントではなく、作業していたリポの `docs/observations/` のファイルに置き、作業の PR に含める |
| [0026](./0026-retro-closeout-runs-reversible-actions-without-approval.md) | `retro-closeout` は、戻せて、公開範囲が広がらず、お金のかかる作業が始まらない操作を、承認なしで実行する（`session-closeout` と dispatch は承認制のまま） |
