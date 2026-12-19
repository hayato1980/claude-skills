# 観察 issue を見る

読むのは [`issue-inventory`](./SKILL.md) の手順 6b。格上げと close の案を出す（書き込みは手順 7 の承認後）。記録の付け方は [`landing.md`](../session-closeout/landing.md)「観察の記録」。

手順 3 で除外した open の `observation` issue（`gh api -X GET repos/{owner}/{repo}/issues -f labels=observation -f state=open`）の本文とコメントを読み、記録された**別個のセッション（PR）**を数える。同じ PR からの記録は 1 回とする（PR が無い記録はセッション ID で照合する）。

- **格上げ案**: 直近 60 日以内に、別個の PR で 3 回以上記録されたもの。`observation` ラベルを外して通常の issue にする案を出す（タイトルの `観察: ` を外し、実害を 1 行で言えるよう本文の先頭に書き直す案を添える）。格上げ後は通常の候補として次回以降の手順 4 に乗る
- **close 案**: 最後の記録（本文またはコメント）から 60 日間再発が無いもの。理由コメントつきで close（not planned）する案を出す
- 同じ内容の観察 issue が複数あれば、統合先を 1 つ決め、`duplicate` ラベル + 統合先へのコメント案を出す
- どれにも当たらないものは何もしない（件数だけ出力に載せる）
