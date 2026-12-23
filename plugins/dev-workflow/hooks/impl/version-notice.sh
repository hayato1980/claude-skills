#!/bin/bash
#
# このプロセスが読み込んだ dev-workflow の版（CLAUDE_PLUGIN_ROOT）と installed_plugins.json の installPath を
# 比べ、後に取り込まれた版を読むよう知らせる。前後が分からなければ、違うことだけを知らせる（判断 0020）。
# hooks.json には登録せず、hook の本体が呼ぶ。
#
#   startup <セッション ID>   update-plugins.sh（SessionStart の startup）が呼ぶ。知らせる文を標準出力へ（知らせなければ何も出さない）
#   compact <セッション ID>   同じく compact が呼ぶ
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

# 版の置き場所 $1 が $2 より後に取り込まれていれば newer、前なら older。時刻が同じか片方が無ければ unknown。
# 取り込んだ時刻は `skills` の更新時刻（取り込んだあとは書き換わらない）。
import_order() {
  local a="$1/skills" b="$2/skills"
  if [ ! -d "${a}" ] || [ ! -d "${b}" ]; then
    printf unknown
  elif [ "${a}" -nt "${b}" ]; then
    printf newer
  elif [ "${a}" -ot "${b}" ]; then
    printf older
  else
    printf unknown
  fi
}

# 前後が分からないときの文。どちらを正とするかは言わない。
differ_text() {
  printf 'dev-workflow の版の食い違い: このセッションが読み込んだ版（%s）と installed_plugins.json の版（%s）が違う。' "$1" "$2"
  printf 'どちらが新しいかは分からないので、正とする版は変えない。'
}

# 知らせるべき版があれば、その文を標準出力へ。$1 は前に知らせた版（無ければ空）、$2 は知らせた版を書くファイル（空なら書かない）。
# このセッションがいま正としているのは、前に知らせた版（無ければ読み込んだ版）。installPath の版と読み込んだ版の
# うち後に取り込まれたほうが、それより後（前に知らせた版の置き場所が消えていて比べられないときを含む）なら知らせる。
# installPath の版に `.orphaned_at`（別の版に置き換えた印）があれば、その版は正とする候補から外す。
stale_notice() {
  local told="$1" record="$2" loaded="${CLAUDE_PLUGIN_ROOT:-}" root order current target
  loaded="${loaded%/}"
  [ -n "${loaded}" ] || return 0
  root="$(installed_root)"
  [ -n "${root}" ] || return 0
  current="${told:-${loaded}}"
  target="${root}"
  if [ -e "${root}/.orphaned_at" ]; then
    target="${loaded}"
  elif [ "${root}" != "${loaded}" ]; then
    order="$(import_order "${root}" "${loaded}")"
    if [ "${order}" = "older" ]; then
      target="${loaded}"
    elif [ "${order}" = "unknown" ]; then
      # installPath の版がいま正としている版なら、何も言わない。
      [ "${root}" != "${current}" ] || return 0
      # 正とした版には数えない。同じ版の「分からない」を繰り返さないために、別のファイルに控える。
      [ -z "${record}" ] || [ "$(cat "${record}.unknown" 2>/dev/null)" != "${root}" ] || return 0
      differ_text "${loaded}" "${root}"
      [ -z "${record}" ] || printf '%s' "${root}" >"${record}.unknown"
      return 0
    fi
  fi
  [ "${target}" != "${current}" ] && [ "$(import_order "${target}" "${current}")" != "older" ] || return 0
  notice_text "${loaded}" "${target}" "${told}"
  [ -z "${record}" ] || printf '%s' "${target}" >"${record}"
}

# compact で消えた知らせを戻す。$1 は前に知らせた版（無ければ空）。記録はしない。
# 前に知らせた版が読み込んだ版より後で、installPath の版がそれより後でなければ、前に知らせた版を知らせ直す。
compact_notice() {
  local told="$1" loaded="${CLAUDE_PLUGIN_ROOT:-}" root
  loaded="${loaded%/}"
  if [ -n "${loaded}" ] && [ -n "${told}" ] && [ "$(import_order "${told}" "${loaded}")" = "newer" ]; then
    root="$(installed_root)"
    if [ -z "${root}" ] || [ -e "${root}/.orphaned_at" ] || [ "$(import_order "${root}" "${told}")" != "newer" ]; then
      notice_text "${loaded}" "${told}" ""
      return 0
    fi
  fi
  stale_notice "" ""
}

# 状態ファイル $1 に控えた、前に知らせた版（無ければ何も出さない）。
told_version() {
  [ -z "$1" ] || [ ! -f "$1" ] || cat "$1"
}

case "${1:-}" in
  startup)
    stale_notice "" "$(state_file "${2:-}")"
    ;;
  compact)
    # compact の知らせ直しは 1 回に縛られず、知らせた版にも数えない。
    compact_notice "$(told_version "$(state_file "${2:-}")")"
    ;;
  skill)
    [ "${DEV_WORKFLOW_SKIP_PLUGIN_UPDATE:-0}" != "1" ] || exit 0
    state="$(state_file "$(jq -r '.session_id? // empty' 2>/dev/null)")"
    text="$(stale_notice "$(told_version "${state}")" "${state}")"
    # 比べたあとで更新を背景で走らせる（待たない）。新しい版が入れば、次の発動で知らせる。
    bash "$(dirname "${BASH_SOURCE[0]}")/update-plugins.sh" --detach
    [ -n "${text}" ] || exit 0
    jq -n --arg ctx "${text}" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $ctx}}'
    ;;
esac
