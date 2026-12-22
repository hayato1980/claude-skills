#!/bin/bash
#
# PostToolUse hook (matcher: Skill):
# この本体は、下の 2 つの役目と、`dev-workflow:*` の発動を version-notice.sh へ渡す入口（3 つ目。下の段落）を持つ。
# hooks.json の登録名（中継 tdd-seam-policy.sh）は変えられないので、名前は役目の 1 つ目のまま:
#   1. （本来の役目・判断 0009）dispatch された修正側が `mattpocock-skills:tdd` を発動したとき、上流の
#      「シームをユーザーと合意する」を置き換える手順（review-dialogue の child-tdd-seam.md「dispatch された tdd のシーム」）を思い出させる。
#   2. （#74 の保険・判断 0009 の追記・判断 0023）PR を開くフロー（FLOWS_THAT_OPEN_A_PR と、対象リポの docs/agents/ccw-dispatch.md
#      「## PR を開くフローに足す行」に挙がったスキル。#235）が claude/issue-<N> で発動されたとき、
#      PR 作成後のレビュー dispatch と、最初の push の前に対象リポの push 前コマンドを流すことを思い出させる。hooks.json への新しい登録（Bash の pr-review-dispatch）は
#      スナップショットが作り直されるまで効かないので、すでに効いているこの登録の本体から先に届ける。
#
# `dev-workflow:*` のスキルの発動は、上の 2 つではなく version-notice.sh に渡す（版の食い違いの通知と背景の更新。
# ブランチは問わない。判断 0020）。hooks.json の Skill の登録がこの 1 本なので、ここが入口になる。
#
# 背景（判断 0009）: dispatch された修正側の会話にはオーナーがいない。合意を求めて止まる・根拠が会話にしか
# 残らない・レビュー基準に反するシームを選ぶ、が起きていた。手順は skills/review-dialogue/child-tdd-seam.md に
# あるが、修正側はスキルとしては発動しないので、文書に書くだけでは届かない。tdd を発動した時点で additionalContext を差し込む。
#
# 判定（役目の 1 つ目と 2 つ目。`dev-workflow:*` は先に version-notice.sh へ渡し、ここを通らない）:
#   - `tool_input.skill`（先頭の `/` は許す）が FLOWS_THAT_OPEN_A_PR のどれか、または対象リポの
#     docs/agents/ccw-dispatch.md「## PR を開くフローに足す行」に挙がったスキルのときだけ（見出しが無い・読めないときは
#     FLOWS_THAT_OPEN_A_PR だけ。#235）。tdd にはシームの手順を足し、全フローに共通でレビュー dispatch と
#     push 前コマンドの一文を差し込む。code-review のように PR を作らないフロー（review-dialogue が呼ぶ）や、
#     どちらにも挙がっていないスキルには何も出さない。
#   - 現在のブランチが `claude/issue-<N>`（対象ブランチ）のときだけ。prompt では判定しない（#35）。
#     ブランチは入力の `cwd`（無ければ CLAUDE_PROJECT_DIR、さらに無ければ $PWD）で git に聞く。
#     直接作業のセッションはブランチ名が乱数なので反応しない（上流どおりオーナーと合意する）。
# 手順の本文は review-dialogue/child-tdd-seam.md の 1 か所にだけあり（判断 0009）、ここには写さない。差し込むのは、上流の合意手順を
# 置き換えることと、読む先（child-tdd-seam.md と standards.md の絶対パス）だけ。
# 上流 tdd の本文とこの差し込みのどちらが先に読まれるかは文書化されていないので、文面はどちらの順でも
# 上流の合意手順を置き換えるように書く。
# jq 不在は黙って成功にしない: stderr に出して exit 1（non-blocking）。入力が読めない・判定対象外は exit 0。
set -uo pipefail

if ! command -v jq >/dev/null 2>&1; then
  echo "tdd-seam-policy: jq が見つからないため判定できません。claude/issue-<N> で tdd を実行しているなら、dev-workflow の skills/review-dialogue/child-tdd-seam.md「dispatch された tdd のシーム」を読んでください。" >&2
  exit 1
fi

input="$(cat)"
skill="$(printf '%s' "$input" | jq -r '.tool_input.skill? // empty' 2>/dev/null)"
skill="${skill#/}"
# dev-workflow のスキルの発動は、版の食い違いの通知に渡す（比べる処理は version-notice.sh）。
case "$skill" in dev-workflow:*) exec bash "$(dirname "$0")/version-notice.sh" skill <<<"$input" ;; esac
# dispatch された子が走らせ、PR を作るフローだけが対象。dev-workflow:* の器・code-review・一覧に挙がっていないスキルは対象外。
FLOWS_THAT_OPEN_A_PR=" mattpocock-skills:tdd mattpocock-skills:diagnosing-bugs mattpocock-skills:research mattpocock-skills:prototype mattpocock-skills:wizard mattpocock-skills:domain-modeling mattpocock-skills:writing-for-agents "

dir="$(printf '%s' "$input" | jq -r '.cwd? // empty' 2>/dev/null)"
dir="${dir:-${CLAUDE_PROJECT_DIR:-$PWD}}"
branch="$(git -C "$dir" symbolic-ref --short -q HEAD 2>/dev/null || true)"
[[ "$branch" =~ ^claude/issue-([0-9]+)$ ]] || exit 0
issue="${BASH_REMATCH[1]}"

# CLAUDE_PLUGIN_ROOT は信じない: 旧版のプロセスでは旧版の場所を指したまま（中継経由で新しい版の本体が動くため）。
root="$(cd "$(dirname "$0")/../.." && pwd)"

# 対象リポ固有のフロー（#235）: docs/agents/ccw-dispatch.md の「## PR を開くフローに足す行」のスキル名も同じに扱う。
# 見出しが無い・読めないときは何も足さず、上の固定の一覧（FLOWS_THAT_OPEN_A_PR）だけで判定する。
if [[ "$FLOWS_THAT_OPEN_A_PR" != *" ${skill} "* ]]; then
  repo_top="$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null || true)"
  extra=""
  if [ -n "$repo_top" ]; then
    extra="$(bash "${root}/scripts/agent_doc.sh" "${repo_top}/docs/agents/ccw-dispatch.md" "PR を開くフローに足す行" 2>/dev/null)" || extra=""
  fi
  [ -n "$skill" ] && grep -Fxq -- "$skill" <<<"$extra" || exit 0
fi

section="${root}/skills/review-dialogue/child-tdd-seam.md"
dispatch="${root}/skills/review-dialogue/child-review-dispatch.md"
standards="${root}/skills/review-dialogue/standards.md"

msg=""
if [ "$skill" = "mattpocock-skills:tdd" ]; then
  msg="あなたは claude/issue-${issue} で mattpocock-skills:tdd を実行する、dispatch された修正側である。会話にオーナーはいない。"
  msg+="上流 tdd の「シームを書き出してユーザーと合意する」は、この指示で置き換える（上流の本文がこの後に読まれても同じ）。"
  msg+="AskUserQuestion を出さない。返事を待たない。"
  msg+="最初のテストを書く前に ${section} の「dispatch された tdd のシーム」を読み、その手順に従う。"
  msg+="Standards の基準文書 standards.md は ${standards} にある。"
fi

# 全フロー共通（#235・#231）: 最初の push の前に、対象リポの push 前コマンドを流させる。
msg+="${msg:+ }最初の push の前に、対象リポの docs/agents/review-dialogue.md の「## push 前に流すコマンド」を流す。"

# 保険（#74）: hooks.json への新しい登録は効くまでに時間がかかるので、既存の登録のこの本体からも、
# PR 作成後のレビュー dispatch を思い出させる。pr-review-dispatch 側で拾えたときと重複しても、
# 相手（レビュー側）の確認（counterpart）があるので 2 本は立たない。
# dispatch の文面と最低限の規則は pr_creation.render が正本（pr-review-dispatch と同じ）。python3 が無い・失敗したときは
# 黙らず stderr に出し、手順の場所だけを差し込む。
if dispatch_msg="$(cd "$root/scripts" && python3 -m pr_creation render --plugin-root "$root" --issue "$issue")"; then
  msg+="${msg:+ }${dispatch_msg}"
else
  echo "tdd-seam-policy: dispatch の文面を作れませんでした。PR を作ったら、${dispatch} の「PR 作成後の自動レビュー dispatch」を読んで実行してください。" >&2
  msg+="${msg:+ }dispatch の手順は ${dispatch} の「PR 作成後の自動レビュー dispatch」（対象 issue: #${issue}）。"
fi

jq -n --arg ctx "$msg" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}}'
