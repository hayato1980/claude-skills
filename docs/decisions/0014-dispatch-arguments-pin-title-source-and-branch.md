# 0014: dispatch の引数で、title・prompt・source_url・outcome_branch を固定する

## 決めたこと

- **`title` は `#<番号> [<フロー語>] <issue タイトル逐語>`。** 要約・切り詰めをしないので、GitHub と文字列一致で逆引きできる。角括弧のフロー語は、セッション一覧でどのフローか見分けるため。`tags` の第 1 要素にも入っているが、一覧ではタグが見えない。実装とレビューは同じ issue 番号・同じタイトルで並走するので、これが無いと一覧が同名の 2 行になる。issue タイトルが `[area] ...` 形式なら `[tdd] [area]` と 2 連するが、前がフロー・後ろが領域と位置で決まるのでそのままにする。
- **`prompt` は「Skill ツールで `<プラグイン名>:<フロー語>` を発動する」の 1 文だけ。** `create_session` は `/` で始まる prompt を拒むので、文章で始め、スキルを言葉で指す。プラグイン配布のスキルは接頭辞込みの名前が正しい名前で、短縮形は解決しない。issue の要約・作業ブランチの起点・draft PR の作り方は、子の側で `CLAUDE.md` とハーネスが供給するので、重ねて書くと無効な指示が残るだけになる。
- **`model` は必ず渡す。** 省くと親の model を継承し、割り当て（[0005](./0005-model-follows-whether-errors-surface-immediately.md)）が効かない。
- **`source_url` は必ず渡す。** 省いても `environment_id` の継承で親の環境のソース定義ごと引き継がれ、正しくクローンされる。それでも渡すのは、意図がセッションの記録に残るため。
- **`outcome_branch` は `claude/issue-<番号>` を必ず渡す。** セッション一覧のグルーピングキーは `session_context.sources` ではなく `session_context.outcomes` で、これはセッション作成時に `outcome_branch` からのみ埋まる。渡さないと "Other" に落ち、PR をマージしても変わらない。指定するとハーネスの自動サフィックス（ランダム 6 文字）が付かず、この名前にそのまま push される。
- **同じ issue に push する子を 2 つ同時に走らせない。** 取り合いになるのは両方が push するときで、並走そのものではない。レビュー側は push しないので、修正側と並走しても取り合わない（往復の前提）。重複の判定は `gate`（[0010](./0010-dispatch-gate-lives-in-one-script.md)）が行う。
- **`source_revision` は `review-dialogue` のときだけ渡す。** レビューは実装済みブランチを起点にし、`counterpart` はこの revision でレビュー側を見分ける。

## なぜか

`title`・`outcome_branch` の形は、dispatch した後に人と道具が子を探す鍵になる。`session-closeout`・`counterpart`・セッション一覧のどれも、この形を前提に引く。
