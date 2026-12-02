#!/usr/bin/env bash
# 各リポの docs/agents/pr-merge-gate.md の「## 見出し」の下の箇条書き ``- `コマンド` `` を、1 行 1 コマンドで出す。
# local_gate_commands.sh（ready 前）と post_merge_commands.sh（マージ後）が見出しだけ変えて呼ぶ、読み取りの実体
# （規則を変えるとき 1 か所で済むようにここに持つ）。
#
# 契約: 見出しの下の箇条書き。次の `## ` で終わる。
# - 見出しが無い: 何も出さず 0 で終わる（設定の無いリポは従来どおり何もしない）。
# - 見出しはあるのに箇条書きが空: 非ゼロ（書き損じを黙って素通りさせない。blocking_jobs.sh と同じ考え方）。
# 節の読み取り規則は section_bullets.sh と共有（blocking_jobs.sh と同じ規則）。
#
# 使い方: section_commands.sh <pr-merge-gate.md> <見出し（'## ' を除いたもの）>
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 <pr-merge-gate.md> <heading>" >&2
  exit 3
fi
doc="$1"
heading="$2"
if [ ! -f "$doc" ]; then
  echo "設定ファイルがありません: ${doc}" >&2
  exit 1
fi

SCRIPT_DIR="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

set +e
commands_found="$(bash "${SCRIPT_DIR}/section_bullets.sh" "$doc" "$heading")"
reader_exit=$?
set -e

case "$reader_exit" in
  0) ;;
  4) exit 0 ;; # 見出しが無い = 設定の無いリポ。何もしない
  *) exit 1 ;;
esac

if [ -z "$commands_found" ]; then
  echo "${doc} に『## ${heading}』の見出しはありますが、箇条書き（- \`コマンド\`）がありません" >&2
  exit 1
fi
printf '%s\n' "$commands_found"
