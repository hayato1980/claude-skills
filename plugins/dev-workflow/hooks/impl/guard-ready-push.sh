#!/bin/bash
#
# PreToolUse hook (matcher: Bash): 次の 2 つを、実行の前に止める。
#   1. `gh api` の -f / --raw-field に `@<パス>` を渡す呼び出し（判定は scripts/raw_field_guard.py）。
#   2. `claude/issue-<番号>` の ready の PR へ push するコマンド（判定は scripts/push_guard.py）。
#
# この本体は、判定の対象になりえない入力を python を起動せずに通し、止めるときの案内を出して exit 2 にする。
# 確かめられなかったときは exit 1（コマンドは止めない）。片方が確かめられなくても、もう片方は確かめる。
set -uo pipefail

# 中継に渡す根は、この hook 自身の置き場から組み立てる（CLAUDE_PLUGIN_ROOT は旧版のプロセスで旧版を指すので信じない）。
root="$(cd "$(dirname "$0")/../.." && pwd)"

input="$(cat)"

status=0
case "$input" in
  *gh*api*@*)
    if ! command -v python3 >/dev/null 2>&1; then
      echo "guard-ready-push: gh api の引数を確かめられませんでした (python3 が見つかりません)。止めません。" >&2
      status=1
    else
      field="$(printf '%s' "$input" | { cd "$root/scripts" && python3 -m raw_field_guard; })" || status=1
      if [ -n "$field" ]; then
        cat >&2 <<EOF
gh api を止めました: -f / --raw-field は @ を解釈せず、${field} の @ 以降がファイルの中身ではなく文字列のまま送られます。
- ファイルの中身を送るなら -F（--field）を使う: -F ${field}
- @ で始まる文字列そのものを送るなら、JSON にして --input で渡す。
EOF
        exit 2
      fi
    fi
    ;;
esac

case "$input" in *git*push*) ;; *) exit "$status" ;; esac

if ! command -v python3 >/dev/null 2>&1; then
  echo "guard-ready-push: PR の状態を確かめられませんでした (python3 が見つかりません)。push は止めません。" >&2
  exit 1
fi

found="$(printf '%s' "$input" | { cd "$root/scripts" && python3 -m push_guard; })" || exit 1
[ -n "$found" ] || exit "$status"

read -r repo number branch <<<"$found"
cat >&2 <<EOF
push を止めました: ${branch} の PR #${number} は ready です。ready の間に push すると head が変わり、レビュー側のマージが 409 で止まります。
- CI が赤なら、PR を draft に戻してから直して push する: gh api -X POST repos/${repo}/pulls/${number}/ccr/convert_to_draft
- それ以外は push せずに待つ。終了時の hook に「push せよ」と促されても従わない。
EOF
exit 2
