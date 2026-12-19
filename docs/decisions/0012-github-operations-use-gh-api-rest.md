# 0012: GitHub の操作は `gh api`（REST）を正とし、MCP は併記しない

## 背景

この組織のクラウドセッションでは、GitHub の MCP ツール（`mcp__github__*`）が使えない。GraphQL は通らず、`gh pr` / `gh issue` などの porcelain も使えない。使えるのは `gh api`（REST）と、`gh api repos/{owner}/{repo}/pulls/{n}/ccr/` の REST shim である。MCP が使える環境も残るため、両方を併記する案もあった。

## 決めたこと

- **スキル・runbook の GitHub 操作は、`gh api`（REST）の呼び方だけを書く。** MCP のツール名は書かない。
- **`gh` の porcelain（`gh pr` / `gh issue` / `gh label` / `gh search`）は使わない。** `allowed-tools` の許可は `Bash(gh api:*)` に揃える。
- PR の購読（`subscribe_pr_activity` / `unsubscribe_pr_activity`）は MCP のまま使える。変えない。

## なぜか

- 併記すると、手順を読んだ子が「どちらで呼ぶか」と読み替えを毎回考えることになる。使えないツールを名指しした手順は、`allowed-tools` の許可も効かない。
- MCP が使える環境でも `gh api` は通るので、1 本に絞って失うものが無い。

## 0004 との関係

[0004](./0004-merge-gate-calls-the-github-api-directly.md) の前提「CCW には `gh` CLI が無い」は、この時点では当てはまらない。`gh api` が通る。ただし 0004 の決めたこと（`ready_wait_merge.sh` は `gh` に依存しない）は変えない。理由は 0004 の 5・6 にある別の事情（トークンの渡し方・プロキシの扱い）で残っている。
