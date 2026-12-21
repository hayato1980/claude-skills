#!/usr/bin/env bash
# 各リポの docs/agents/*.md の「## 見出し」の下の箇条書き ``- `x` `` を、x だけ 1 行 1 個で出す。
# ready_wait_merge.sh が使う設定読みの実体（旧 section_bullets / section_commands / blocking_jobs /
# local_gate_commands / post_merge_commands をここ 1 本にまとめた）。
#
# 必須か任意かは引数で渡さず agent-headings.json から引く（headings = 必須、optional_headings = 任意）。
# 「見出しが無ければ何もしない」の正本と同じ場所になる。
#
# 読み取りの規則: 見出しは行の完全一致の `## `。次の `## ` で終わる（`### ` では終わらない）。
# 同じ見出しが重複していれば連結する。フェンス付きコードブロックの中の行（`## ` で始まる行・箇条書きとも）は読まない
# （フェンスの中はコード例で、設定ではないので、見出しも箇条書きも読まない）。
# フェンスの開閉は runbook_section.py の `--outside-fences`（python3 が要る。動かなければ fail-closed で 1）が持つ。
#
# 終了コード:
#   0 = 読めた / 任意の見出しが無い（何も出さない）
#   1 = ファイルが無い / 必須の見出しが無い・箇条書きが空（fail-closed）/ 任意の見出しはあるのに箇条書きが空
#       / フェンスの外の行を取り出せない（python3 が動かない・読めない。任意の見出しでも 1）
#   3 = 用法エラー / agent-headings.json に無い見出し
#
# 使い方: agent_doc.sh <doc.md> <見出し（'## ' を除いたもの）>
#        source agent_doc.sh; agent_doc_bullets <doc.md> <見出し>
# source されたとき呼び手のシェルの errexit / nounset / pipefail を変えない（set は CLI 分岐の中だけ）。

_AGENT_DOC_DIR="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_AGENT_DOC_SPEC="${_AGENT_DOC_DIR}/../agent-headings.json"
_AGENT_DOC_FENCE_READER="${_AGENT_DOC_DIR}/runbook_section.py"

agent_doc_bullets() {
  if [ $# -ne 2 ]; then
    echo "usage: agent_doc_bullets <doc.md> <heading>" >&2
    return 3
  fi
  local doc="$1" heading="$2" kind
  kind="$(jq -r --arg h "$heading" '
    [.files[] | (if (.headings // [] | index($h)) then "required"
                 elif (.optional_headings // [] | index($h)) then "optional" else empty end)]
    | first // "unknown"' "$_AGENT_DOC_SPEC")" || {
    echo "agent-headings.json を読めません: ${_AGENT_DOC_SPEC}" >&2
    return 3
  }
  if [ "$kind" = "unknown" ]; then
    echo "agent-headings.json に無い見出しです: ${heading}" >&2
    return 3
  fi
  if [ ! -f "$doc" ]; then
    echo "設定ファイルがありません: ${doc}" >&2
    return 1
  fi

  # フェンスの外の行だけにしてから読む。変換が動かなければ読めたことにしない（fail-closed）。
  local outside bullets rc=0
  outside="$(python3 "$_AGENT_DOC_FENCE_READER" --outside-fences "$doc")" || {
    echo "フェンスの外の行を取り出せません: ${doc}" >&2
    return 1
  }
  bullets="$(awk -v heading="## ${heading}" '
    /^## / { in_section = ($0 == heading); found = found || in_section; next }
    in_section && match($0, /^- `[^`]+`/) {
      print substr($0, RSTART + 3, RLENGTH - 4)
    }
    END { exit found ? 0 : 4 }
  ' <<<"$outside")" || rc=$?

  case "$rc" in
    0) ;;
    4)
      [ "$kind" = "optional" ] && return 0 # 設定の無いリポは何もしない
      echo "${doc} に『## ${heading}』の見出しがありません" >&2
      return 1
      ;;
    *) return 1 ;;
  esac
  if [ -z "$bullets" ]; then
    echo "${doc} に『## ${heading}』の見出しはありますが、箇条書き（- \`...\`）がありません" >&2
    return 1
  fi
  printf '%s\n' "$bullets"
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
