#!/bin/bash
#
# PostToolUse hook (matcher: Skill):
# hooks.json の Skill の登録はこの 1 本で、この本体は 2 つの入口を持つ。中継の名前は変えられないので、名前は役目の 1 つ目
# （dispatch された tdd のシーム）のまま。役目の 2 つ目は、PR を開くフローでのレビュー dispatch と push 前コマンドの念押し。
#   - `dev-workflow:*` の発動は version-notice.sh へ渡す（版の食い違いの通知と背景の更新。ブランチは問わない。判断 0020）。
#   - それ以外は stdin を scripts/pr_creation/ の `skill` サブコマンドへ渡す。どのフローに・どのブランチで・何を差し込むかは
#     Python が持つ（pr_creation/skill.py。判断 0009・0023）。
#
# jq（分岐に使う）・python3 が無いときは黙って成功にせず、stderr に出して exit 1（non-blocking）。入力が読めない・判定対象外は
# 何も出さず exit 0。
set -uo pipefail

# 中継に渡す根は、この hook 自身の置き場から組み立てる（CLAUDE_PLUGIN_ROOT は旧版のプロセスで旧版を指すので信じない）。
root="$(cd "$(dirname "$0")/../.." && pwd)"

# 判定できないときに、手で読む先を知らせて終わる。
cannot_judge() {
  local manual
  manual="$(<"$root/scripts/pr_creation/manual.md")"
  echo "tdd-seam-policy: $1 が見つからないため判定できません。claude/issue-<N> で tdd を実行しているなら、dev-workflow の skills/review-dialogue/child-tdd-seam.md「dispatch された tdd のシーム」を読んでください。${manual}" >&2
  exit 1
}

command -v jq >/dev/null 2>&1 || cannot_judge jq

input="$(cat)"
skill="$(printf '%s' "$input" | jq -r '.tool_input.skill? // empty' 2>/dev/null)"
case "${skill#/}" in dev-workflow:*) exec bash "$(dirname "$0")/version-notice.sh" skill <<<"$input" ;; esac

command -v python3 >/dev/null 2>&1 || cannot_judge python3

# 利用側 cwd の同名モジュールに乗っ取られないよう、scripts/ に cd して -m で呼ぶ。
fallback_cwd="${CLAUDE_PROJECT_DIR:-$PWD}"
printf '%s' "$input" | { cd "$root/scripts" && python3 -m pr_creation skill --plugin-root "$root" --fallback-cwd "$fallback_cwd"; }
