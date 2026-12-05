#!/usr/bin/env bash
# 共有プラグイン dev-workflow の session_closeout.sh への中継。
#
# 本体のロジックはプラグイン側にある。このファイルは各リポの scripts/ci/session_closeout.sh に
# そのまま置く。許可ルール `Bash(scripts/ci/session_closeout.sh*)` が固定のパスを指す必要が
# あるため、中継を残している（先頭に bash を付けると auto mode で許可ルールが無効になる）。
#
# プラグイン本体の場所は、先頭に `--plugin-root <dir>` があればその版（スキルが読み込まれた版と同じものを呼ぶため）、
# 無ければ ~/.claude/plugins/installed_plugins.json から探す。<dir> は
# ${CLAUDE_CONFIG_DIR:-~/.claude}/plugins/cache/<マーケット>/dev-workflow/<版> でなければ止める。
# 使い方: scripts/ci/session_closeout.sh [--plugin-root <dir>] [counterpart|events|gate|self-archive] <保存ファイル>... [...]  （先頭の語が無ければ締めの判定）
#       scripts/ci/session_closeout.sh pull --tool <list_sessions|get_session|list_triggers> [--last N] --out <dir>  （引数は語ごとに --help）
set -euo pipefail

readonly PLUGIN_KEY="dev-workflow@hayato"
REPO_ROOT="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
readonly REPO_ROOT
readonly INSTALLED_JSON="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/plugins/installed_plugins.json"

readonly CACHE_DIR="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/plugins/cache"

# --plugin-root は先頭だけで受ける（本体の引数と取り違えない）。
requested_root=""
if [ "${1:-}" = "--plugin-root" ]; then
  if [ $# -lt 2 ] || [ -z "$2" ]; then
    echo "--plugin-root にはプラグインの根のディレクトリが要ります。" >&2
    exit 1
  fi
  requested_root="$2"
  shift 2
fi

if [ -n "$requested_root" ]; then
  resolved_root="$(CDPATH='' \command cd -- "$requested_root" 2>/dev/null && pwd -P)" || resolved_root=""
  resolved_cache="$(CDPATH='' \command cd -- "$CACHE_DIR" 2>/dev/null && pwd -P)" || resolved_cache=""
  # 実体のパスで比べる（`..` やシンボリックリンクでキャッシュの外へ抜けさせない）。
  # キャッシュからの相対が <マーケット>/dev-workflow/<版> のちょうど 3 要素のときだけ通す（`case` の `*` は `/` をまたぐので使わない）。
  is_cache_version=0
  case "$resolved_root" in
    "${resolved_cache}"/*)
      IFS=/ read -r market plugin version extra <<<"${resolved_root#"${resolved_cache}"/}"
      if [ -n "$market" ] && [ "$plugin" = "dev-workflow" ] && [ -n "$version" ] && [ -z "$extra" ]; then
        is_cache_version=1
      fi
      ;;
  esac
  if [ -z "$resolved_cache" ] || [ "$is_cache_version" -ne 1 ] || [ ! -x "${resolved_root}/scripts/session_closeout.sh" ]; then
    echo "--plugin-root '${requested_root}' は ${CACHE_DIR}/<マーケット>/dev-workflow/<版> の下の dev-workflow ではありません。任意の場所のスクリプトは実行しません。" >&2
    exit 1
  fi
  SESSION_CLOSEOUT_REPO_ROOT="$REPO_ROOT" exec "${resolved_root}/scripts/session_closeout.sh" "$@"
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "jq が見つかりません。プラグインの場所を解決できないため中断します。" >&2
  exit 1
fi
if [ ! -f "$INSTALLED_JSON" ]; then
  echo "${INSTALLED_JSON} がありません。プラグイン ${PLUGIN_KEY} が入っていません。" >&2
  echo "導入: claude plugin marketplace add hayato1980/claude-skills && claude plugin install ${PLUGIN_KEY}" >&2
  exit 1
fi

# このリポ向けの導入（project スコープ）を優先し、無ければ user スコープ、それも無ければ先頭。
plugin_root="$(jq -r --arg key "$PLUGIN_KEY" --arg root "$REPO_ROOT" '
  (.plugins[$key] // [])
  | ( map(select(.projectPath == $root)) + map(select(.scope == "user")) + . )
  | .[0].installPath // empty
' "$INSTALLED_JSON")"

if [ -z "$plugin_root" ] || [ ! -x "${plugin_root}/scripts/session_closeout.sh" ]; then
  echo "プラグイン ${PLUGIN_KEY} の session_closeout.sh が見つかりません（installPath: '${plugin_root}'）。" >&2
  echo "導入・更新: claude plugin marketplace update hayato && claude plugin install ${PLUGIN_KEY}" >&2
  exit 1
fi

SESSION_CLOSEOUT_REPO_ROOT="$REPO_ROOT" exec "${plugin_root}/scripts/session_closeout.sh" "$@"
