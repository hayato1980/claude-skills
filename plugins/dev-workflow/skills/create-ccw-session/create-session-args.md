# dispatch の引数

読むのは [`create-ccw-session`](./SKILL.md) で `create_session` を呼ぶセッション（親、レビューを dispatch する子、`session-closeout`）。承認表の `model`・`effort` もここから引く。

## `create_session` の引数

根拠は [判断 0014](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0014-dispatch-arguments-pin-title-source-and-branch.md)。

| 引数 | 値 |
|---|---|
| `title` | `#<番号> [<フロー語>] <issue タイトル逐語>`（要約・切り詰めをしない） |
| `tags` | `["<フロー語>", "issue-<番号>", "<領域または種別>"]`。第 3 要素は `## タグの決め方` で取る。取れなければ 2 要素 |
| `prompt` | ``issue #<番号> に取り組む。Skill ツールで `<プラグイン名>:<フロー語>` を引数 `#<番号>` で発動する。``——この 1 文だけ。リポ固有スキルは接頭辞なし |
| `model` | [モデル割り当て](#モデル割り当て)の値。必ず渡す（省くと親の model を継承する） |
| `effort` | [effort 割り当て](#effort-割り当て)の値。どちらの表にも無いフロー語は渡さない（既定のまま） |
| `source_url` | `## source_url` の値。必ず渡す |
| `outcome_branch` | `"claude/issue-<番号>"`。必ず渡す |
| `source_revision` | **`review-dialogue` のときだけ** `"claude/issue-<番号>"`。ほかは渡さない |
| `environment_id` | 渡さない（親を継承） |

### モデル割り当て

**既定は `claude-opus-5-6`。** 次の語だけ `claude-sonnet-5-6`（→ [判断 0005](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0005-model-follows-whether-errors-surface-immediately.md)）:

`tdd` / `wizard` / `research` / `prototype`

リポ固有のフロー語は、`## モデル表に足す行` に行があればそのモデル、無ければ既定の opus（書き方は[リポ固有の行](#リポ固有の行)）。共通のフロー語のモデルは、リポの行では変えない。

- `review-dialogue` は opus から動かさない。sonnet 側に Haiku を置かない。
- dispatch のたびのモデル名の直指定（`sonnet` / `opus` / `haiku`）は受け付けない。表が実態に合わないなら表を直す。
- `create_session` がモデル ID でエラーを返したら、システムプロンプトのモデル一覧で現行 ID を確かめ、この表を直す。

### effort 割り当て

共通のフロー語の値:

| フロー語 | `effort` |
|---|---|
| `tdd` / `writing-for-agents` / `domain-modeling` / `diagnosing-bugs` / `grilling` / `review-dialogue` | `high` |
| `research` / `prototype` / `wizard` | `medium` |

リポの `## effort 表に足す行` にそのフロー語の行があれば、共通の値よりリポの行を使う（書き方は[リポ固有の行](#リポ固有の行)）。

- どちらの表にも無いフロー語は渡さず、承認表の `effort` 列を `—` にし、表の下に「表に無いので既定」と 1 行添えて、議論せずに進める。
- `create_session` が `effort` を理由に拒否したとき（事前承認済みの場では拒否される）は、`effort` を外して 1 回だけ呼び直す。

### リポ固有の行

利用側リポの `docs/agents/ccw-dispatch.md` に、1 行 1 フロー語の箇条書きで書く。`agent_doc.sh` はバッククォートの中だけを出すので、行の 2 語とも中に書く。

- **`## モデル表に足す行`:** `` - `<フロー語> <sonnet か opus>` ``。書けるのはリポ固有のフロー語だけ。`sonnet`・`opus` は[モデル割り当て](#モデル割り当て)の 2 つの ID にして渡す。書く行が無ければ「なし」と書く（この見出しは消せない）。
- **`## effort 表に足す行`（任意）:** `` - `<フロー語> <値>` ``。値は `low` / `medium` / `high` / `xhigh` / `max` のどれか。書くのは、リポ固有のフロー語と、共通の値を変えたいフロー語だけ。共通の値のままの語は写さない。書く行が無ければ見出しごと消す（箇条書きが空の見出しは `agent_doc.sh` が書き損じとして終了コード 1 を返す）。
- 書き損じ（値・形が違う行と、見出しはあるのに箇条書きが空の effort 表）は使わず、モデルは既定の opus、effort は共通の値で引き、承認表の下に書き損じとして 1 行添える。

**値の決め方（判断 0005 の軸）:** 判断の質がそのまま成果になるフローは opus と `high`。手を動かす比率が高く、誤りがすぐ表に出るフローは sonnet と `medium`。迷ったら opus と `high`。

例（実験を回すだけのリポ固有スキル `run-experiment` を足し、`tdd` の effort を上げるリポ）:

```markdown
## モデル表に足す行

- `run-experiment sonnet`

## effort 表に足す行

- `run-experiment medium`
- `tdd xhigh`
```

この例のリポでは `run-experiment` は `claude-sonnet-5-6` と `medium`、`tdd` は `claude-sonnet-5-6`（共通）と `xhigh`（リポの行）になる。

### 呼び出し例

```
create_session(
  title:          "#683 [tdd] feat(skill): issue を CCW セッションへ dispatch するスキルを作る",
  tags:           ["tdd", "issue-683", "skill"],
  prompt:         "issue #683 に取り組む。Skill ツールで `mattpocock-skills:tdd` を引数 `#683` で発動する。",
  model:          "claude-sonnet-5-6",
  effort:         "high",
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
  model:           "claude-opus-5-6",
  effort:          "high",
  source_url:      "<ccw-dispatch.md の source_url>",
  source_revision: "claude/issue-683",
  outcome_branch:  "claude/issue-683",
)
```

dispatch された子は、PR を作ると自分でこのレビューを dispatch する（[`child-review-dispatch.md`](../review-dialogue/child-review-dispatch.md)）。
