# 0023: 文書を直す依頼は writing-for-agents に回し、レビューにも回す

> [判断 0013](./0013-parent-proposes-flow-and-owner-decides.md) の、`ask-matt` の分岐表を読んで案を出す段の前に、変えるものの種類でフローを決める段を足した。
>
> 項「レビューの重さ」は、印 `small-diff` の仕組みを消したため外した（このリポの `effort` 表は行に条件を持たない）。外した後の版を正とする。

## 決めたこと

- **フローは、変えるものの種類で決める。** 親がフロー案を出すとき、`ask-matt` の分岐表より先に当てる。分類の軸は「コードと実行できるテスト」「エージェント向けの文書（手順書・ランブック・スキル・エージェント定義など）と README などの文書」「ADR・GLOSSARY」「`docs/research/`」の 4 つで、それぞれ `tdd`・`writing-for-agents`・`domain-modeling`・`research` に回す。表は [`create-ccw-session/flow-proposal.md`](../../plugins/dev-workflow/skills/create-ccw-session/flow-proposal.md) の「フロー案の出し方」を正とし、ここには写さない。
- **`tdd` はコードと実行できるテストがあるときだけ。** コードと一緒に手順書・README を直すのは同じ PR でよい。文書だけの依頼は `tdd` に回さない。
- **ADR・GLOSSARY をほかの変更と混ぜない。** コードまたは手順書と一緒に ADR・GLOSSARY を変える依頼は、親がオーナーに issue の分割を提案する。`tdd` の中で ADR が書き換わる経路を残さないためと、ADR の改版ルール（変えた判断を両側から辿れるようにする）と手順書に経緯を書かない規則（[判断 0021](./0021-skill-docs-do-not-carry-history.md)）が同じ差分で衝突するため。
- **`writing-for-agents` は PR を開くフローとして扱う。** hook `tdd-seam-policy` の固定の一覧（`FLOWS_THAT_OPEN_A_PR`）に入れ、レビュー dispatch と push 前コマンドの一文を差し込む。`tdd` 専用のシームの手順は差し込まない。
- **モデルは既定の opus。** 文書の誤りはテストで表に出ず、読んだエージェントが後で外れて初めて分かる（[判断 0005](./0005-model-follows-whether-errors-surface-immediately.md) の基準）。
- **レビュー基準（`standards.md`）は足さない。** 文書に効く基準は、今ある個別の判断（0007・0021 など）のまま。`writing-for-agents` の原則（単一の正本・no-op の削除・段階的開示）まで基準にするかは、運用で指摘の抜けが見えてから決める。
- **親の誤ルーティングは検知しない。** 規則は `create-ccw-session/flow-proposal.md` の「フロー案の出し方」にだけ置く（[判断 0022](./0022-parent-routes-work-requests-to-dispatch.md) と同じ扱い）。

## なぜか

- 文書を直す依頼の受け皿が `tdd` しかなく、手順書や ADR の変更が `tdd` に回っていた。`tdd` の中で ADR が書き換わる事故も起きた。
- [判断 0007](./0007-tests-do-not-read-file-contents-with-regex.md) はファイルの中身を正規表現で見るテストを禁じるので、文書に `tdd` を当てても検証が形だけになる。
- `writing-for-agents` が一覧に無いと、そのフローで PR を作ってもレビュー dispatch が差し込まれず、レビューを飛ばした PR になる。
- 文書を一覧から外すと決めた記録は無く、抜け落ちとみられる。

## 採らなかった案

- **`plugins/*/skills/**` の変更を `tdd` の中で検知して止める:** 判定のコストに見合わない。親の入口に書くだけにする。
- **ADR も `writing-for-agents` に回す:** 上の衝突を差分ごとに避ける必要が出る。ADR は既に PR を開くフローの一覧にある `domain-modeling` に回す。
