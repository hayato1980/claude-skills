# dispatch の引数

読むのは [`create-ccw-session`](./SKILL.md) で `create_session` を呼ぶセッション（親、レビューを dispatch する子、`session-closeout`）。承認表の `model`・`effort` もこの出力から写す。

## `create_session` の引数

**引数はスクリプトが組み立てる。** 手で書き起こさず、次を `bash` を前置せず流し、出力の `do create_session {…}` の引数のまま呼ぶ。`<根>` はプラグインの根の絶対パス。

```bash
scripts/ci/session_closeout.sh --plugin-root <根> dispatch-args --issue <番号> --flow <フロー語> [--tag <第3要素>]
```

| 渡すもの | 内容 |
|---|---|
| `--issue <番号>` / `--pr <番号>` | どちらか 1 つ。`--pr` は issue を持たない PR のレビュー（[`pr-without-issue.md`](./pr-without-issue.md)）。どちらも渡さないと、起票前の承認表の行に写す `values {…}`（`model`・`effort`）だけが出る |
| `--flow` | フロー語（プラグイン名の接頭辞なし。SKILL.md が見つからなければ終了コード 1） |
| `--tag` | `tags` の第 3 要素。`ccw-dispatch.md` の `## タグの決め方` で取り、取れなければ付けない |
| `--repo owner/repo` | 課題管理先が `git remote origin` と違うときだけ |

- `title`・`tags` の順・`prompt`・`model`・`effort`・`source_url`・`outcome_branch`・`source_revision` はスクリプトが決める（→ [判断 0014](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0014-dispatch-arguments-pin-title-source-and-branch.md)）。`environment_id` は足さない（親を継承する）。
- `note` で始まる行は、承認表の下に添える（承認表を出さない dispatch では、応答で伝える）。
- 終了コード 1 は、引数を作らずに、理由を伝えてユーザーに聞くか人へ渡す。
- dispatch してよいかは判定しない（それは [`gate`](./SKILL.md#フロー語の実在確認)）。

### モデル割り当て

共通のフロー語のモデルの表は、`<根>/scripts/session_closeout/dispatch_args.py` だけにある。選ぶ軸は [判断 0005](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0005-model-follows-whether-errors-surface-immediately.md)。リポ固有のフロー語は[リポ固有の行](#リポ固有の行)で足し、行が無ければ opus になる。

- dispatch のたびのモデル名の直指定（`sonnet` / `opus` / `haiku`）は受け付けない。表が実態に合わないなら表を直す。
- `create_session` がモデル ID でエラーを返したら、システムプロンプトのモデル一覧で現行 ID を確かめ、`dispatch_args.py` の ID を直す（利用側リポからは `hayato1980/claude-skills` への起票を提案する）。

### effort 割り当て

共通のフロー語の値も `dispatch_args.py` にある。リポの `## effort 表に足す行` の行が、共通の値より優先する。

- どちらの表にも無いフロー語は `effort` が出ない。承認表の `effort` 列を `—` にし、`note` 行を添えて、議論せずに進める。
- `create_session` が `effort` を理由に拒否したとき（事前承認済みの場では拒否される）は、`effort` を外して 1 回だけ呼び直す。

### リポ固有の行

利用側リポの `docs/agents/ccw-dispatch.md` に、1 行 1 フロー語の箇条書きで書く。`dispatch-args` はバッククォートの中だけを読むので、行の 2 語とも中に書く。節の中の箇条書きの行と、行頭がバッククォートの行は、行のつもりとして読まれる。

- **`## モデル表に足す行`:** `` - `<フロー語> <sonnet か opus>` ``。書けるのはリポ固有のフロー語だけ（共通のフロー語のモデルは、リポの行では変えない）。書く行が無ければ「なし」と書く（この見出しは消せない）。
- **`## effort 表に足す行`（任意）:** `` - `<フロー語> <値>` ``。値は `low` / `medium` / `high` / `xhigh` / `max` のどれか。書くのは、リポ固有のフロー語と、共通の値を変えたいフロー語だけ。共通の値のままの語は写さない。書く行が無ければ見出しごと消す（箇条書きが空の見出しは書き損じになる）。
- 書き損じ（値・形が違う行、使える行が無く「なし」とも書いていないモデル表、Markdown の表が残ったモデル表、箇条書きが空の effort 表）は使われず、モデルは既定の opus、effort は共通の値になる。`dispatch-args` が `note` 行で知らせ、CI の `check-agent-headings` が落とす。

**値の決め方（判断 0005 の軸）:** 判断の質がそのまま成果になるフローは opus と `high`。手を動かす比率が高く、誤りがすぐ表に出るフローは sonnet と `medium`。迷ったら opus と `high`。

例（実験を回すだけのリポ固有スキル `run-experiment` を足し、`tdd` の effort を上げるリポ）:

```markdown
## モデル表に足す行

- `run-experiment sonnet`

## effort 表に足す行

- `run-experiment medium`
- `tdd xhigh`
```

この例のリポでは `run-experiment` は sonnet と `medium`、`tdd` は共通のモデルと `xhigh`（リポの行）になる。

### 呼び出し例

```bash
# issue の dispatch
scripts/ci/session_closeout.sh --plugin-root <根> dispatch-args --issue 683 --flow tdd --tag skill
# そのレビュー
scripts/ci/session_closeout.sh --plugin-root <根> dispatch-args --issue 683 --flow review-dialogue --tag skill
```

dispatch された子は、PR を作ると自分でこのレビューを dispatch する（[`child-review-dispatch.md`](../review-dialogue/child-review-dispatch.md)）。
