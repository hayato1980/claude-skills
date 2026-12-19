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
| `effort` | `## effort 表に足す行` にそのフロー語の行があるときだけ、その値。行が無い・見出しが無いフローは渡さない（既定のまま）。リポ設定が指定したときだけ渡す |
| `source_url` | `## source_url` の値。必ず渡す |
| `outcome_branch` | `"claude/issue-<番号>"`。必ず渡す |
| `source_revision` | **`review-dialogue` のときだけ** `"claude/issue-<番号>"`。ほかは渡さない |
| `environment_id` | 渡さない（親を継承） |

`effort` の行は `<フロー語> <値> [small-diff]`（例: ``- `tdd high` ``、``- `review-dialogue high small-diff` ``）。`agent_doc.sh` はバッククォートの中だけを出すので、条件は必ず中に書く。

- 値は `low` / `medium` / `high` / `xhigh` / `max` のどれか。違う値・形が違う行は渡さず、承認表の下に 1 行添える。
- 見出しはあるが、そのフロー語の行が無いときは渡さず、承認表の `effort` 列を `—` にし、表の下に「表に無いので既定」と 1 行添えて、議論せずに進める。見出しそのものが無いリポでは添えない。
- `small-diff` は、PR の差分が小さいときだけ渡す印。`gh api repos/{owner}/{repo}/pulls/<PR 番号>` の `additions + deletions` が 200 以下、または変更ファイルがすべて `docs/` か `*.md` のとき満たす。PR がまだ無い・測れないときは渡さない。
- `create_session` が `effort` を理由に拒否したとき（事前承認済みの場では拒否される）は、`effort` を外して 1 回だけ呼び直す。

### モデル割り当て

**既定は `claude-opus-5-5`。** 次の語だけ `claude-sonnet-5-5`（→ [判断 0005](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0005-model-follows-whether-errors-surface-immediately.md)）:

`tdd` / `wizard` / `research` / `prototype`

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
