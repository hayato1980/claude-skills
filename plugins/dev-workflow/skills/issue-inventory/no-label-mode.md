# ラベル無しモード

読むのは [`issue-inventory`](./SKILL.md) の手順 2 で、tracker に `deferred` か `duplicate` が無かったとき。利用側リポのための分岐で、ラベルが無くても棚卸しを止めずに最後まで進める。

- `deferred` が無ければ、今回の棚卸しはラベル無しモードのまま最後まで進める（停止しない）。
  - `gh api` が使えるなら、`deferred` の作成（`gh api repos/{owner}/{repo}/labels -f name=deferred ...`、付与は `issues/<番号>/labels`）を手順 7 の書き込み提案に含める（承認後に実行する。ここでは作らない）。
  - 無ければ、出力の末尾に「`deferred` ラベルが無いため見送り判断はラベルに残せません。オーナーに作成を依頼してください」と 1 行添える。
- `duplicate` が無い場合も同様に 1 行案内して続行する（GitHub ではデフォルトで存在するため、通常は起きない）。
