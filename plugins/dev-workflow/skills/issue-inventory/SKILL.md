---
name: issue-inventory
description: "open な issue を全件見渡し、緊急度×重要度で評価して「次に着手すべき 3〜5 件」と「片付けの提案（見送り・重複・クローズ）」を 1 回で出す。台帳は作らず、判断は issue 自身にラベルとコメントで残す。「issue を棚卸して」「次に何を着手すべきか」で発動。"
argument-hint: "[観察の記録も読むほかのリポ owner/repo ...]"
allowed-tools: Bash(gh api:*), Read, mcp__claude-code-remote__add_repo
---

**`/triage` ではない。** `/triage` は外部からの issue を agent-ready にする入口。このスキルは、既に agent-ready に近い open issue の**山**から次の数件を選ぶ出口側の作業。

tracker への書き込みは `allowed-tools` で確認なしに行えるが、**手順 7 のまとめて 1 回の承認の前には書き込まない。**

---

## 手順

### 1. tracker を決める

**tracker（どのリポジトリの課題か）**: 対象リポジトリに `docs/agents/issue-tracker.md` があればそれに従う。無ければ `git remote -v` から決める。どちらからも決まらなければユーザーに tracker を聞いて停止する（推測で進めない）。

**操作手段（GitHub の場合）**: `issue-tracker.md` の記述によらず `gh api`（REST）を使う。`gh` が無ければユーザーに伝えて停止する（→ [判断 0012](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0012-github-operations-use-gh-api-rest.md)）。以降の手順の「ラベル取得操作」などは、ここで決めた手段で行う。

対象リポジトリに `docs/agents/triage-labels.md` があれば、ここで一緒に読む。手順 3・4・7 の**リポジトリ固有の扱い**（棚卸しで除外するラベル、dispatch できないラベル、評価の補正）はそこに書かれている。

### 2. ラベルの存在を確認する

`deferred` と `duplicate` を、tracker のラベル取得操作で確認する。

- `deferred` か `duplicate` が無ければ、[`no-label-mode.md`](./no-label-mode.md) に従って続行する（停止しない）。

### 3. open 全件を浅く取る

タイトル・ラベル・更新日時・assignee のみを取得する。**本文は読まない。**

次のラベルが付いたものは候補母集団から除外し、ラベルごとに件数だけ数えておく（手順 7 の出力で使う）。

- `deferred`（前回の棚卸しで「今はやらない」と判断済み）
- `observation`（観察 issue。着手の対象ではなく、手順 6b で別に扱う）
- `docs/agents/triage-labels.md` が「棚卸しで除外する」と定めたラベル（例: 外部の上流待ち）

`docs/agents/triage-labels.md` が「子セッションへ dispatch できない」と定めたラベル（例: `ready-for-human`）は**除外しない**。人が着手すれば進むので候補に挙げてよいが、手順 7 の `/create-ccw-session` 行は付けない。

### 4. 2 軸で評価して 5〜8 件に粗選びする

タイトルとラベルだけから、下表の 2 軸で当たりを付ける。**緊急×重要が最優先**。

| 軸 | 上げる信号 |
|---|---|
| **緊急度** | 本番・運用経路が止まる／数字が誤る（意思決定に使う指標に影響）／CI が赤で全 PR がブロックされる／セキュリティ／放置すると被害が広がる（誤ったデータが蓄積する等） |
| **重要度** | 下流の issue を複数アンブロックする／繰り返し発生するコストを消す／重複実装を 1 本に畳む／それ自体が他の判断の前提になる |

「どこが運用経路か」は**対象リポジトリ自身のドキュメントから読む**（`CLAUDE.md` / `AGENTS.md` のエントリポイント・運用手順の記述など）。repo 固有の知識をこのスキル本文に焼き付けない。`docs/agents/triage-labels.md` に評価の補正（例:「このリポジトリでは CI 赤は全 PR を止めないので緊急度を上げない」）があれば、上表より優先する。

粗選びは 5〜8 件程度に絞る。全件の本文を読むのはこの先の手順 5 だけにする。

### 5. 粗選びした数件だけ本文を深く読む

粗選びした issue の本文を読み、本文中の `#NNN` 参照を辿ってブロッカーの有無を確認する。`Blocked by: #NNN` の規約行があればそれを最優先で拾い、無ければ「#<番号> から分離」「#<番号> の未了分」のような散文中の参照から文脈で判断する。open なブロッカーを持つものは候補から外すか、依存ありと注記する。

次に、粗選びした各 issue（**5〜8 件だけ**）について、実装済みで閉じ忘れていないかを main のコミットで確かめる。事前に `git fetch origin main` を流し、各 issue について `git log origin/main --oneline -E --grep='#<番号>([^0-9]|$)'` を実行する（右側の境界が無いと `#195` が `#1958` にもヒットする）。issue を閉じる記述（`Closes #NNN` 等）の無い PR で実装された場合、tracker 上の紐づけからは見えないため、コミットを直接確かめる。

- ヒットがあれば、コミットの内容を issue 本文の完了条件と突き合わせる。満たしていれば候補から外し、手順 7 の書き込み提案に「close（completed）＋根拠のコミット」として回す。
- 一部だけ済んでいる場合は、残りが何かを候補の行に注記する。
- `git` が使えない（リポジトリ内でない・`origin` や `origin/main` が無い等）ときはこの確認を飛ばし、出力に「main のコミット確認を飛ばしました」と 1 行添える（停止しない）。

残った候補を**領域が被らないよう散らして** 3〜5 件に絞る。同じ領域（例: 同じディレクトリ配下）の issue を複数並べない（同時に dispatch した子が同じファイルを直して衝突する）。

### 6. 陳腐化・重複を拾う

手順 3 で取った全件のうち、次の **2 つの信号だけ**で深く読む対象を絞る。

- 最終更新から 30 日超
- タイトルが closed issue / merged PR と重なる

closed issue・merged PR は、手順 1 で決めた操作手段で引く。クエリは issue が `repo:<owner>/<repo> is:issue is:closed <キーワード>`、PR が `repo:<owner>/<repo> is:pr is:merged <キーワード>`（`is:closed` だと、マージされずに閉じた PR まで拾う）。

- `gh api -X GET search/issues -f q='<クエリ>'`。検索が使えなければ、`gh api -X GET repos/{owner}/{repo}/issues -f state=closed`（PR は `repos/{owner}/{repo}/pulls` の `state=closed` のうち `merged_at` があるものだけ）のタイトルと突き合わせる

どちらでも引けなければ、重なりの信号は見ずに進め、手順 7 の出力に「closed / merged との重なりは未確認（理由: …）」と 1 行書く。

この 2 つ以外（例: 「関連 issue の兄弟が軒並み closed」「コメント 0 のまま古い」）は信号として使わない（誤検出が多い）。

対象を深く読み、重複と判断したものは既存の `duplicate` ラベル + 統合先へのコメント案を、見送りと判断したものは `deferred` ラベル + 理由コメント案を用意する（実際の書き込みは手順 7 の承認後）。

### 6b. 観察の記録を見る

main の `docs/observations/`、手順 3 で除外した open の `observation` issue、オーナーが名指ししたほかのリポの、どれか 1 つでもあれば、[`observations.md`](./observations.md) に従って案を出す。無ければ飛ばす。

### 6c. 自動で起票された issue の当たり外れを数える

`retro-auto` は、[`retro-closeout`](../retro-closeout/SKILL.md) が承認なしで起票した issue に付くラベル。不要（`not_planned`・重複）で閉じた割合を出す。全 100 件と出たら `page` を進めて足し、0 件なら飛ばす。

```bash
gh api -X GET repos/{owner}/{repo}/issues -f labels=retro-auto -f state=all -f per_page=100 -f page=1 \
  --jq '"全 \(length) 件、不要 \(map(select(.state == "closed" and (.state_reason == "not_planned" or .state_reason == "duplicate" or any(.labels[]; .name == "duplicate")))) | length) 件"'
```

### 7. 出力する

次の 2 セクションで出力し、**まとめて 1 回**ユーザーに承認を求める。承認されたぶんだけ、下の「2. 書き込み提案」を実行する。承認前に書き込みをしない。tracker へ書くコメントの署名・定型（attribution footer 等）は `docs/agents/issue-tracker.md` に従い、無ければ実行環境の既定の署名に従う。

```
## 1. 次の候補（3〜5 件）
   番号・タイトル・緊急度と重要度の置き方（各 1 行）・依存の有無
   末尾: /create-ccw-session #NNN   ← そのスキルが在る repo でのみ。dispatch できないラベルの issue には付けない

## 2. 書き込み提案（承認後まとめて実行）
   close / duplicate + 統合先コメント / deferred + 理由コメント / ラベル修正
   観察: 格上げ（起票）/ 減衰 / 移行 / 識別子の統一（ファイルの変更は 1 本の PR）
   末尾: 現在 deferred が N 件、観察の識別子が M 件、observation の issue が K 件（手順 3 で除外した他のラベルも同様に件数を出す）
         retro-auto は全 A 件のうち B 件（P%）が不要で閉じた。多ければ、起票を承認制に戻すかを決めてください   ← 手順 6c が 0 件なら出さない
```

---

## 範囲

- コードは開かない。現物確認は、着手した子セッションに任せる。
- 候補に順位やスコアを付けない。2 軸の根拠を添えて、選ぶのは人に任せる。
- 見送りは `deferred` ラベルだけで表す。`wontfix` は流用せず、期間で自動的に候補へ戻さない。
- dispatch は、手順 7 の出力に打てる形のコマンド行を添えるところまで。承認を手順 7 の 1 回に保つため、内部から `/create-ccw-session` を呼ばない。
- 優先度は毎回その場で評価し、優先度ラベル（`P0`〜`P2` 等）の付与を書き込み提案に入れない。
