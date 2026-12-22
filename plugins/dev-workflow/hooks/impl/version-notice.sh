#!/bin/bash
#
# このプロセスが読み込んだ dev-workflow の版（CLAUDE_PLUGIN_ROOT）と installed_plugins.json の installPath を
# 比べ、違えば新しい版を読むよう知らせる（判断 0020）。hooks.json には登録せず、hook の本体が呼ぶ。
#
#   startup <セッション ID>   update-plugins.sh（SessionStart の startup）が呼ぶ。知らせる文を標準出力へ（知らせなければ何も出さない）
#   compact   同じく compact が呼ぶ
#   skill     tdd-seam-policy.sh（PostToolUse の Skill）が dev-workflow:* の発動で呼ぶ。stdin は hook の入力
set -u

SELF_PLUGIN="dev-workflow@hayato"

# installPath（版の置き場所）。引けなければ何も出さない。
# 引き方は中継の正本 scripts/relays/resolve.bash（`jq-filter`）と同じ。この写しは生成の対象外なので、
# 一致は tests/test_update_plugins_hook.py が中継を通して実行して確かめる。
installed_root() {
  local installed root
  command -v jq >/dev/null 2>&1 || return 0
  installed="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/plugins/installed_plugins.json"
  [ -f "${installed}" ] || return 0
  root="$(jq -r --arg key "${SELF_PLUGIN}" --arg proj "${CLAUDE_PROJECT_DIR:-$PWD}" '
    (.plugins[$key] // [])
    | ( map(select(.projectPath == $proj)) + map(select(.scope == "user")) + . )
    | .[0].installPath // empty
  ' "${installed}" 2>/dev/null)"
  root="${root%/}"
  [ -n "${root}" ] && [ -d "${root}/skills" ] || return 0
  printf '%s' "${root}"
}

# 版 $2 を正とするよう言う文。$1 は読み込んだ版。$3 は前に知らせた版（無ければ空）で、あればそれを無効と言う。
notice_text() {
  local loaded="$1" root="$2" told="$3" msg
  msg="dev-workflow の版の食い違い: "
  if [ -n "${told}" ]; then
    msg+="前に正とした版（${told}）は無効で、今回の版（${root}）を正とする。"
  else
    msg+="このセッションは dev-workflow の古い版（${loaded}）で起動し、起動直後の更新で新しい版（${root}）が入った。"
  fi
  msg+="このセッションのあいだ、dev-workflow のスキル（dev-workflow:<名前>）を"
  msg+="発動して Skill ツールが示す base directory が ${root}/skills/<名前> でなければ、代わりに ${root}/skills/<名前>/ を"
  msg+="base directory とし、その SKILL.md を読み直して従う（参照ファイルも、スクリプトに渡す --plugin-root もこの base directory から決める）。"
  msg+="古い版の本文が先に読み込まれていても、新しい版の本文を正とする。"
  printf '%s' "${msg}"
}

# このセッションに最後に知らせた版を置くファイル。セッションが分からなければ何も出さない（記録しない）。
state_file() {
  [[ "$1" =~ ^[A-Za-z0-9_-]+$ ]] || return 0
  printf '%s' "${TMPDIR:-/tmp}/dev-workflow-version-notice.$1"
}

# 知らせるべき版があれば、その文を標準出力へ。$1 は前に知らせた版（無ければ空）、$2 は知らせた版を書くファイル（空なら書かない）。
# 前に知らせた版があれば、installPath がそれと違うときに知らせる（読み込んだ版が installPath に追いついていても）。
# 無ければ、installPath が読み込んだ版と違うときに知らせる。
stale_notice() {
  local told="$1" record="$2" loaded="${CLAUDE_PLUGIN_ROOT:-}" root
  loaded="${loaded%/}"
  [ -n "${loaded}" ] || return 0
  root="$(installed_root)"
  [ -n "${root}" ] && [ "${root}" != "${told:-${loaded}}" ] || return 0
  notice_text "${loaded}" "${root}" "${told}"
  [ -z "${record}" ] || printf '%s' "${root}" >"${record}"
}

case "${1:-}" in
  startup)
    stale_notice "" "$(state_file "${2:-}")"
    ;;
  compact)
    # compact の知らせ直しは 1 回に縛られず、知らせた版にも数えない。
    stale_notice "" ""
    ;;
  skill)
    [ "${DEV_WORKFLOW_SKIP_PLUGIN_UPDATE:-0}" != "1" ] || exit 0
    state="$(state_file "$(jq -r '.session_id? // empty' 2>/dev/null)")"
    told=""
    [ -n "${state}" ] && [ -f "${state}" ] && told="$(cat "${state}")"
    text="$(stale_notice "${told}" "${state}")"
    # 比べたあとで更新を背景で走らせる（待たない）。新しい版が入れば、次の発動で知らせる。
    bash "$(dirname "${BASH_SOURCE[0]}")/update-plugins.sh" --detach
    [ -n "${text}" ] || exit 0
    jq -n --arg ctx "${text}" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}}'
    ;;
esac
