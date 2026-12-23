# 0010: dispatch する前の門（ラベル以外）はスクリプト `gate` の 1 か所だけに置く

> 重複セッションの探し方は [判断 0019](./0019-dispatch-gate-reads-the-dispatch-record-on-the-issue.md) で変えた（issue に残した dispatch の記録を読む）。古い版が読まれ続ける問題への対処は [判断 0020](./0020-plugin-update-hook-waits-and-reports-stale-version.md)、中継の版の決め方の広がりは [判断 0017](./0017-relays-are-generated-and-merge-gate-takes-plugin-root.md)。`gate` への結果の渡し方は [判断 0018](./0018-reasks-are-requested-by-call-lines-and-read-from-the-record.md) で、保存ファイルから記録に変えた。門の規則が 1 か所であることは変わらない。

## 決めたこと

- **フロー語が実在し Skill ツールから呼べるか、同じ issue・同じフローの非アーカイブのセッション（`review-dialogue` 以外のフローでは、フロー語によらず同じ issue の修正側（push する側）のセッション、または同じフローのセッション）が無いか、open な issue にマージ済み PR（spec の形）が無いか、の判定は `session_closeout gate` の 1 か所だけに置く。** 結果は `pass`（終了コード 0）か、`stop <コード> <理由>` の行（終了コード 4）。コードは `flow-not-found` / `flow-not-invocable` / `duplicate-session` / `spec-issue`。重なれば全部出す。
- `create-ccw-session` の本文は「`gate` を流し、止まったら理由をオーナーに返す」だけを書き、判定の規則を写さない。ラベルの門だけはリポ固有の設定（`docs/agents/ccw-dispatch.md`）なので本文に残る。
- `spec-issue` は、オーナーが「このまま dispatch する」と明示したときだけ `--allow-spec` で、`duplicate-session` は、オーナーが「そのまま進める」を選んだときだけ `--allow-duplicate` で通す。`review-dialogue` は実装 PR のあとに dispatch するので、spec 判定（`spec-issue`）の対象にしない。
- 中継が無い・失敗した、終了コードが 0 でも 4 でもないときは、門を通れていないので dispatch せず人へ渡す。

## なぜか

スキルの本文は、セッションを起動した時点の版のまま読まれ続ける。門が本文にあると、修正（#60）より前に起動した親セッションは旧い規則のまま dispatch し、`disable-model-invocation` の語を dispatch して子が一度も動かなかった。hook（#63）と `counterpart`（[0008](./0008-counterpart-rule-lives-in-one-script.md)）と同じく、中継が最新の本体を呼ぶ形にすれば、古い親にも修正が届く。

## 手放したもの（#92）

中継が呼ぶ本体の版は、`installed_plugins.json` の記録ではなく、スキルが読み込まれた版の根（`--plugin-root`）で決める。記録の更新が遅れると、本文は新しく本体は古い、という食い違いで `pull` / `gate` が落ちたため。代わりに、**修正より前に起動した親セッションは、読み込んだ古い版の `gate` / `counterpart` を呼び続ける**（上の「古い親にも修正が届く」性質は、`--plugin-root` を渡す呼び方では成り立たない）。食い違いで落ちるより、読み込んだ版の中で整合して動くほうを取った。古い親に届けたい修正は、親を起動し直してもらう。`--plugin-root` を渡さない呼び方（記録を引く従来の経路）は、後方互換として残る。

## 変えないもの

- [0008](./0008-counterpart-rule-lives-in-one-script.md): 同じ入口（`session_closeout`）と中継、許可ルールを使う。
