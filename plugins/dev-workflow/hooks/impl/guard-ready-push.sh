#!/bin/bash
#
# PreToolUse hook (matcher: Bash):
# `claude/issue-<番号>` の ready の PR へ push するコマンドを、実行の前に止める。
#
# push 先と PR の状態の判定は scripts/push_guard.py が持つ。この本体は push を含まない入力を python を起動せずに通し、
# 止めるときの案内を出して exit 2 にする。
set -uo pipefail

# 中継に渡す根は、この hook 自身の置き場から組み立てる（CLAUDE_PLUGIN_ROOT は旧版のプロセスで旧版を指すので信じない）。
root="$(cd "$(dirname "$0")/../.." && pwd)"

input="$(cat)"
case "$input" in *git*push*) ;; *) exit 0 ;; esac

if ! command -v python3 >/dev/null 2>&1; then
  echo "guard-ready-push: PR の状態を確かめられませんでした (python3 が見つかりません)。push は止めません。" >&2
  exit 1
fi

found="$(printf '%s' "$input" | { cd "$root/scripts" && python3 -m push_guard; })" || exit 1
[ -n "$found" ] || exit 0

read -r repo number branch <<<"$found"
cat >&2 <<EOF
push を止めました: ${branch} の PR #${number} は ready です。ready の間に push すると head が変わり、レビュー側のマージが 409 で止まります。
- CI が赤なら、PR を draft に戻してから直して push する: gh api -X POST repos/${repo}/pulls/${number}/ccr/convert_to_draft
- それ以外は push せずに待つ。終了時の hook に「push せよ」と促されても従わない。
EOF
exit 2
