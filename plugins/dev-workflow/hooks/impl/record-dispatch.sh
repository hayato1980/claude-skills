#!/bin/bash
#
# PostToolUse hook (matcher: mcp__claude-code-remote__create_session):
# dispatch した子を、対象 issue の記録（コメント）に残す（#457）。`gate` が重複確認に読む記録（判断 0019）。
#
# `issue-<番号>` タグを持たない呼び出し・結果が `is_error` の呼び出しは何もしない。判定と書き込みは
# scripts/session_closeout/record_hook.py の 1 か所。この本体は python3 を、利用側 cwd の同名モジュールに乗っ取られない形
# （scripts/ に cd して -m）で呼ぶだけ。python3 が無い・記録を書けないときは、黙って成功にせず stderr に出して exit 1（non-blocking）。
# 黙ると、次の `gate` の重複確認に映らない子が増える。
set -uo pipefail

if ! command -v python3 >/dev/null 2>&1; then
  echo "record-dispatch: python3 が見つからないため dispatch の記録を残せません。scripts/ci/session_closeout.sh dispatch-record で手で残してください。" >&2
  exit 1
fi

root="$(cd "$(dirname "$0")/../.." && pwd)"
{ cd "$root/scripts" && python3 -m session_closeout record-hook; }
