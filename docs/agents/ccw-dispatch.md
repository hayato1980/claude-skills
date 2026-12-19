# CCW dispatch（create-ccw-session）の設定

このリポは共有プラグインの配布元。issue はほぼすべてオーナーが書き、受け入れ基準まで本文にある。

## dispatch を止めるラベル

| ラベル | 扱い | 理由 |
|---|---|---|
| `ready-for-human` | dispatch しない | 人の判断・操作が要る |
| `wontfix` | dispatch しない | 対応しないと決めた |
| `deferred` | dispatch しない | 棚卸しで「今はやらない」と判断した |
| `duplicate` | dispatch しない | 統合先の issue で進める |
| `question` | 止めて聞く | 決まっていないことが残っている |

ラベルが無い issue は、共通の規則どおり止めて聞く。

## タグの決め方

`tags` の第 3 要素は、issue タイトルから次の順で最初に取れたものにする。

1. タイトルが `type(scope): ...` の形なら `scope`（例: `feat(decisions): ...` → `decisions`）。
2. タイトルにリポ内のパスがあれば、その先頭のディレクトリ名。`plugins/<name>/...` は `<name>`（例: `lib/sync-wizard-core.sh` → `lib`）。
3. どちらも取れなければ付けない（2 要素にする）。

## モデル表に足す行

なし（このリポに `.claude/skills/` のリポ固有スキルは無い）。

## effort 表に足す行

- `tdd high`
- `writing-for-agents high`
- `domain-modeling high`
- `diagnosing-bugs high`
- `grilling high`
- `review-dialogue high`
- `research medium`
- `prototype medium`
- `wizard medium`

## source_url

`https://github.com/hayato1980/claude-skills`
