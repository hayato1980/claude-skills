#@@ plugin-key
dev-workflow@hayato
#@@ installed-json-path
${CLAUDE_CONFIG_DIR:-${HOME}/.claude}/plugins/installed_plugins.json
#@@ jq-filter
  (.plugins[$key] // [])
  | ( map(select(.projectPath == $@@PROJ_VAR@@)) + map(select(.scope == "user")) + . )
  | .[0].installPath // empty
#@@ plugin-root-opt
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
  if [ -z "$resolved_cache" ] || [ "$is_cache_version" -ne 1 ] || [ ! -x "${resolved_root}/scripts/@@SCRIPT@@" ]; then
    echo "--plugin-root '${requested_root}' は ${CACHE_DIR}/<マーケット>/dev-workflow/<版> の下の dev-workflow ではありません。任意の場所のスクリプトは実行しません。" >&2
    exit 1
  fi
  @@REPO_ROOT_ENV@@="$REPO_ROOT" exec "${resolved_root}/scripts/@@SCRIPT@@" "$@"
fi

