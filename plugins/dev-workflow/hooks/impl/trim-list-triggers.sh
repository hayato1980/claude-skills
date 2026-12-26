#!/bin/bash
#
# PostToolUse hook (matcher: mcp__claude-code-remote__list_triggers):
# `list_triggers` の結果から、各予約の prompt を落としてから文脈へ渡す（#318）。全文は get_trigger で 1 件ずつ読める。
#
# 残す項目の一覧と絞る規則は scripts/session_closeout/results.py の 1 か所。この本体は
# python3 を、利用側 cwd の同名モジュールに乗っ取られない形（scripts/ に cd して -m）で呼ぶだけ。
# 絞れないとき・python3 が無いときは、何も出さず exit 0（元の出力をそのまま通す。足すのは、落としたことの案内だけ）。
set -uo pipefail

command -v python3 >/dev/null 2>&1 || exit 0

root="$(cd "$(dirname "$0")/../.." && pwd)"
{ cd "$root/scripts" && python3 -m session_closeout trim-hook; } 2>/dev/null || exit 0
