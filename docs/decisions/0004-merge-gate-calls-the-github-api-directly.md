# 0004: マージゲートは GitHub API を直接叩く

> 決めたこと 3 に `--presence`（run の有無だけを見るモード）と `--baseline`（境目の id を返すモード）を、4 に既に ready の PR の境目の決め方を足した（#436・#512）。決めたこと 5 の中継は [判断 0017](./0017-relays-are-generated-and-merge-gate-takes-plugin-root.md) で `--plugin-root` を受ける形に広げた。6 の「書き込みはしない」には、[判断 0019](./0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md) の `dispatch-record`（issue コメント 1 件）という例外がある。

## 背景

CCW には `gh` CLI が無い（[0012](./0012-github-operations-use-gh-api-rest.md) の時点では `gh api` が通る。ただし下の決めたことは、5・6 の別の事情で変わらない）。draft PR を ready 化し、CI を待ち、green ならマージする一連を 1 コマンドにしたい。

## 決めたこと

1. **`ready_wait_merge.sh` に限り、`GH_TOKEN`（無ければ `GITHUB_TOKEN`）で GitHub の REST / GraphQL を `curl` で直接叩く。**
   `gh` には依存しない。トークンは argv に載せず無名パイプでヘッダとして渡し、値をログにも標準出力にも出さない。
2. **ready 化は GraphQL（`markPullRequestReadyForReview`）を先に試す。** Claude Code セッションの agent proxy が
   GraphQL を 403 で止めたとき（メッセージに "Claude Code sessions" を含む）だけ、REST shim
   （`POST /pulls/{n}/ccr/ready_for_review`）へフォールバックする。プロキシの有無どちらでも動く。
3. **判定は純粋関数に切り出す。** `judge_gate_checks.sh` は取得済みの check-runs JSON を受けて終了コード
   （0 OK / 1 NG / 2 PENDING / 3 用法）を返し、ネットワークに触れない。pytest で検証できる。
   `--presence` を付けると、結論は見ず、止めるジョブの run が 1 件でも現れているかだけを返す（ある = 0、まだ 1 件も無い = 2）。
   `--baseline` を付けると、check-runs に加えて PR のイベントの JSON（`GET /issues/{n}/events` の応答。ページごとに
   1 ファイル）も受け、判定はせずに 4 の境目の id を標準出力に返す（既に ready の PR で使う。終了コードは、値を出した = 0、
   用法エラー = 3 だけ）。どちらのモードも終了コードの種類は増やさない。
4. **fail-closed。** 止めるジョブの設定が無い・空なら、ジョブ 0 個 = 常に green にならないよう非ゼロで止まる。
   check-runs の形が想定外（トークン失効のエラー応答等）なら用法エラーで、「CI red」と誤読させない。
   同一 SHA に残る前サイクルの結果（stale）を今回の結果として読まないよう、境目の check run id を決め、それより大きい id の run だけを見る。
   - **draft から ready 化するとき:** 境目は、ready 化の直前に控えた最大 id。ready 化の直後は
     `ready_for_review` イベントの反映が遅れうるので、時刻では決めない。
   - **既に ready のとき**（`timeout` の後の再実行など）: 直前の id を控えられないので、境目は、最後の
     `ready_for_review` イベントより前に始まった（`started_at`）run の最大 id。このイベントが無い PR
     （最初から ready で開いたもの）は 0。イベントを取れないときは 0 に倒さず、マージせずに止める。

   マージは判定した head SHA を指定し、待機中に push が入って head が変わっていたら GitHub の 409 で止める。
5. **プロジェクト固有の設定は対象リポの `docs/agents/pr-merge-gate.md`（`## CI で止めるジョブ`）から読む。**
   各リポの `scripts/ci/ready_wait_merge.sh` は、プラグイン本体を `~/.claude/plugins/installed_plugins.json` から
   探して呼ぶだけの中継。許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` が固定のパスを指す必要があるため、中継を残す。
   先頭に `bash` を付けた許可ルールは auto mode では無効になるため、スクリプトは単独で直接呼ぶ。

6. **読み取りだけに限り、`session-closeout` の対象判定（`scripts/session_closeout/`）も同じ方式を使う。**
   issue と PR の状態（`GET /issues/{n}`、`GET /pulls?head=...`）を `GH_TOKEN`（無ければ `GITHUB_TOKEN`）で
   REST から直接読む。書き込みはしない（例外は判断 0019: `dispatch-record` が issue コメントを 1 件書く）。`gh` が無い点は同じで、`scripts/ci/` に置く中継を残す理由も 5 と同じ
   （許可ルールが固定のパスを指す必要がある）。

## 結果

ネットワーク部分（グルー）の CI 待ち〜マージは手動確認、判定と結線（中継・設定の読み込み・fail-closed）は偽 curl を使ったテストで固定する。

`ready_wait_merge.sh` は API の向き先を環境変数 `READY_MERGE_GH_API`（未設定なら `https://api.github.com`）で差し替えられる。
ready 化の前に走る手元ゲート（`--skip-local-gate` の理由コメントを含む）は、これを手元の偽 API サーバへ向けた pytest で、
ready 化・マージ・コメントの呼び出しの有無を検査する（#18）。

既に ready の PR の境目（決めたこと 4）で、分かっている限界は次のとおり。

- ready 化の直後に別の実行がこの経路に入り、イベントの反映が遅れていると、前サイクルの run を読みうる。
- まだ始まっていない（`started_at` が null の）run は境目に数えない。前サイクルで登録され、最後の ready 化の時点で
  始まっていなかった run は、今回の run として読みうる。実際の GitHub で起きるかは確かめていない。
- 境目はジョブ名で絞らずに決める。外部アプリが ready 化の後に、開始時刻の古い check run を作ると、今回の run まで
  除いて `no-ci-run` と読みうる。余分に draft へ戻す側で、誤ってマージする側ではない。実例は見つかっていない。
