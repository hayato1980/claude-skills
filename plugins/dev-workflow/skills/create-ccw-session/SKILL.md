---
name: create-ccw-session
description: "起票済みの GitHub issue を、オーナーが承認したフロー（指定が無ければ親が案を出す）で子の CCW（Claude Code Web）セッションへ dispatch する。「この issue を CCW で進めて」「#NNN を tdd で dispatch して」「#NNN を tdd で払い出して」「#NNN を review-dialogue に出して」「子セッションを立てて」で発動。"
argument-hint: "#683 [#684 ...] [フロー語 (tdd|writing-for-agents|domain-modeling|review-dialogue|diagnosing-bugs|grilling|...)]"
allowed-tools: Bash(gh api:*), mcp__claude-code-remote__create_session, mcp__claude-code-remote__set_session_tags, mcp__claude-code-remote__get_session, mcp__claude-code-remote__list_sessions, Bash(scripts/ci/session_closeout.sh*), Bash(grep:*), Bash(jq:*), Bash(ls:*), Bash(find:*), Bash(sort:*), Bash(tail:*), Read
---

Use this skill when: handing an already-filed GitHub issue to a child CCW session, on a flow the owner has approved, instead of doing the work in this session.

対象: $ARGUMENTS

**`<根>`** は、このスキルが読み込まれたときに示される base directory の `../..`（プラグインの根）の絶対パス。中継はその版のスクリプトを呼ぶ（→ README「各リポに置く中継スクリプト」）。

引数が空なら、issue 番号を聞き返して終わる。引数が PR（`gh api repos/{owner}/{repo}/issues/<番号>` に `pull_request` がある）なら [`pr-without-issue.md`](./pr-without-issue.md) に従う。

**フローはオーナーの承認が必須。** フロー語が明示されたらそれに従い、無ければ親が案を出す。どちらも承認表で OK を得るまで `create_session` を呼ばない（→ [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-review-runs-in-a-separate-session-and-model.md)・[0013](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0013-parent-proposes-flow-and-owner-decides.md)）。

## 親の入口

作業の依頼を受けた親は、自分で始めず、まずこのスキルに入る。SessionStart の差し込み文（`docs/agents/ccw-dispatch.md` があるリポだけ）が、ここを指す（→ [判断 0022](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0022-parent-routes-work-requests-to-dispatch.md)）。

**dispatch する依頼と、親が直接やる依頼:**

| 依頼 | 扱い |
|---|---|
| ファイル（コード・文書・設定）を変える | dispatch する。変更の大小では線を引かない |
| 質問・調査・読み取り | 親が直接やる |
| issue・ラベル・コメントの操作 | 親が直接やる |
| オーナーが「ここでやって」と明示した作業 | 親が直接やる |

**dispatch する依頼の流れ:**

1. 依頼に issue があればそれを使う。無ければ、依頼文を逐語に近く起票する。範囲を足さない。
2. [dispatch する前の門](#dispatch-する前の門)と [`gate`](#フロー語の実在確認)を通す。
3. [フロー案](#フロー案の出し方)を[承認表](#承認)でオーナーに出し、承認を取る。
4. 承認されたら [`create_session`](#create_session-の引数) で dispatch する。
5. dispatch のあとは [`after-dispatch.md`](./after-dispatch.md) に従う。親は実装しない。

**dispatch された子には、この節は当てはまらない。** 最初の依頼が「issue #N / PR #N に取り組む。Skill ツールで〜を発動する」で始まるセッションは子で、頼まれたフローをそのまま実行する。

**親が自分で作業を始めてしまったとき:** 気づいた時点で止める。変更は捨てず PR にし、[`pr-without-issue.md`](./pr-without-issue.md) でレビューを dispatch する。「親が自分で始めた」という観察を issue に 1 件起票する。

## このスキルが読む、リポ固有の設定

**まず次を読む。**

| ファイル | 読む見出し | 中身 |
|---|---|---|
| `docs/agents/ccw-dispatch.md` | `## dispatch を止めるラベル`（無ければ旧い名前の `## 払い出しを止めるラベル`） | dispatch しない・止めて聞くラベル（[門](#dispatch-する前の門)） |
| 同上 | `## タグの決め方` | `tags` 第 3 要素（領域／種別）の取り方 |
| 同上 | `## モデル表に足す行` | モデル表に足すリポ固有スキルの行 |
| 同上（任意） | `## effort 表に足す行` | フロー語ごとの `effort`（`<根>/scripts/agent_doc.sh <ccw-dispatch.md のパス> "effort 表に足す行"` で読む。見出しが無ければ `effort` を渡さない） |
| 同上（任意） | `## PR を開くフローに足す行` | リポ固有の「PR を開くフロー」のスキル名（`` - `<スキル名>` `` の箇条書き）。子がそのスキルを発動すると、hook `tdd-seam-policy` が mattpocock のフローと同じくレビュー dispatch と push 前のコマンドを差し込む（`<根>/scripts/agent_doc.sh` で読む。見出しが無ければ hook の固定の一覧だけ） |
| 同上 | `## source_url` | `create_session` に渡すリポジトリの URL |
| `docs/agents/issue-tracker.md` | — | 課題管理先の owner/repo |

ファイルか見出しが欠けていたら、推測せずユーザーに聞いて止まる（`source_url` を誤ると別のリポで子が走る）。**`## effort 表に足す行` と `## PR を開くフローに足す行` は任意**で、見出しが無ければ止めずに進む。見出しはあるのに箇条書きが空のとき（`agent_doc.sh` が終了コード 1）は、`effort` を渡さず、表の書き損じとして承認表の下に 1 行添える。

## 発動トリガー

- 「#NNN を tdd で dispatch して」「#NNN を tdd で払い出して」「#NNN を review-dialogue に出して」
- 「この issue を CCW で進めて」「子セッションを立てて」→ 親が[フロー案](#フロー案の出し方)を出す
- `/create-ccw-session #NNN [<フロー語>]`（正式名 `/dev-workflow:create-ccw-session`）

## 手順

1. **issue を読む**（`gh api repos/{owner}/{repo}/issues/<番号>`）。フロー語が明示されたら `title` と `labels` だけでよい。
2. **[dispatch する前の門](#dispatch-する前の門)を通す。**（フロー案より先）
3. **フロー語を取る。** 引数にあればそのまま使う（親は妥当性を判断しない）。無ければ [フロー案](#フロー案の出し方)を issue ごとに出す。既定フローは無い。
4. **[gate を流す](#フロー語の実在確認)。**
5. **[承認](#承認)を取る。** 承認後、範囲・方針を足すなら [本文に追記](#範囲方針は本文に追記する)してから次へ。
6. **`create_session` を issue 1 件につき 1 回**呼ぶ（[引数](#create_session-の引数)）。
7. **dispatch を記録する。** `create_session` が成功したら `scripts/ci/session_closeout.sh --plugin-root <根> dispatch-record --issue <番号> --session <返ってきた id> --flow <フロー語>` を叩く（issue にコメントが 1 件残り、次の `gate` が一覧の代わりに読む。→ [判断 0019](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md)）。失敗したら理由を伝え、記録だけ後で足す。
8. `session_id` をユーザーに伝えて終わる。**進捗は監視しない**（必要になったら [`after-dispatch.md`](./after-dispatch.md)）。

**明示したフロー語は、その呼び出しの全件に同一適用する。** 混ぜたいときは 2 回打つ。親の案は issue ごとに違ってよい。

## 範囲・方針は本文に追記する

issue の**本文**末尾に足す。コメントにしない（修正側も Spec レビューも本文を基準にする）。既存の本文は書き換えない。

```bash
gh api repos/{owner}/{repo}/issues/<番号> --jq .body > body.md
printf '\n\n## 追記（オーナー承認済み）\n\n%s\n' "<範囲・方針>" >> body.md
gh api -X PATCH repos/{owner}/{repo}/issues/<番号> -F body=@body.md
```

## dispatch する前の門

ラベルの語彙は `## dispatch を止めるラベル`（無ければ旧い名前の `## 払い出しを止めるラベル`）から読む。`review-dialogue` の dispatch にも効く。

| issue の状態 | どうするか |
|---|---|
| dispatch してよいラベル（`ready-for-agent` 等） | dispatch する |
| 「dispatch しない」ラベル（`ready-for-human` / `wontfix` 等） | dispatch しない。理由を伝えて終わる |
| 「止めて聞く」ラベル（`needs-triage` 等）、または**ラベルが無い** | triage か、それでも dispatch するかを聞いて止まる。`needs-triage` の本文末尾に `Generated by Claude Code` の署名があれば、triage ではなく[設計が未確定な issue](#フロー案の出し方)と同じ案内を返す |

往復が決裂して `ready-for-human` が付いた PR は人が裁定する（→ [runbook](../review-dialogue/runbook.md)）。

## フロー語の実在確認

ラベル以外の門（フロー語の実在・Skill ツールから呼べるか・重複セッション・spec）は **`gate` の 1 か所**が判定する。規則はここに写さない（→ [判断 0010](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0010-dispatch-gate-lives-in-one-script.md)）。指定語も親の案も同じ門を通す。

1. `scripts/ci/session_closeout.sh --plugin-root <根> gate --issue <番号> --flow <フロー語>`（`--flow` は接頭辞なしの語）を叩く。出た `call` 行をすべて呼び、最後の `rerun` 行の引数を付けて同じコマンドを再実行する（2 が出なくなるまで。呼び方は [runbook](../review-dialogue/runbook.md)「1. 相手を引く」と同じ）。`--since` は自動で決まるので渡さない。
2. 結果:
   - `pass`（0）→ 手順 5 へ。
   - `stop <コード> <理由>`（4）→ dispatch せず、理由をそのまま返す。指定語は聞き返し、親の案は語を選び直す。**近い語に読み替えない。** `spec-issue` はオーナーが「このまま dispatch する」と明示したときだけ `--allow-spec`、`duplicate-session` はそのセッションの id と状態を示して「引き継ぐ・止めて新しく立てる・そのまま進める」を聞き、「そのまま進める」のときだけ `--allow-duplicate` で流し直す。
   - 1、中継が無い・失敗 → dispatch せず人へ渡す。

## フロー案の出し方

フロー語が無いときだけ。`ask-matt` は Skill ツールから呼べないが、ファイルとして読む（発動禁止の設定は書き換えない）。

1. `find "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins/cache" -path "*/skills/*/ask-matt/SKILL.md" | sort -V | tail -1` を `Read` する。無ければ聞き返して止める。
2. issue の本文・ラベルと、`gh api repos/{owner}/{repo}/issues/<番号>/comments` を読む（grilling の結論がコメントにあることが多い）。
3. 候補に `ls .claude/skills/*/SKILL.md` のリポ固有スキルと、導入済みプラグインのスキルも入れる。
4. **変えるものでフローを決める**（→ [判断 0023](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0023-doc-changes-go-to-writing-for-agents-and-get-reviewed.md)）。表に当たる issue はその行のフローを第一案にする。

   | 変えるもの | フロー |
   |---|---|
   | コードと、実行できるテスト（手順書・README などの文書も一緒に変えてよい。ADR・GLOSSARY は除く） | `tdd` |
   | 手順書・ランブック・スキル・エージェント定義・`CLAUDE.md`／`AGENTS.md`・`docs/agents/`・README などの文書だけ | `writing-for-agents` |
   | 判断記録（ADR）・`GLOSSARY.md` だけ | `domain-modeling` |
   | `docs/research/` だけ | `research` |

   文書だけを変える issue は `tdd` に回さず、表の文書の行のフローにする。ADR・GLOSSARY と、コードまたは手順書の両方を変える issue は、オーナーに分割を提案する。
5. 表に当たらない issue は、`ask-matt` の分岐表から第一案を 1 つ選ぶ。
6. どの案にも次を当てる。
   - **範囲・方針が本文にもコメントにも無い issue は dispatch しない。** フロー列に「オーナーのセッションで `/grill-with-docs` → `/to-tickets`」と書く。`grilling` 等の問い続けるスキルも案にしない（子の会話にオーナーがいない）。
   - 1 つに絞れなければ、第一案を載せ、次点と理由を理由列に書く。

## 承認

`create_session` の前に平文の表を 1 つ出して一括で確認する。選択肢ダイアログは使わない。承認は省かない。`model` は確定したフロー語から[モデル割り当て](#モデル割り当て)で、`effort` は `## effort 表に足す行` から引く（行が無ければ `—`）。

フロー語が明示されたときは理由列を付けない。親が案を出したときだけ理由列を足す:

```
| issue | タイトル | フロー | model | effort | 理由 |
|---|---|---|---|---|---|
| #683 | feat(skill): issue を CCW セッションへ dispatch するスキルを作る | /mattpocock-skills:tdd | claude-sonnet-5-5 | high | 仕様が本文で確定済み |
| #684 | feat(x): 方針が未確定の機能 | dispatch しない（オーナーのセッションで /grill-with-docs → /to-tickets） | — | — | 範囲が未確定 |
```

- 「dispatch しない」行は、OK でも `create_session` を呼ばない。
- **並行 PR との重なり**を表の下に 1 行添える。開いている `claude/issue-*` の PR（`gh api "repos/{owner}/{repo}/pulls?state=open&per_page=100&page=N"` の `head.ref` で絞る）の変更ファイル（`pulls/<PR 番号>/files?per_page=100&page=N`）のうち、dispatch する issue の本文（追記を含む）に出てくるファイルパスと同じものを持つ PR を `#<PR 番号>（<ファイル>）` で挙げる。どちらの呼び出しも `--paginate` に頼らず、100 件に満たないページが返るまで `page=N` を回す（既定の 30 件では重なりを見落とす）。無ければ「並行 PR との重なり: なし」。本文にファイルパスが無い issue では何も挙がらない（それでよい）。重なりがあるときは、オーナーが次のどちらかを選ぶ。**止めない**（知らせるだけで、dispatch の門ではない）:
  - 先の PR のマージを待ってから dispatch する（その issue の行を「dispatch しない」に書き換える）。
  - 「main を取り込む前提」を[本文に追記](#範囲方針は本文に追記する)して dispatch する（子は ready 化の前に先の PR を取り込む）。
- オーナーが `grilling` 等を明示したら通し、表の下に「子のセッションに入って問いに答える必要がある」と添える。
- 行を書き換えて返されたら、その語に gate・モデル・effort の引き直しを行い、**書き換えがあったときだけ**表を出し直す。
- シームは合意しない。列も足さない（→ [判断 0009](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0009-dispatched-tdd-records-seams-instead-of-asking.md)）。

## `create_session` の引数

根拠は [判断 0014](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0014-dispatch-arguments-pin-title-source-and-branch.md)。

| 引数 | 値 |
|---|---|
| `title` | `#<番号> [<フロー語>] <issue タイトル逐語>`（要約・切り詰めをしない） |
| `tags` | `["<フロー語>", "issue-<番号>", "<領域または種別>"]`。第 3 要素は `## タグの決め方` で取る。取れなければ 2 要素 |
| `prompt` | ``issue #<番号> に取り組む。Skill ツールで `<プラグイン名>:<フロー語>` を引数 `#<番号>` で発動する。``——この 1 文だけ。`/` や `<system-reminder>` で始めない（`create_session` が拒む）。リポ固有スキルは接頭辞なし |
| `model` | [モデル割り当て](#モデル割り当て)の値。必ず渡す（省くと親の model を継承する） |
| `effort` | `## effort 表に足す行` にそのフロー語の行があるときだけ、その値。行が無い・見出しが無いフローは渡さない（既定のまま）。リポ設定が指定したときだけ渡す |
| `source_url` | `## source_url` の値。必ず渡す |
| `outcome_branch` | `"claude/issue-<番号>"`。必ず渡す |
| `source_revision` | **`review-dialogue` のときだけ** `"claude/issue-<番号>"`。ほかは渡さない |
| `environment_id` | 渡さない（親を継承） |

`effort` の行は `<フロー語> <値> [small-diff]`（例: ``- `tdd high` ``、``- `review-dialogue high small-diff` ``）。`agent_doc.sh` はバッククォートの中だけを出すので、条件は必ず中に書く。

- 値は `low` / `medium` / `high` / `xhigh` / `max` のどれか。違う値・形が違う行は渡さず、承認表の下に 1 行添える。
- `small-diff` は、PR の差分が小さいときだけ渡す印。`gh api repos/{owner}/{repo}/pulls/<PR 番号>` の `additions + deletions` が 200 以下、または変更ファイルがすべて `docs/` か `*.md` のとき満たす。PR がまだ無い・測れないときは渡さない。
- `create_session` が `effort` を理由に拒否したとき（事前承認済みの場では拒否される）は、`effort` を外して 1 回だけ呼び直す。

### モデル割り当て

**既定は `claude-opus-5-5`。** 次の語だけ `claude-sonnet-5-5`（→ [判断 0005](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0005-model-follows-whether-errors-surface-immediately.md)）:

`tdd` / `wizard` / `research` / `prototype` / `resolving-merge-conflicts`

リポ固有スキルは、`## モデル表に足す行` に行があればそこに書いたモデル（実験を回すだけのスキルを sonnet にする等）、無ければ既定の opus。

- `review-dialogue` は opus から動かさない。sonnet 側に Haiku を置かない。
- モデル名の直指定（`sonnet` / `opus` / `haiku`）は受け付けない。表が実態に合わないなら表を直す。
- `create_session` がモデル ID でエラーを返したら、システムプロンプトのモデル一覧で現行 ID を確かめ、この表を直す。

### 呼び出し例

```
create_session(
  title:          "#683 [tdd] feat(skill): issue を CCW セッションへ dispatch するスキルを作る",
  tags:           ["tdd", "issue-683", "skill"],
  prompt:         "issue #683 に取り組む。Skill ツールで `mattpocock-skills:tdd` を引数 `#683` で発動する。",
  model:          "claude-sonnet-5-5",
  effort:         "high",  # effort 表に tdd の行があるリポのとき。無ければ渡さない
  source_url:     "<ccw-dispatch.md の source_url>",
  outcome_branch: "claude/issue-683",
)
```

そのレビュー（`#683 review-dialogue`）:

```
create_session(
  title:           "#683 [review-dialogue] feat(skill): issue を CCW セッションへ dispatch するスキルを作る",
  tags:            ["review-dialogue", "issue-683", "skill"],
  prompt:          "issue #683 に取り組む。Skill ツールで `dev-workflow:review-dialogue` を引数 `#683` で発動する。",
  model:           "claude-opus-5-5",
  source_url:      "<ccw-dispatch.md の source_url>",
  source_revision: "claude/issue-683",
  outcome_branch:  "claude/issue-683",
)
```

dispatch された子は、PR を作ると自分でこのレビューを dispatch する（[`child-review-dispatch.md`](./child-review-dispatch.md)）。
