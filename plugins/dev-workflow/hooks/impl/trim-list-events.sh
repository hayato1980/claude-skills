#!/bin/bash
#
# PostToolUse hook (matcher: mcp__claude-code-remote__list_events):
# `list_events` の結果から、ツールの入出力と計測値を落としてから文脈へ渡す。
#
# 残すものと絞る規則は scripts/session_closeout/results.py の 1 か所。この本体は
# python3 を、利用側 cwd の同名モジュールに乗っ取られない形（scripts/ に cd して -m）で呼ぶだけ。
# 絞れないとき・python3 が無いときは、何も出さず exit 0（元の出力をそのまま通す。この hook は情報を足さず、落とすだけ）。
# 大きすぎてファイルに保存された結果は、hook に保存先の案内しか届かないので、絞らない。
set -uo pipefail

command -v python3 >/dev/null 2>&1 || exit 0

root="$(cd "$(dirname "$0")/../.." && pwd)"
{ cd "$root/scripts" && python3 -m session_closeout trim-hook; } 2>/dev/null || exit 0
