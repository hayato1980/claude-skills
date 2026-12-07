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

## 変更後の往復での確認（#108）

[判断 0015](../decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)（レビュー側は PR を購読しない）の入った PR #107 のマージ（コミット 21b1b50）の後に、review-dialogue の往復が流れた issue を使い、上の「変更後に確かめること」の手順で集計した。

### 対象と出所

- **対象**: このリポの #105（PR #114）と #106（PR #113）。どちらも 2026-12-06 05:04〜05:18 UTC の往復で、21b1b50 の後。レビュー側のセッションが読んだスキルの置き場所が `plugins/cache/.../dev-workflow/21b1b508690a/skills/review-dialogue`（21b1b50 のコミット）であることを、各レビュー側の最初のターンの `user` イベントで確かめた。**変更前の往復は含まない。**
- **セッション**（出所: `list_sessions`）:

  | issue | 修正側 | レビュー側 |
  |---|---|---|
  | #105 | `session_015GbAvNxiCxQjL6LZSTBZ4Y` | `session_015GbAvND4dcdRmbNa1tDvEC` |
  | #106 | `session_015GbAvQBLFTY5tNQsn43Lxc` | `session_015GbAvR6wcL3uMt6EVdbQGB` |

- **取り方**: 4 セッションで `list_events(session_id, kinds=["user","result"], limit=100)` を `before_id` で取った。レビュー側 2 本は先頭まで（`has_more` が出なくなるまで）。修正側 2 本は、PR を作った最初のターンから最後のターンまで（それより前の実装のターンは読んでいない。比べる対象外）。起こし元と入力は、上の `wakes.py` を各セッションのファイルにそのまま掛けた出力で、**`agg.py` は掛けていない**（`wakes.py` の入力が `agg.py` と同じ式、`result` の `usage` の 3 キーの和なので省いた）。`wakes.py` はターンの最初のユーザーイベントにある通知の封筒を、`--- Notification n of m` ごとにすべて数える。同じターンの途中で届いた後続のユーザーイベントの封筒は数えていない。
- **「新しい作業が出なかったターン」の選び方**: #100 と同じく `result` の本文を手で読んで選んだ。

### 結果 1: レビュー側の「GitHub 通知だけ」で起きたターンは 0

| レビュー側 | ラウンド | ターン | 起こし元（`wakes.py`） | 新しい作業が出なかったターン | その入力 |
|---|---:|---:|---|---:|---:|
| #105 | 2 | 4 | direct 2・message 2 | 0 | 0 |
| #106 | 1（修正の確認まで） | 3 | direct 2・poke+checkin 1 | 0 | 0 |
| 計 | 3 | 7 | GitHub 通知で始まったターン **0** | **0** | **0** |

- 7 ターンの入力の合計は 8,163,739（#105: 3,861,210、#106: 4,302,529）。起こし元に `github:*` は 1 件も出ていない（ターンの最初のユーザーイベントにまとめて積まれた通知の封筒は、すべて数えている。ターンの途中で別のユーザーイベントとして届いた封筒は数えていない）。
- 7 ターンの中身（`result` の本文）はすべて作業が出ている: 初回レビューの投稿（#105 8 件・#106 5 件）、修正の確認と resolve、ready 化とマージ、マージ後のポーク予約。
- 変更前は、#100 の「新しい作業が出なかったターン」24 ターン（修正側とレビュー側の合計）のうち、レビュー側の GitHub 通知だけのターンが 8 ターン（2,736,395）だった（上の「手の選び方」A）。変更後は、レビュー側の全 7 ターンのうち GitHub 通知で始まったものが 0。**母数が違う（変更前は両側の新しい作業が出なかったターン、変更後はレビュー側の全ターン）ので割合では並べず、件数の 8 → 0 だけを比べる。**

### 結果 2: レビュー側の「新しい作業が出なかったターン」の入力（ラウンド数をそろえる）

| 比べる対象 | ラウンド | 変更前（「変更後に確かめること」4 の値） | 変更後 |
|---|---:|---|---|
| #92（2 ラウンド）対 #105 | 2 | 7 ターン・2,857,113 | 0 ターン・0 |
| 利用側 A（1 ラウンド）・利用側 B（1 ラウンド）対 #106 | 1 × 2 対 1 | 5 ターン・2,046,916 と 2 ターン・756,676 | 0 ターン・0 |
| 合計 | 4 ラウンド対 3 ラウンド | 14 ターン・5,660,705（1 ラウンドあたり約 1,415,000） | 0 ターン・0 |

**減った。** 変更前の 1 ラウンドあたり約 1,415,000 が 0 になった。

**読むときの注意**（過大に読まないために）:

- 標本は 2 issue・3 ラウンドで、どちらも修正側の返信が数分で来た往復。修正側が黙った往復では、チェックインで起きるターンが出る。その分は今回測れていない。
- 変更前の値は #92 と利用側 A・B で、今回は別の issue（作業の中身も違う）。ターン数で比べるのは妥当だが、入力トークンは文脈の長さに依る。ターン数の 14 対 0 が主な根拠で、入力の差は参考。
- 「差し引きは 0 とみる」としていた点（ポークが作業のターンに変わる分）は、こう出た: レビュー側が相手から受けたポーク（#105 は `message` 2 件、#106 は `poke` 1 件。`wakes.py` は予約のポークを `poke`、相手セッションからの `send_message` を `message` に分ける。#105 のポークは、修正側が `send_message` で送ったので `message` と出ている）は 3 件あり、3 件とも作業のターンになった（空振りは 0）。変更前はレビュー側のポーク 4 ターンが空振りだった（「手の選び方」の A の後の段落）。作業のターンが GitHub 通知からポークに移っただけで、ターンの数は増えていない（#105 で 4、#106 で 3）。

### 修正側（参考。この変更では減らさない）

`wakes.py --idle` に、修正側の新しい作業が出なかったターンを渡した（#105: 9 ターン、#106: 7 ターン）。

| 修正側 | 起こし元（新しい作業が出なかったターン） | ターン | 入力 |
|---|---|---:|---:|
| #105 | github のみ | 7 | 2,750,801 |
| #105 | poke+github | 1 | 512,596 |
| #105 | poke のみ | 1 | 549,767 |
| #106 | github のみ | 5 | 1,935,596 |
| #106 | poke+github | 1 | 399,225 |
| #106 | checkin のみ | 1 | 1,052,169 |

修正側は購読を続ける（[判断 0015](../decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)、「手の選び方」D）ので、GitHub 通知だけのターンは残る。起こし元は、自分の返信（`pull_request_review_comment.created`）・相手の resolve・`ready_for_review`・`check_suite.completed` の 4 種類。#106 の修正側 `ed2c6383`（05:16:41）の通知は、レビュー側が resolve した 4 件の確認で、修正側は何もしていない。次の手の候補は、修正側の「前ターン中に積まれた通知」の扱い（「手の選び方」B・C）で、この issue の範囲外。

### 結果 3: 予約チェックインのラダー

出所: 表の行ごとに書き分ける。**`list_triggers(include_completed=true)` の `name`・`created_at`・`run_once_at` で示せているのは、一覧に残っていた予約の行だけ**。一覧に残っていない行（マージ後に消されたもの）は、`send_later` の結果（`trigger_id`・`run_once_at`）と `list_events` の時刻から取ったもので、issue の条件の根拠としては補助にとどまる（5 → 10 → 20 → 40 分は [runbook](../../plugins/dev-workflow/skills/review-dialogue/runbook.md#相手が来ないとき) の「相手が来ないとき」）。間隔は `created_at` から `run_once_at` まで。`send_later` は分単位に丸めるので、5 分は 5〜6 分に見える。

**#105・#106（相手が早く返した往復）**

| 往復 | 予約 | 作った時刻 → 発火予定 | 間隔 | 結末 |
|---|---|---|---:|---|
| #106 レビュー側 | `[往復] PR #113 チェックイン`（`trig_01Q88uYE…`） | 05:09:11 → 05:15:00 | 約 6 分（1 段目・5 分） | 05:15:31 に発火。同時に修正側のポークも着き、1 ターンで両方を処理（作業が出た） |
| #106 レビュー側 | 同名（`trig_01WCUa3e…`、`send_later` の結果） | 05:16:57 → 05:22:00 | 約 5 分 | 出所は `send_later` の結果（一覧には残っていない）。相手が返した後なので 1 段目の 5 分に戻っている。05:18:35 にマージ後に消された（一覧に残っていない） |
| #106 修正側 | `[往復] PR #113 チェックイン`（`trig_01HtsvnZ…`） | 05:11:32 → 05:17:00 | 約 5 分 | 05:17:29 に発火 |
| #105 レビュー側 | `[往復] PR #114 チェックイン`（`trig_01DZPSnw…`） | 05:08:57 → 05:14:00 | 約 5 分 | 出所は `list_triggers`。修正側が 05:10 に返したので、05:11:40 に張り直しの操作を受けた（その後の一覧に残っていない） |
| #105 レビュー側 | 同名（`trig_019wAfi7…`、`send_later` の結果） | 05:11:40 → 05:17:00 | 約 5 分 | 出所は `send_later` の結果（一覧には残っていない）。相手が返した後なので 5 分に戻っている。05:14:27 にマージ後に消された |

どちらの往復も修正側が 5 分以内に返したので、10 分以降には進んでいない。**#105・#106 では、返信の後に 5 分の予約が張り直されているが、どちらも 1 段目から 1 段目への張り直しなので、「進んだ後に 5 へ戻る」ことの証拠にはならない。10 分以上に進んだ後に 5 に戻る場合は、この 2 件には無い。**

**同じ 21b1b50 の後に流れた別の往復（利用側 C。リポ・PR・業務の語は書かない。出所は同じ `list_triggers`）**

| 側 | 作った時刻 → 発火予定 | 間隔 | ラダーの段 |
|---|---|---:|---|
| レビュー側 | 05:07:00 → 05:13:00 | 約 6 分 | 1 段目（5 分） |
| レビュー側 | 05:13:36 → 05:24:00 | 約 10 分 | 2 段目（10 分） |
| レビュー側 | 05:32:19 → 05:53:00 | 約 21 分 | 3 段目（20 分） |
| 修正側 | 05:19:02 → 05:25:00 | 約 6 分 | 1 段目（5 分） |
| 修正側 | 05:25:30 → 05:36:00 | 約 10 分 | 2 段目（10 分） |
| 修正側 | 05:36:42 → 05:57:00 | 約 20 分 | 3 段目（20 分） |

5 → 10 → 20 の順に張られていることが見える。4 段目（40 分）は、この一覧の時点でまだ張られていない（往復が続いている）。この往復のターン（`list_events`）は取っていないので、起こし元と入力は数えていない。

### 完了条件の結果

| 条件 | 結果 |
|---|---|
| (a) レビュー側の GitHub 通知だけのターンが 0 | 満たす。レビュー側の全 7 ターン中 0（変更前は、レビュー側の新しい作業が出なかったターンのうち GitHub 通知だけが 8 ターン。母数は違うので件数だけを比べる） |
| (b) 新しい作業が出なかったターンの入力が、ラウンド数をそろえて減った | 満たす。1 ラウンドあたり約 1,415,000 から 0。標本が小さい点は上の注意のとおり |
| (c) チェックインのラダー | 5 → 10 → 20 は利用側 C で観測した。#105・#106 の「5 に戻る」は 1 段目から 1 段目への張り直しなので、戻ったことの証拠にはならない。40 分の段と「進んだ後に 5 へ戻る」は観測せず、下の「(c) の残り: 手順とテストで確かめた（#108）」の節で、手順とテストで確かめた |
| (d) 追記 | この節 |

**次の手**: (c) の残りは、下の「(c) の残り: 手順とテストで確かめた（#108）」の節のとおり、観測を待たず手順とテストで確かめた。修正側の GitHub 通知だけのターン（上の表）を減らすかは、別 issue で決める。

### (c) の残り: 手順とテストで確かめた（#108）

40 分の段と「進んだ後に 5 へ戻る」ことは、往復の観測ではなく手順の側で確かめた。`review-dialogue/runbook.md` では、段（5 → 10 → 20 → 40 分の 4 回）と「相手が返してきたら 5 に戻す」は、両側共通の節「ラウンドの閉じ方（両側共通）> 3. 自己チェックインを張り直す」だけで定まる。修正側は「5. ラウンドを閉じる」がその共通節を指すので同じ段と戻りに従い、修正側の「6. チェックインを使い切っても thread が 0 なら人へ渡す」も同じ 4 回（5 → 10 → 20 → 40 分）を使い切ったときに限る。食い違いは無かった。この文言が消える・段が変わると `tests/test_plugin_structure.py` の 2 件が落ちる。5 → 10 → 20 の段は上の観測のとおり。
