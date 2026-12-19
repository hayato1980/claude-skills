---
name: review-dialogue
description: "dispatch された `mattpocock-skills:code-review`（Standards / Spec の 2 軸レビュー）を包み、その所見を PR 上のスレッドへ着地させて修正側との往復を成立させるレビュー側の器。create-ccw-session のレビュー dispatch が、prompt で Skill ツールにこのスキルを引数 `#NNN` で発動させる。「#NNN のレビューを走らせて」でも発動。"
argument-hint: "#NNN"
---

Use this skill when: acting as the review side of a dispatch for issue #NNN or for a PR without an issue (#NNN is the PR number). The upstream `mattpocock-skills:code-review` only reports Standards / Spec findings into the conversation. This skill pins the fixed point so upstream never has to ask, then turns its report into one GitHub review thread per finding.

対象: $ARGUMENTS

## 発動トリガー

- Skill ツールで `dev-workflow:review-dialogue` を引数 `#NNN` で発動（`create-ccw-session` がレビュー dispatch の prompt で「Skill ツールで発動する」と指示する。`create_session` は `/` で始まる prompt を拒むので、スラッシュ形では呼ばれない → [`create-ccw-session`](../create-ccw-session/SKILL.md#create_session-の引数)）
- 引数 `#NNN` は issue 番号でも PR 番号でもよい（issue を持たない PR のレビュー dispatch。手順 2 で見分ける）
- 「#NNN を review-dialogue に出して」「#NNN のレビューを走らせて」

このスキルは**レビュー側**として動く。往復の作法はすべて [`runbook.md`](./runbook.md) が正準。**runbook は通して読まず、手順ごとに該当節だけを `runbook_section.py` で引く**（`<base>` はこのスキルの base directory、`<根>` はその `../..`）。相手が来ないとき（`roundtrip wait`）も同様:

```bash
<根>/scripts/runbook_section.py <base>/runbook.md "相手が来ないとき"
```

リポ固有の設定（オーナーマージの基準表・CI が走る条件・push 前に流すコマンド）は対象リポの `docs/agents/review-dialogue.md` が持つ。**無ければ、基準表を推測せず、マージに進む前に止まってユーザーに聞く。**

## 前提

対象の実装ブランチ（issue なら `claude/issue-<番号>`、issue を持たない PR ならその head ブランチ名）が `source_revision` としてチェックアウド済み（→ `create-ccw-session` の「`create_session` の引数」）。このブランチを `head` とする open PR が対象。

## 手順

### 1. merge-base を確定する

```bash
git fetch origin main
git merge-base HEAD origin/main
```

差分の基準点は**毎回この merge-base**（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)）。「前回レビュー以降」は追わない。デフォルトブランチが `main` でないリポでは、そのブランチ名に読み替える。

### 2. 対象 PR を特定する

引数 `#<番号>` は issue 番号と PR 番号のどちらでもよい。`gh api repos/{owner}/{repo}/issues/<番号>` で引き、結果に `pull_request` があれば**その番号が PR**（head ブランチ名は `gh api repos/{owner}/{repo}/pulls/<番号>` の `head.ref` で読む）。無ければ issue なので、`head` が `claude/issue-<番号>` の open PR を GitHub 側で探す（`gh api -X GET repos/{owner}/{repo}/pulls -f state=open -F head={owner}:claude/issue-<番号>`）。

### 3. 上流 `mattpocock-skills:code-review` を呼ぶ

```
Skill(skill="mattpocock-skills:code-review", args="<手順 1 の merge-base SHA>。Standards の基準文書として <standards.md の絶対パス> も読むこと。Spec の基準は issue #<番号> の本文（「追記（オーナー承認済み）」を含む）。実装が本文の方針と違うのに、PR 本文と issue #<番号> の「シーム」見出しのコメントのどちらにも理由が無ければ Spec の指摘にすること。PR 本文に「突き合わせ」表があれば、各行を issue の項目と差分に当てて確かめること")
```

**`<standards.md の絶対パス>` は、このスキルの base directory に `standards.md` を足して組み立てる**（利用側のリポには無く、相対パスも解決できないので絶対パスで渡す）。渡し口は args の 1 つだけ。パスだけだと上流は spec の候補と取り違えるため、**「Standards の基準文書として」と役割を文に書く**。

**`<番号>` は手順 2 で特定した issue の番号。引数が issue を持たない PR の番号だったときは、args の `issue #<番号> の本文` を `PR #<番号> の本文` に、`issue #<番号> の「シーム」見出しのコメント` を省いた形（理由の置き場は PR 本文だけ）に書き換える。**

**基準点（手順 1）を必ず渡す。** 渡さないと上流は「基準点の指定が無ければユーザーに聞く」で、人のいない子セッションが止まる。

**上流の手順をこの SKILL.md にコピーしない**（判定基準・smell baseline・sub-agent の起動は上流が正本）。

### 4. 所見を `.scratch/` へ構造化ファイルとして書き出す

上流が `## Standards` / `## Spec` で返した所見を、**1 指摘 = 1 項目**の構造化ファイルへ変換して書く。

```
.scratch/review-issue-<番号>.md
```

各項目に最低限次を持たせる —— 手順 5 でそのまま 1 thread の投稿に写せる粒度にする。

- `axis`: `Standards` か `Spec`
- `file`: 該当ファイルパス
- `line`: 行に紐づく指摘のみ持たせる（紐づかなければ省略し、手順 5 で `subject_type=file` として扱う）
- `body`: 投稿本文。先頭に役割マーカー `[レビュー]` を含める（マーカーの作法は手順 5 で引く）

**書き出しを終えるまで手順 5 へ進まない**（投稿が途中で失敗しても、このファイルから続きを投稿し直せるようにするため）。`.scratch/` は `.gitignore` に入れておく。

### 5. ファイルを読み、1 指摘 = 1 thread で投稿する

手順 4 のファイルを読み、指摘ごとに 1 thread を作る。

```
gh api repos/{owner}/{repo}/pulls/<番号>/reviews --input review.json   # 行に紐づく指摘: event=COMMENT、comments[]（path・line・side・body）を並べて 1 回で投稿する
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments -f path=... -f subject_type=file -f commit_id=... -f body=...   # ファイル単位の指摘: 1 件ずつ
```

作法（`subject_type` の使い分け・`event` は `COMMENT` のみ・PR 本体コメントを指摘に使わない）は runbook の次の節に従う:

```bash
<根>/scripts/runbook_section.py <base>/runbook.md "2. 指摘を 1 件 1 スレッドで投稿する"
<根>/scripts/runbook_section.py <base>/runbook.md "3. 本文の先頭に役割マーカーを置く"
```

### 6. ポークと自己チェックインを張る（購読はしない）

投稿を終えたら、[「ラウンドの閉じ方」](./runbook.md#ラウンドの閉じ方両側共通)の 1〜3 を実行してターンを終える。手順 4（購読）は修正側だけが行うので引かない（→ [判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）:

```bash
<根>/scripts/runbook_section.py <base>/runbook.md "1. 相手を引く"
<根>/scripts/runbook_section.py <base>/runbook.md "2. 相手を起こす（ポーク）"
<根>/scripts/runbook_section.py <base>/runbook.md "3. 自己チェックインを張り直す"
```

以降の往復は、起きた場面に合う節だけを引く（[レビュー側の手順](./runbook.md#レビュー側の手順)）:

```bash
<根>/scripts/runbook_section.py <base>/runbook.md "5. 修正側の返信に応える"
<根>/scripts/runbook_section.py <base>/runbook.md "6. スレッドを resolve する"
<根>/scripts/runbook_section.py <base>/runbook.md "8. 決裂 / 打ち切り —— 人へ渡す"
```

### 7. 合意したらマージまで進める（`needs-owner-merge` は除く）

全スレッド（runbook 7-1a の承認依頼スレッドを除く）が resolved になったら、`<根>/scripts/runbook_section.py <base>/runbook.md "7. 合意 —— マージまで進める"` で引いて実行する（7-1・7-1a・7-2a・7-2b を含む。結果が `merged` 以外のときの対応表は独立の節で、`"7-2c. 結果が merged 以外のとき —— 結果の対応表"` を同じ形で引く）。

- `needs-owner-merge` を付けるのは、基準表の行と差分の該当箇所を名指しできるときだけ。外すのはオーナーだけ。表に無い中身の判断待ちは、ラベルにせず人へ渡す（runbook 7-1）。
- `ready_wait_merge.sh` の起動の形（単独・バックグラウンド）は [`ready-merge`](../ready-merge/SKILL.md) に従う。
- チェックインを消すのは、マージ（または ready 化後の CI green）を確認してから。
