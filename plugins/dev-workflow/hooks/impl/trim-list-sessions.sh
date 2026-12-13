#!/bin/bash
#
# PostToolUse hook (matcher: mcp__claude-code-remote__list_sessions):
# `list_sessions` の結果を、スクリプトが読む項目だけに絞ってから文脈へ渡す（#130）。1 回約 6.5k トークンの一覧が文脈に溜まるのを減らす。
#
# 残す項目の一覧と絞る規則は scripts/session_closeout/results.py の 1 か所（判断 0008 / 0016）。この本体は
# python3 を、利用側 cwd の同名モジュールに乗っ取られない形（scripts/ に cd して -m）で呼ぶだけ。
# 絞れないとき・python3 が無いときは、何も出さず exit 0（元の出力をそのまま通す。この hook は情報を足さず、落とすだけ）。
set -uo pipefail

command -v python3 >/dev/null 2>&1 || exit 0

root="$(cd "$(dirname "$0")/../.." && pwd)"
{ cd "$root/scripts" && python3 -m session_closeout trim-hook; } 2>/dev/null || exit 0
