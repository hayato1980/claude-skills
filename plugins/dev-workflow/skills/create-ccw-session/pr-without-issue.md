# issue を持たない PR のレビュー dispatch

**読むのは、`/create-ccw-session #<PR番号> review-dialogue` を受けた親。** オーナーが直接作業で作った PR（head が `claude/issue-<番号>` でない）は自動 dispatch の対象外なので、手で dispatch する。手順は [`SKILL.md`](./SKILL.md) と同じで、違うところだけをここに書く。

- **門は PR のラベルで行う。** PR にラベルが無いのは「止めて聞く」に当てない（オーナー自身が出した成果物で、triage の対象ではない）。「dispatch しない」「止めて聞く」のラベルが付いているときだけ止める。
- **`gate` は流さない**（`--flow` は issue 用）。

`create_session` の引数のうち、次の 4 つを差し替える。ほかは `SKILL.md` の表と同じ。

| 引数 | 値 |
|---|---|
| `title` | `PR #<番号> [review-dialogue] <PR タイトル逐語>` |
| `tags` | `["review-dialogue", "pr-<PR番号>", "<第 3 要素>"]` |
| `prompt` | ``PR #<PR番号> に取り組む。Skill ツールで `dev-workflow:review-dialogue` を引数 `#<PR番号>` で発動する。``（読み替えの指示は書かない） |
| `source_revision` / `outcome_branch` | PR の head ブランチ名そのもの（`gh api repos/{owner}/{repo}/pulls/<PR番号>` の `head.ref`） |

**修正側はこのセッション自身**（役割は PR に対する立場に宿る）。`create_session` の前に、自分へ `pr-<PR番号>` タグを付ける。自分の id は `get_session()`（`session_id` 省略）で読む:

```
mcp__claude-code-remote__set_session_tags(session_ids=["<自分の session id>"], add=["pr-<PR番号>"])
```

付けないと、レビュー側が相手を引けず（0 行）、往復が片方向になる。付ければ、往復の「相手を引く」（→ [runbook](../review-dialogue/runbook.md)「ラウンドの閉じ方」手順 1）も `session-closeout` の束ねも両側が `pr-<PR番号>` で引ける。dispatch したあとは [child-review-dispatch.md](./child-review-dispatch.md) 手順 3 のコードブロックに従い、場面ごとに runbook の節を引く。
