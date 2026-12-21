#!/usr/bin/env bash
# 各リポの docs/agents/*.md の「## 見出し」の下の値を、1 行 1 個で出す。`scripts/agent_doc.py` を呼ぶだけの adapter。
# ready_wait_merge.sh が source する関数 agent_doc_bullets を残してある。
#
# 読み取りの規則（必須・任意・旧い名前・フェンス・重複見出しの連結・値の形）は agent_doc.py の `read` が持つ。ここには持たない。
# 必須か任意かは引数で渡さず agent-headings.json から引く（headings = 必須、optional_headings = 任意）。
#
# 終了コード（agent_doc.py と同じ）:
#   0 = 読めた / 任意の見出しが無い（何も出さない）
#   1 = ファイルが無い / 必須の見出しが無い・値が空（fail-closed）/ 任意の見出しはあるのに値が空
#       / 読み取りが動かない（python3 が動かない・読めない。任意の見出しでも 1）
#   3 = 用法エラー / agent-headings.json に無い見出し
#
# 使い方: agent_doc.sh <doc.md> <見出し（'## ' を除いたもの）>
#        source agent_doc.sh; agent_doc_bullets <doc.md> <見出し>
# source されたとき呼び手のシェルの errexit / nounset / pipefail を変えない（set は CLI 分岐の中だけ）。

_AGENT_DOC_DIR="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_AGENT_DOC_READER="${_AGENT_DOC_DIR}/agent_doc.py"

agent_doc_bullets() {
  if [ $# -ne 2 ]; then
    echo "usage: agent_doc_bullets <doc.md> <heading>" >&2
    return 3
  fi
  local rc=0
  python3 "$_AGENT_DOC_READER" read "$1" "$2" || rc=$?
  case "$rc" in
    0 | 1 | 3) return "$rc" ;;
    *)
      echo "見出しを読めません（python3 が動かない）: ${1}" >&2
      return 1
      ;;
  esac
}

# source されたときは関数だけ定義する。直接実行したときだけ CLI として動く。
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -euo pipefail
  if [ $# -ne 2 ]; then
    echo "usage: $0 <doc.md> <heading>" >&2
    exit 3
  fi
  agent_doc_bullets "$1" "$2"
fi
