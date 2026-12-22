# issue を持たない PR のレビュー dispatch

**読むのは、`/create-ccw-session #<PR番号> review-dialogue` を受けた親。** head が `claude/issue-<番号>` でない PR は自動 dispatch の対象外なので、手で dispatch する。手順は [`SKILL.md`](./SKILL.md) と同じで、違うところだけを書く。

- **門は PR のラベルで行う。** PR にラベルが無いのは「止めて聞く」に当てない（オーナー自身が出した成果物で、triage の対象ではない）。「dispatch しない」「止めて聞く」のラベルが付いているときだけ止める。
- **`gate` は流さない**（`--flow` は issue 用）。

`create_session` の引数は [`create-session-args.md`](./create-session-args.md#create_session-の引数) のとおりスクリプトで作る。`--issue` の代わりに `--pr` を渡す（`review-dialogue` だけ）:

```bash
scripts/ci/session_closeout.sh --plugin-root <根> dispatch-args --pr <PR番号> --flow review-dialogue [--tag <第3要素>]
```

`<根>` はプラグインの根の絶対パス。出力の引数は書き足さず、そのまま呼ぶ（読み替えの指示も足さない）。

**修正側はこのセッション自身**（役割は PR に対する立場に宿る）。`create_session` の前に、自分へ `pr-<PR番号>` タグを付ける。自分の id は `get_session()`（`session_id` 省略）で読む:

```
mcp__claude-code-remote__set_session_tags(session_ids=["<自分の session id>"], add=["pr-<PR番号>"])
```

付けないと、レビュー側が相手を引けず、往復が片方向になる。dispatch したあとは [child-review-dispatch.md](../review-dialogue/child-review-dispatch.md) 手順 3 のコードブロックに従い、場面ごとに runbook の節を引く。
