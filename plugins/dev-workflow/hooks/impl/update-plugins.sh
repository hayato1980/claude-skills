#!/bin/bash
#
# SessionStart hook: 共有プラグイン自身を最新にし、このプロセスが古い版を読んでいれば知らせる。あわせて、
# docs/agents/ccw-dispatch.md があるリポでは、作業の依頼を子セッションへ dispatch する規則を差し込む（#269。fail-soft）。
#
# クラウド環境の Setup script の結果はキャッシュされるので、セッションは古い版で起動しうる（#234）。
# 起動時に `marketplace update` → `plugin update` を走らせ、終わるのを待ってから、このプロセスが
# 読み込んだ版（CLAUDE_PLUGIN_ROOT）と installed_plugins.json の installPath を比べる。違えば、
# 新しい版の置き場所を SessionStart の additionalContext で渡す。
#
# - 更新だけを行う。`marketplace add` / `install` はしない（入っているから hook が動いている）。
# - 更新対象は、対象リポの docs/agents/plugin-update.md の見出し `## 更新するプラグイン` の下の
#   箇条書き（`- \`プラグイン名@マーケットプレイス名\``）。この一覧は**既定に足される**:
#   このプラグイン自身（dev-workflow@hayato）は常に更新し、一覧に書かれていてもいなくても同じ。
# - 更新は hooks.json の matcher `startup`（新しい claude プロセスの開始時）だけ。matcher `compact` では
#   更新せず、比べて知らせ直すだけにする（起動時の通知は compact で文脈から消えうるため）。
# - 同じコンテナで同時に走る分（並行セッション）は flock で 1 本にする。ロックを取れなかった側は
#   自分では更新せず、相手の更新が終わるのを待ち時間の内側で待つ（待てなければ待ちきれない扱い）。
# - 更新は setsid で切り離して走らせ、終わるのを DEV_WORKFLOW_PLUGIN_UPDATE_WAIT 秒まで待つ。
#   setsid が無ければ起動しない。
# - hook の時点で版を決めてしまったプロセス（#234 の CCW の親）は、更新してもスキルの base directory が
#   古い版のまま。`claude -p` は hook を待ってから版を決めるので、待つだけで新しい版になる。
#   そのため通知は「base directory が新しい版でなければ」という条件付きの文言にしてある。
# - 待ちきれなければ、版の食い違いは知らせない（更新は背景で続き、次のプロセスから効く）。dispatch の規則は出す。待ちきれなかった回の
#   完了印（DEV_WORKFLOW_PLUGIN_UPDATE_DONE の空ファイル）は ${TMPDIR:-/tmp} に残る。
# - どこで失敗しても exit 0。プラグインが古くてもセッションは動くべきため。
#
# 環境変数:
#   DEV_WORKFLOW_SKIP_PLUGIN_UPDATE=1     更新と版の食い違いの通知を止める（利用側が更新を止めたいとき）。dispatch の規則は出す
#   DEV_WORKFLOW_PLUGIN_UPDATE_LOG        ログ（既定 /tmp/dev-workflow-plugin-update.log。追記）
#   DEV_WORKFLOW_PLUGIN_UPDATE_LOCK       ロックファイル（既定 /tmp/dev-workflow-plugin-update.lock）
#   DEV_WORKFLOW_PLUGIN_UPDATE_WAIT       更新を待つ秒数（既定 30。0 で待たない）
# 引数 --run: 背景に出さず、この場で実行する（背景起動の中身。テストも使う）
set -u

SELF_PLUGIN="dev-workflow@hayato"
LOG_FILE="${DEV_WORKFLOW_PLUGIN_UPDATE_LOG:-/tmp/dev-workflow-plugin-update.log}"
LOCK_FILE="${DEV_WORKFLOW_PLUGIN_UPDATE_LOCK:-/tmp/dev-workflow-plugin-update.lock}"

# 更新対象を 1 行 1 件で標準出力に出す。自身が先頭、続いて設定の一覧（重複は除く）。
# 設定の読み取り（見出し・フェンス・箇条書き）は scripts/agent_doc.py が持つ。読めない（python3 が無い等）ときは
# 設定が無いときと同じに倒し、自分自身だけを出す。`プラグイン名@マーケットプレイス名` の形でない箇条書きは対象にしない。
list_plugins() {
  local config="${CLAUDE_PROJECT_DIR:-$PWD}/docs/agents/plugin-update.md" reader values seen=" " plugin
  reader="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")/../../scripts" 2>/dev/null && pwd)/agent_doc.py"
  printf '%s\n' "${SELF_PLUGIN}"
  [ -f "${config}" ] || return 0
  # shellcheck disable=SC2016 # 正規表現のバッククォートで、展開しない
  values="$(python3 "${reader}" read "${config}" "更新するプラグイン" 2>/dev/null | grep -E '^[^`@ ]+@[^`@ ]+$' || true)"
  seen="${seen}${SELF_PLUGIN} "
  while IFS= read -r plugin; do
    [ -n "${plugin}" ] || continue
    case "${seen}" in *" ${plugin} "*) continue ;; esac
    seen="${seen}${plugin} "
    printf '%s\n' "${plugin}"
  done <<<"${values}"
}

run_update() {
  command -v claude >/dev/null 2>&1 || return 0

  # 同じコンテナで 2 本同時に走らせない（~/.claude/plugins を同時に書き換えないため）。
  # flock が無い環境ではロックせずに続行する。
  if command -v flock >/dev/null 2>&1; then
    exec 9>"${LOCK_FILE}" || return 0
    if ! flock -n 9; then
      # 相手の更新が終わるまで待つ（自分では更新しない）。待てなければ 1（完了印を書かせない）:
      # 書くと待っている側が「更新が終わった」と取り違え、古い installPath と比べて何も知らせない。
      echo "plugin-update: 別の更新が実行中のため、その終わりを待つ" >&2
      flock -w "${DEV_WORKFLOW_PLUGIN_UPDATE_WAIT:-30}" 9 || return 1
      return 0
    fi
  fi

  local plugins plugin marketplace seen=" "
  plugins="$(list_plugins)"

  # 先に marketplace を重複なく全部更新し、そのあとプラグインを更新する。
  # fd 9（ロック）は claude に引き継がない: 孫プロセスが残ってもロックを握り続けないため。
  while IFS= read -r plugin; do
    marketplace="${plugin#*@}"
    case "${seen}" in *" ${marketplace} "*) continue ;; esac
    seen="${seen}${marketplace} "
    claude plugin marketplace update "${marketplace}" 9>&- \
      || echo "WARNING: ${marketplace} の marketplace update に失敗（キャッシュのまま続行）" >&2
  done <<<"${plugins}"
  while IFS= read -r plugin; do
    claude plugin update "${plugin}" 9>&- \
      || echo "WARNING: ${plugin} の update に失敗（導入済みの版のまま）" >&2
  done <<<"${plugins}"
  return 0
}

# 更新の終わり（完了印 $1 ができる）を最大 $2 秒待つ。終わっていれば 0。
wait_update() {
  local done_file="$1" limit="$2" waited=0
  while [ ! -e "${done_file}" ]; do
    [ "${waited}" -ge "$((limit * 10))" ] && return 1
    sleep 0.1
    waited=$((waited + 1))
  done
  return 0
}

# このプロセスが読み込んだ版と installPath が違えば、新しい版を読むよう知らせる文を出す（違わなければ何も出さない）。
# installPath の引き方は中継の正本 scripts/relays/resolve.bash（`jq-filter`）と同じ。この写しは生成の対象外なので、
# 一致は tests/test_update_plugins_hook.py が中継を通して実行して確かめる。
stale_notice() {
  local loaded="${CLAUDE_PLUGIN_ROOT:-}" installed root
  [ -n "${loaded}" ] || return 0
  command -v jq >/dev/null 2>&1 || return 0
  installed="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/plugins/installed_plugins.json"
  [ -f "${installed}" ] || return 0
  root="$(jq -r --arg key "${SELF_PLUGIN}" --arg proj "${CLAUDE_PROJECT_DIR:-$PWD}" '
    (.plugins[$key] // [])
    | ( map(select(.projectPath == $proj)) + map(select(.scope == "user")) + . )
    | .[0].installPath // empty
  ' "${installed}" 2>/dev/null)"
  loaded="${loaded%/}"
  root="${root%/}"
  [ -n "${root}" ] && [ "${root}" != "${loaded}" ] && [ -d "${root}/skills" ] || return 0
  local msg
  msg="dev-workflow の版の食い違い: このセッションは dev-workflow の古い版（${loaded}）で起動し、"
  msg+="起動直後の更新で新しい版（${root}）が入った。このセッションのあいだ、dev-workflow のスキル（dev-workflow:<名前>）を"
  msg+="発動して Skill ツールが示す base directory が ${root}/skills/<名前> でなければ、代わりに ${root}/skills/<名前>/ を"
  msg+="base directory とし、その SKILL.md を読み直して従う（参照ファイルも、スクリプトに渡す --plugin-root もこの base directory から決める）。"
  msg+="古い版の本文が先に読み込まれていても、新しい版の本文を正とする。"
  printf '%s' "${msg}"
}

# docs/agents/ccw-dispatch.md があるリポだけ、作業の依頼を子セッションへ dispatch する規則を指し示す（#269）。
# 本文は create-ccw-session/SKILL.md の「親の入口」。ここは短い指し示しにして、毎回の文脈を重くしない。
# 線引きの正は SKILL.md の表で、この文はその要約（オーナー承認済みの文のまま）。
dispatch_rule() {
  [ -f "${CLAUDE_PROJECT_DIR:-$PWD}/docs/agents/ccw-dispatch.md" ] || return 0
  printf '%s' "このリポは作業を子セッションへ dispatch する運用です（docs/agents/ccw-dispatch.md）。ファイル（コード・文書・設定）を変える依頼は、自分で始めず、create-ccw-session スキルの「親の入口」に従う（issue を確かめ、無ければ起票 → フロー案 → オーナー承認 → dispatch）。質問・調査・issue やラベルの操作、オーナーが「ここでやって」と言った作業は、そのままやってよい。最初の依頼が「issue #N / PR #N に取り組む。Skill ツールで〜を発動する」なら、あなたは dispatch された子なので、この規則には従わない。"
}

# dispatch の規則と、版の食い違いの通知（$1 が "stale" のときだけ）を 1 つの additionalContext にまとめて出す。
# SessionStart の出力は JSON 1 つでなければならないので、出口はここ 1 か所にする。
emit_context() {
  local parts=() text
  text="$(dispatch_rule)"
  [ -n "${text}" ] && parts+=("${text}")
  if [ "${1:-}" = "stale" ]; then
    text="$(stale_notice)"
    [ -n "${text}" ] && parts+=("${text}")
  fi
  [ "${#parts[@]}" -gt 0 ] || return 0
  command -v jq >/dev/null 2>&1 || return 0
  local joined="" part
  for part in "${parts[@]}"; do
    joined+="${joined:+$'\n\n'}${part}"
  done
  jq -n --arg ctx "${joined}" '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $ctx}}'
}

[ "${DEV_WORKFLOW_SKIP_PLUGIN_UPDATE:-0}" = "1" ] && { emit_context; exit 0; }
command -v claude >/dev/null 2>&1 || { emit_context; exit 0; }

if [ "${1:-}" = "--run" ]; then
  # 終わったら、待っている側（下の wait_update）へ知らせる。相手の更新を待ちきれなかったときは知らせない。
  if run_update && [ -n "${DEV_WORKFLOW_PLUGIN_UPDATE_DONE:-}" ]; then
    : >"${DEV_WORKFLOW_PLUGIN_UPDATE_DONE}"
  fi
  exit 0
fi

# compact では更新せず、知らせ直すだけ（hook の stdin の `source` で見分ける）。
hook_source=""
if command -v jq >/dev/null 2>&1; then
  hook_source="$(jq -r '.source // empty' 2>/dev/null)" || hook_source=""
fi
if [ "${hook_source}" = "compact" ]; then
  emit_context stale
  exit 0
fi

# 切り離して背景に出し、終わるのを待つ。
if command -v setsid >/dev/null 2>&1; then
  done_file="$(mktemp -u "${TMPDIR:-/tmp}/dev-workflow-plugin-update.done.XXXXXX")"
  DEV_WORKFLOW_PLUGIN_UPDATE_DONE="${done_file}" setsid bash "$0" --run </dev/null >>"${LOG_FILE}" 2>&1 &
  echo "plugin-update: プラグイン更新を背景で起動 (log: ${LOG_FILE})" >&2
  if wait_update "${done_file}" "${DEV_WORKFLOW_PLUGIN_UPDATE_WAIT:-30}"; then
    rm -f "${done_file}"
    emit_context stale
  else
    echo "plugin-update: 待ちきれなかったため、更新は背景で続ける（次の claude プロセスから効く）" >&2
    emit_context
  fi
else
  echo "WARNING: setsid が無いため、プラグイン更新を起動しません（セッションは続行）。" >&2
  emit_context
fi
exit 0
