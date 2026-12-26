#!/bin/bash
#
# PostToolUse hook (matcher: mcp__github__create_pull_request と Bash):
# 作成した PR の head ブランチが `claude/issue-<N>` のとき、PR 作成直後のレビュー dispatch を思い出させる。
# PR の本文に #N を閉じるキーワードが無ければ、あわせて知らせる（本文は GitHub から読み、規則は body-check のもの。読めなければ stderr に出して飛ばす）。
#
# 背景: 手順は skills/review-dialogue/child-review-dispatch.md にあるが、子はスキルとしては発動しない。PR 作成直後は
# ハーネスの「subscribe してターンを終える」が勝ち、レビューが dispatch されないまま止まっていた。
# モデルが文書を読むかどうかに依存しないよう、PR 作成のタイミングで additionalContext を差し込む。
#
# 判定（PR の作成か・head は何か）と差し込み文は scripts/pr_creation/ の Python が持つ（#154）。この本体は
#   - Bash で `pulls` を含まない入力を、python を起動せずに捨てる（Bash は全呼び出しで中継が走る）
#   - python3 を、利用側 cwd の同名モジュールに乗っ取られない形（scripts/ に cd して -m）で呼ぶ
# だけ。判定の規則と経緯（#74・#116・#146 の B1）は scripts/pr_creation/detect.py の docstring に書く。
# python3 が無い・Python が例外を出したときは、黙って成功にせず stderr に出して exit 1（non-blocking）。黙ると、この hook が
# 防ぎたい「レビューが dispatch されないまま止まる」がそのまま起きる。入力が読めない・判定対象外は何も出さず exit 0。
set -uo pipefail

# 中継に渡す根は、この hook 自身の置き場から組み立てる（CLAUDE_PLUGIN_ROOT は旧版のプロセスで旧版を指すので信じない）。
root="$(cd "$(dirname "$0")/../.." && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "pr-review-dispatch: python3 が見つからないため判定できません。$(<"$root/scripts/pr_creation/manual.md")" >&2
  exit 1
fi

input="$(cat)"

# Bash の入力は呼び出しのたびに来る。PR 作成（gh api …/pulls）でなければ、python を起動せずに捨てる。
case "$input" in
  *'"tool_name":"Bash"'* | *'"tool_name": "Bash"'*) case "$input" in *pulls*) ;; *) exit 0 ;; esac ;;
esac

printf '%s' "$input" | { cd "$root/scripts" && python3 -m pr_creation hook --plugin-root "$root"; }
