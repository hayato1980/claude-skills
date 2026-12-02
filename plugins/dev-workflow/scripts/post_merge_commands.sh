#!/usr/bin/env bash
# 各リポの docs/agents/pr-merge-gate.md から「マージ後に main で流すコマンド」を 1 行 1 コマンドで出す。
# 読み取りの規則（見出し無しは何もしない・箇条書きが空は非ゼロ）は section_commands.sh に 1 か所だけある。
#
# 使い方: post_merge_commands.sh <pr-merge-gate.md>
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "usage: $0 <pr-merge-gate.md>" >&2
  exit 3
fi
SCRIPT_DIR="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "${SCRIPT_DIR}/section_commands.sh" "$1" "マージ後に main で流すコマンド"
