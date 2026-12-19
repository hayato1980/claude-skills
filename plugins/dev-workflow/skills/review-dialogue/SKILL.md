---
name: review-dialogue
description: "dispatch された `mattpocock-skills:code-review`（Standards / Spec の 2 軸レビュー）を包み、その所見を PR 上のスレッドへ着地させて修正側との往復を成立させるレビュー側の器。create-ccw-session のレビュー dispatch が、prompt で Skill ツールにこのスキルを引数 `#NNN` で発動させる。「#NNN のレビューを走らせて」でも発動。"
argument-hint: "#NNN"
---

Use this skill when: acting as the review side of a payout for issue #NNN or for a PR without an issue (#NNN is the PR number). The upstream `mattpocock-skills:code-review` skill only reads the diff and reports Standards / Spec findings back into the conversation — it has no notion of GitHub, PRs, or the requirement that every finding become its own resolvable review thread. This skill is the layer between that upstream output and the PR: it pins the fixed point so the upstream skill never has to ask, then turns the aggregated report into one GitHub review thread per finding.

対象: $ARGUMENTS

## 発動トリガー

- Skill ツールで `dev-workflow:review-dialogue` を引数 `#NNN` で発動（`create-ccw-session` がレビュー dispatch の prompt で「Skill ツールで発動する」と指示する。`create_session` は `/` で始まる prompt を拒むので、スラッシュ形では呼ばれない → [`create-ccw-session`](../create-ccw-session/SKILL.md#create_session-の引数)）
- 引数 `#NNN` は issue 番号でも PR 番号でもよい（issue を持たない PR のレビュー dispatch。手順 2 で見分ける）
- 「#NNN を review-dialogue に出して」「#NNN のレビューを走らせて」

このスキルは**レビュー側**として動く。往復の作法（ラウンドの閉じ方・相手が来ないとき・resolve と ready 化・マージがレビュー側の専権であること等）はすべて [`runbook.md`](./runbook.md) が正準。本 SKILL.md はそこへ二重に書かない。**runbook は通して読まず、手順ごとに該当節だけを `runbook_section.py` で引く**（`<base>` はこのスキルの base directory、`<根>` はその `../..`。以下の手順でも同じ）。相手が来ないときの扱い（`roundtrip wait` の出力の見方）も同様に引く:

```bash
<根>/scripts/runbook_section.py <base>/runbook.md "相手が来ないとき"
```

リポ固有の設定（オーナーマージの基準表・CI が走る条件・push 前に流すコマンド）は、対象リポの
`docs/agents/review-dialogue.md` に置く。runbook は実行時にそれを読む。**無ければ、基準表を推測せず、マージに進む前に止まってユーザーに聞く。**

## 前提

対象の実装ブランチ（issue なら `claude/issue-<番号>`、issue を持たない PR ならその head ブランチ名）が `source_revision` としてチェックアウド済み（→ `create-ccw-session` の「`create_session` の引数」）。このブランチを `head` とする open PR が対象。

## 手順

### 1. merge-base を確定する

```bash
git fetch origin main
git merge-base HEAD origin/main
```

差分の基準点は**毎回この merge-base**（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)）。「前回レビュー以降」は追わない —— 前回どこまで読んだかはリポジトリのどこにも書かれていない。デフォルトブランチが `main` でないリポでは、そのブランチ名に読み替える。

### 2. 対象 PR を特定する

引数 `#<番号>` は issue 番号と PR 番号のどちらでもよい。`gh api repos/{owner}/{repo}/issues/<番号>` で引き、結果に `pull_request` があれば**その番号が PR**（head ブランチ名は `gh api repos/{owner}/{repo}/pulls/<番号>` の `head.ref` で読む）。無ければ issue なので、`head` が `claude/issue-<番号>` の open PR を GitHub 側で探す（`gh api -X GET repos/{owner}/{repo}/pulls -f state=open -F head={owner}:claude/issue-<番号>`）。

### 3. 上流 `mattpocock-skills:code-review` を呼ぶ

```
Skill(skill="mattpocock-skills:code-review", args="<手順 1 の merge-base SHA>。Standards の基準文書として <standards.md の絶対パス> も読むこと。Spec の基準は issue #<番号> の本文（「追記（オーナー承認済み）」を含む）。実装が本文の方針と違うのに、PR 本文と issue #<番号> の「シーム」見出しのコメントのどちらにも理由が無ければ Spec の指摘にすること。PR 本文に「突き合わせ」表があれば、各行を issue の項目と差分に当てて確かめること")
```

**`<standards.md の絶対パス>` は、このスキルを読み込んだときに示される base directory に `standards.md` を足して組み立てる。** このスキルはプラグインのキャッシュから読み込まれ、利用側のリポには `standards.md` が無い。上流が「リポを探す」手順では見つからず、SKILL.md からの相対パス（`./standards.md`）も利用側の作業ディレクトリからは解決できないので、**絶対パスで渡す**。渡し口は args の 1 つだけ。パスだけを args に足すと上流は spec の候補と取り違えるため、**「Standards の基準文書として」と役割を文に書く**。中身は上流にも SKILL.md にも写さない。

**`<番号>` は手順 2 で特定した issue の番号。引数が issue を持たない PR の番号だったときは、args の `issue #<番号> の本文` を `PR #<番号> の本文`、`issue #<番号> の「シーム」見出しのコメント` を省いた形（理由の置き場は PR 本文だけ）に書き換える。** 上流は spec を「コミットメッセージの issue 参照」から探すので、足した文で、本文（追記を含む）が基準であること、理由の置き場が PR 本文と issue の「シーム」見出しのコメント（修正側が最初のテストの前に残す記録）であることを明示する。

**手順 1 で確定した基準点を渡した状態で呼ぶ。** 上流の Process 手順 1 は「基準点の指定が無ければユーザーに聞く」だが、人のいない子セッションはここで止まりうる。基準点を渡すことで、その分岐に一度も入らせない。

**上流の手順をこの SKILL.md にコピーしない。** Standards / Spec の 2 軸の判定基準・Fowler smell baseline・sub-agent の起動は上流が持つ唯一の正本で、コピーは上流が更新されても静かに旧版のまま走る。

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

**このファイルの書き出しを、投稿より先の完了条件にする。** 書き出しを終えるまで手順 5 へ進まない —— 投稿が途中で失敗しても、同じセッションがこのファイルを読み直して続きから投稿し直せるようにするため。投稿という副作用の前に完了条件を 1 つ置く効果もある。`.scratch/` は `.gitignore` に入れておく（レビュー側は push しないのでこのファイル自体が commit されることはないが、念のため）。

### 5. ファイルを読み、1 指摘 = 1 thread で投稿する

手順 4 のファイルを読み、指摘ごとに 1 thread を作る。

```
gh api repos/{owner}/{repo}/pulls/<番号>/reviews --input review.json   # 行に紐づく指摘: event=COMMENT、comments[]（path・line・side・body）を並べて 1 回で投稿する
gh api -X POST repos/{owner}/{repo}/pulls/<番号>/comments -f path=... -f subject_type=file -f commit_id=... -f body=...   # ファイル単位の指摘: 1 件ずつ
```

具体の作法（`subject_type` の使い分け・`event` は `COMMENT` のみである理由・PR 本体コメントを指摘に使わない理由）は [`runbook.md`](./runbook.md)「レビュー側の手順」2〜3 が正準。runbook は通して読まず、該当節だけを引く:

```bash
<根>/scripts/runbook_section.py <base>/runbook.md "2. 指摘を 1 件 1 スレッドで投稿する"
<根>/scripts/runbook_section.py <base>/runbook.md "3. 本文の先頭に役割マーカーを置く"
```

### 6. ポークと自己チェックインを張る（購読はしない）

投稿を終えたら、[「ラウンドの閉じ方」](./runbook.md#ラウンドの閉じ方両側共通)の 1〜3（相手を引く → ポーク → 自己チェックインを張り直す）を実行してターンを終える。手順 4（購読）は修正側だけが行うので引かない（→ [判断 0015](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0015-reviewer-does-not-subscribe-to-the-pr.md)）:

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

全スレッド（runbook 7-1a の承認依頼スレッドを除く）が resolved になったら、runbook の[「7. 合意 —— マージまで進める」](./runbook.md#7-合意--マージまで進める)を `<根>/scripts/runbook_section.py <base>/runbook.md "7. 合意 —— マージまで進める"` で引いて実行する（7-1・7-2a・7-2b もこの節に含まれる。結果が `merged` 以外のときの対応表 7-2c は独立の節で、`"7-2c. 結果が merged 以外のとき —— 結果の対応表"` を同じ形で引く）。分岐の要点だけ書く（基準表・失敗時の扱いの正本は runbook）。

- **マージ前に毎回、差分を見てオーナーマージ対象かを判定する。** 触ったファイルではなく、マージで本番の振る舞いや決定が変わるかで判定し、`docs/agents/review-dialogue.md` の基準表の行と差分の該当箇所を**名指しできるときだけ** `needs-owner-merge` を付ける（「迷ったら付ける」はしない。前例もたどらない）。外すことはしない（外せるのはオーナーだけ）。
- **当たった行が判断の新設・変更なら**、承認依頼スレッドを立ててから 7-2a へ進む（runbook 7-1a）。
- **ready 化の前に毎回、PR 本文が最終の差分と一致しているかを見る**（`needs-owner-merge` の経路でも）。食い違いは指摘スレッドにして往復へ戻す（runbook 7）。
- **表に無い中身の判断待ち**（issue がオーナー判断とした差分・受け入れ条件の未達など）はラベルにせず、draft のまま `[レビュー] オーナー判断待ち` と `ready-for-human` で人へ渡す（runbook 7-1）。
- **`needs-owner-merge` 付き** → `scripts/ci/ready_wait_merge.sh --plugin-root <根> --no-merge <PR番号>`（バックグラウンド・単独）で ready 化し、**CI の結果を見届けて**マージせずに止まる。赤なら draft に戻して往復へ（runbook 7-2a）。
- **それ以外** → ready 化の前に `mergeable_state` を見て、`dirty` なら ready にせず下の CI 赤と同じく修正側へ返す。そうでなければ `scripts/ci/ready_wait_merge.sh --plugin-root <根> <PR番号>` を**バックグラウンドで**、**先頭に `bash` を付けず、ほかのコマンドと `&&` でつながず単独で**起動し（許可ルールに一致させるため）、green ならマージまで。auto mode の権限判定で拒否されたら迂回せず、runbook 7-2c の表どおり人へ渡す。CI が赤、またはマージ時にコンフリクト（`405 not mergeable`）なら**自分で draft に戻し**、失敗を指摘スレッドとして投稿して往復に戻る。**原因の判断と修正は修正側の仕事**（→ runbook「修正側の手順」4。レビュー側は引かない）なので、レビュー側は直さない。
- チェックインを消すのは、マージ（または ready 化後の CI green）を確認してから。
