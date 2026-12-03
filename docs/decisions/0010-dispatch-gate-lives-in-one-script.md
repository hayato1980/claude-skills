# 0010: 払い出す前の門（ラベル以外）はスクリプト `gate` の 1 か所だけに置く

## 決めたこと

- **フロー語が実在し Skill ツールから呼べるか、同じ issue・同じフローの非アーカイブのセッション（`review-dialogue` 以外のフローでは、フロー語によらず同じ issue の修正側（push する側）のセッション、または同じフローのセッション）が無いか、open な issue にマージ済み PR（spec の形）が無いか、の判定は `session_closeout gate` の 1 か所だけに置く。** 結果は `pass`（終了コード 0）か、`stop <コード> <理由>` の行（終了コード 4）。コードは `flow-not-found` / `flow-not-invocable` / `duplicate-session` / `spec-issue`。重なれば全部出す。
- `create-ccw-session` の本文は「保存ファイルを作って `gate` を流し、止まったら理由をオーナーに返す」だけを書き、判定の規則を写さない。ラベルの門だけはリポ固有の設定（`docs/agents/ccw-dispatch.md`）なので本文に残る。
- `spec-issue` は、オーナーが「このまま払い出す」と明示したときだけ `--allow-spec` で、`duplicate-session` は、オーナーが「そのまま進める」を選んだときだけ `--allow-duplicate` で通す。`review-dialogue` は実装 PR のあとに払い出すので、spec 判定（`spec-issue`）の対象にしない。
- 中継が無い・失敗した、終了コードが 0 でも 4 でもないときは、門を通れていないので払い出さず人へ渡す。

## なぜか

スキルの本文は、セッションを起動した時点の版のまま読まれ続ける。門が本文にあると、修正（#60）より前に起動した親セッションは旧い規則のまま払い出し、`disable-model-invocation` の語を払い出して子が一度も動かなかった。hook（#63）と `counterpart`（[0008](./0008-counterpart-rule-lives-in-one-script.md)）と同じく、中継が最新の本体を呼ぶ形にすれば、古い親にも修正が届く。

## 変えないもの

- [0008](./0008-counterpart-rule-lives-in-one-script.md): 同じ入口（`session_closeout`）と中継、許可ルールを使う。
