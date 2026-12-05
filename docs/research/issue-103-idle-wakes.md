# 新しい作業の出ない起床の起こし元（#103 の調査）

調べたのは 2026-12-05。対象は [#100 の調査](./issue-100-token-cost.md)の「起こされたが新しい作業が出なかったターン」24 ターン（入力 10,767,799。観測分の 20.4%）。各ターンを起こした通知を 1 件ずつ読み、種類ごとに数えた。

## 先に結論

- 24 ターンのうち **17 ターンは PR 購読の GitHub 通知で起きていた**（GitHub 通知だけで起きたのは 16 ターン・6,185,835）。ポークだけで起きたのは 5 ターン・2,702,295、チェックインだけで起きたのは 2 ターン・1,515,056。
- **GitHub 通知 43 件のうち 36 件は、直前のターンの最中に積まれていた。** 自分の投稿・購読・ready 化の通知が、ターンが終わった直後に届いて、もう一度起こしていた。前ターン中に積まれた GitHub 通知だけで起きたターンは 9 ターン・3,275,823。
- レビュー側の GitHub 通知だけの起床は 8 ターン・2,736,395。レビュー側にとってこれらはどれも、ポーク（ラウンドの終わり）か `ready_wait_merge.sh` の終了通知（CI の結果）と重なっていた。
- **入れた手: レビュー側は PR を購読しない**（[判断 0015](../decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）。予約チェックインには手を入れていない。

## 起こし元の内訳

| 起こし元 | ターン | 入力 | 24 ターンに占める割合 |
|---|---:|---:|---:|
| GitHub 通知だけ | 16 | 6,185,835 | 57.4% |
| ポークだけ | 5 | 2,702,295 | 25.1% |
| チェックインだけ | 2 | 1,515,056 | 14.1% |
| GitHub 通知＋他セッションのメッセージ | 1 | 364,613 | 3.4% |
| 計 | 24 | 10,767,799 | 100% |

役ごと:

| 役 | GitHub 通知だけ | ポークだけ | チェックインだけ | 混在 |
|---|---|---|---|---|
| tdd（修正側） | 8 ターン・3,449,440 | 1 ターン・644,152 | 1 ターン・1,013,502 | 0 |
| review（レビュー側） | 8 ターン・2,736,395 | 4 ターン・2,058,143 | 1 ターン・501,554 | 1 ターン・364,613 |

GitHub 通知 43 件の種類: `pull_request_review_comment.created` 22、`subscription.created` 10、`check_suite.completed` 5、`pull_request.ready_for_review` 3、`issue_comment.created` 2、`pull_request.closed` 1。

## 24 ターンの起こし元

「前ターン中」は、その通知が直前のターンの終わる前にサーバーに積まれていたもの（ヘッダの `queued at` が直前の `result` の時刻より前）。uuid は `result` の先頭 8 文字で、#100 の表の出典と同じ。

| セッション | 時刻(UTC) | 入力 | 起こし元 | uuid |
|---|---|---:|---|---|
| #92 tdd | 15:47:42 | 349,212 | GitHub `subscription.created`×2（前ターン中）、GitHub `check_suite.completed`（前ターン中） | 917062b4 |
| #92 tdd | 15:52:08 | 461,015 | GitHub `pull_request_review_comment.created`×2（前ターン中） | d8c79155 |
| #92 review | 15:50:37 | 289,818 | GitHub `subscription.created`（前ターン中） | dfffb813 |
| #92 review | 15:51:24 | 294,509 | GitHub `pull_request_review_comment.created` | 08c35adf |
| #92 review | 15:52:25 | 325,524 | GitHub `pull_request_review_comment.created`×7（前ターン中）、GitHub `subscription.created`（前ターン中） | c4f17b63 |
| #92 review | 15:53:26 | 501,179 | ポーク | a3d24c39 |
| #92 review | 15:55:37 | 353,897 | GitHub `pull_request_review_comment.created`×2（前ターン中）、GitHub `issue_comment.created`（前ターン中）、GitHub `pull_request.ready_for_review`（前ターン中） | 714d4012 |
| #92 review | 15:56:49 | 539,692 | GitHub `check_suite.completed` | 32902daa |
| #92 review | 15:57:27 | 552,494 | ポーク | 0eae271f |
| 利用側 A tdd | 09:09:21 | 344,168 | GitHub `subscription.created`×2（前ターン中）、GitHub `check_suite.completed`（前ターン中） | 21285277 |
| 利用側 A tdd | 09:15:34 | 491,929 | GitHub `pull_request_review_comment.created`×6（前ターン中）、GitHub `subscription.created`（前ターン中） | 83ceb451 |
| 利用側 A tdd | 09:15:50 | 499,294 | GitHub `issue_comment.created` | 359b4312 |
| 利用側 A tdd | 09:16:07 | 502,786 | GitHub `pull_request.ready_for_review` | 60b049dd |
| 利用側 A tdd | 09:21:38 | 1,013,502 | チェックイン | 89e97624 |
| 利用側 A tdd | 09:21:51 | 510,250 | GitHub `check_suite.completed` | 1fd643db |
| 利用側 A review | 09:12:00 | 268,197 | GitHub `subscription.created`（前ターン中） | f0731e2d |
| 利用側 A review | 09:14:05 | 272,695 | GitHub `pull_request_review_comment.created` | 1e917348 |
| 利用側 A review | 09:16:28 | 495,876 | ポーク | fc326dbc |
| 利用側 A review | 09:17:48 | 501,554 | チェックイン | 00101fd7 |
| 利用側 A review | 09:18:03 | 508,594 | ポーク | 293b5e17 |
| 利用側 B tdd | 08:44:03 | 290,786 | GitHub `subscription.created`×2（前ターン中）、GitHub `check_suite.completed` | c4a276d4 |
| 利用側 B tdd | 08:48:41 | 644,152 | ポーク | 1b7163de |
| 利用側 B review | 08:47:20 | 364,613 | GitHub `pull_request_review_comment.created`×3（前ターン中）、他セッションのメッセージ（前ターン中）、GitHub `pull_request.ready_for_review`（前ターン中） | 1eeec691 |
| 利用側 B review | 08:53:45 | 392,063 | GitHub `pull_request.closed`（前ターン中） | 32fd2528 |

## 重なりの形

1. **自分の操作のこだまが、ターンの直後にもう一度起こす。** 購読・投稿・ready 化・マージは、どれも GitHub 通知として自分に返ってくる。ターンの最中に積まれた通知は、ターンが終わった直後にまとめて届く。例: #92 review は 15:51:26〜15:52:14 に自分で投稿した指摘 7 件と購読 1 件の通知で、15:52:21 に終えた 4 秒後にまた起きた。
2. **ラウンドの途中の返信で、相手が起きる。** 修正側が返信を 1 件書くごとに、レビュー側が起きて「まだ途中なので待つ」で終える（#92 review 15:51:24、利用側 A review 09:14:05）。
3. **同じ「ラウンドが終わった」を、GitHub 通知とポークが 2 回知らせる。** 通知で先に起きて作業を済ませた側に、1〜2 分遅れてポークが届き、空振りする（#92 review 15:53:26・15:57:27、利用側 A review 09:16:28・09:18:03、利用側 B tdd 08:48:41）。
4. **CI の結果を、GitHub 通知とスクリプトの終了通知が 2 回知らせる。** レビュー側は `ready_wait_merge.sh` の終了通知で CI の結果を受け取るので、`check_suite.completed` の通知は要らない（#92 review 15:56:49）。

## 手の選び方

| 候補 | 消える見込み | 採否 |
|---|---|---|
| A. レビュー側は購読しない | レビュー側の GitHub 通知だけの 8 ターン（2,736,395。24 ターンの 25.4%、#100 の観測分の 5.2%）。重なりの 1・2・4 のレビュー側の分 | **採る**。チェックインにもポークにも触れない |
| B. ターンを終える直前に通知のキューを読み切る | 前ターン中の通知だけで起きた 9 ターン（3,275,823）の一部 | 採らない。こだまは数秒遅れて積まれるので、読み切った後に届く分は残る。毎ターンの呼び出しが 1 回増える |
| C. 毎ラウンドの購読し直しをやめる | `subscription.created` 10 件 | 採らない。同じターンに他のこだまが重なっていて、ターンの数はほぼ減らない |
| D. 修正側の購読をやめる | 修正側の GitHub 通知だけの 8 ターン | 採らない。ハーネスが PR 作成で自動購読するうえ、CI 赤・コンフリクト・オーナーのマージで起きる経路がこれしかない |
| E. チェックインを減らす | 2 ターン（1,515,056） | 採らない。往復の保証（[判断 0002](../decisions/0002-review-rounds-wake-the-counterpart-directly.md)） |

A を入れると、レビュー側はラウンドの終わりをポークで知る。上の 3 で空振りしていたレビュー側のポーク（4 ターン・2,058,143）は、作業のターンに変わる見込み。そのぶん、これまで GitHub 通知で起きていた作業のターンが無くなるので、差し引きは 0 とみる（実測していない）。

## チェックインの保証が変わらないこと

- チェックインは `send_later`（自分にバインドした一度きりの予約）で、購読とは別の仕組み。張る・消す・張り直す・ラダーを進める・使い切ったら打ち切る、の手順はどれも購読に触れない（[runbook](../../plugins/dev-workflow/skills/review-dialogue/runbook.md) の「ラウンドの閉じ方 3」と「相手が来ないとき」）。今回の変更は手順 4（購読）だけを修正側に限ったもので、手順 3 の文面は変えていない。
- 24 ターンのうち、チェックインで起きたのは 2 ターン。どちらも購読の通知は混ざっていない。購読をやめても、チェックインの発火の条件は同じ。

## 変更後に確かめること

この PR の中では、変更後の往復は流れていない。**同じ集計で「新しい作業が出なかったターン」の入力が減ったかは、この変更が入った後の issue 1 件で確かめる。** 手順:

1. 変更後に往復した issue の tdd / review の 2 セッションで、`list_events(session_id, kinds=["user","result"], limit=100)` を `before_id` で全ページ取り、保存ファイルを残す。
2. #100 の「再実行の手順」の `agg.py` で各ターンの入力を出し、`result` の本文から「新しい作業が出なかったターン」を手で選ぶ（#100 と同じ分け方）。
3. 下の `wakes.py` に、選んだターンの uuid（先頭 8 文字）を `--idle` で渡す。
4. 比べる値: レビュー側の「GitHub 通知だけ」のターンが 0 になること。レビュー側の「新しい作業が出なかったターン」の入力が、変更前（#92: 2 ラウンドで 7 ターン・2,857,113、利用側 A: 1 ラウンドで 5 ターン・2,046,916、利用側 B: 1 ラウンドで 2 ターン・756,676）より、ラウンド数をそろえて比べて減ること。チェックインのラダーが 5 → 10 → 20 → 40 分で張られ、相手が返したら 5 に戻っていること（`list_triggers(include_completed=true)` の名前と `run_once_at`）。

## 再実行の手順

`list_events` の結果は、大きいとファイルに保存され、小さいと画面に返る。画面に返ったときは、その JSON をファイルに書いて渡す（今回、利用側 A review の最新ページは画面に返って保存されなかったので、その 3 ターン（fc326dbc・00101fd7・293b5e17）の起こし元は本文を読んで手で起こした）。

```
list_events(session_id, kinds=["user","result"], limit=100)
list_events(session_id, kinds=["user","result"], limit=100, before_id=<前ページの first_id>)
```

```
python3 -I wakes.py --idle <uuid8>,<uuid8>,... <1 セッション分の保存ファイル>...
```

下のコードを一時ディレクトリに `wakes.py` として置く（リポジトリには置かない）。ターンの最初のユーザーイベントを起こし元とみなし、通知の封筒のヘッダ（`origin:`・`queued at:`）で種類を分ける。ポークとチェックインは、どちらも `scheduled trigger` なので、runbook の prompt の文面で見分ける。

```python
import sys, json, re
from collections import defaultdict

# 使い方: python3 -I wakes.py [--idle uuid8,uuid8,...] <list_events(kinds=["user","result"]) の保存ファイル>...
# 1 セッション分のファイルをまとめて渡す（ページの重なりは uuid で除く）。セッションごとに 1 回呼ぶ。
TURN_KEYS = ("cache_read_input_tokens", "cache_creation_input_tokens", "input_tokens")
NOTE = re.compile(r"--- Notification \d+ of \d+ · id: \S+ · origin: ([^·]+?) · queued at: (\S+) ·[^\n]*\n(.*?)(?=\n--- Notification \d+ of|\Z)", re.S)

def load(path):
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line.startswith('{"ccr"'):
            return json.loads(line)["ccr"]["data"]
    raise SystemExit(f"{path}: JSON の行が見つからない")

def flat(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(flat(x) for x in c)
    if isinstance(c, dict):
        return flat(c.get("content", c.get("text", "")))
    return ""

def origin(raw, body):
    if raw.startswith("GitHub"):
        kind = re.search(r'kind="([^"]+)"', body)
        return f"github:{kind.group(1) if kind else '?'}"
    if raw.startswith("scheduled"):              # ポークとチェックインは本文で見分ける（runbook の prompt の形）
        if "ラウンドを終えた" in body:
            return "poke"
        return "checkin" if ("チェックイン" in body or "保険" in body) else "trigger"
    if raw.startswith("message from another"):
        return "message"
    return raw

args = sys.argv[1:]
idle = set()
if args and args[0] == "--idle":
    idle, args = set(args[1].split(",")), args[2:]
events = {}
for path in args:
    for e in load(path):
        events[(e.get("user") or e.get("result"))["uuid"]] = e
total = defaultdict(lambda: [0, 0])
first, prev_end = None, None
for e in sorted(events.values(), key=lambda e: e["created_at"]):
    if "user" in e:                              # ターンの最初のユーザーイベントが起こし元
        if first is None:
            first = flat(e["user"]["internal_anthropic_catchall"]["message"]["content"])
        continue
    body = e["result"]["internal_anthropic_catchall"]
    uuid = e["result"]["uuid"][:8]
    tokens = sum(body["usage"][k] for k in TURN_KEYS)
    notes = [(origin(o, b), prev_end is not None and q < prev_end) for o, q, b in NOTE.findall(first or "")]
    if not notes:                                # 通知の封筒が無い: 人の入力・ツールの完了・スキルの読み込みなど
        notes = [("direct", False)]
    mark = "idle" if uuid in idle else "    "
    print(f'{mark} {e["created_at"][:19]} {uuid} 入力={tokens:,} '
          + " ".join(f'{o}{"(前ターン中)" if during else ""}' for o, during in notes))
    if uuid in idle:
        kinds = {o.split(":")[0] for o, _ in notes}
        key = "+".join(sorted(kinds))
        total[key][0] += 1
        total[key][1] += tokens
    first, prev_end = None, e["created_at"]
for key, (n, tokens) in sorted(total.items(), key=lambda kv: -kv[1][1]):
    print(f"計 {key}: {n} ターン 入力={tokens:,}")
```

動作の確認: 6 セッションの保存ファイルで、#100 の 24 ターンのうち 21 ターンの起こし元と入力が手作業の集計と一致した（残り 3 ターンは上の画面に返ったページ）。24 ターンの入力の合計は 10,767,799 で、#100 の表と一致した。
