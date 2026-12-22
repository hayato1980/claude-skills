#!/usr/bin/env bash
# PR ready化 → CI 完了待ち → 判定 → （成功時のみ）マージ。
#
# 判定ロジックは同じディレクトリの judge_gate_checks.sh に切り出してある。本スクリプトは GitHub
# REST/GraphQL API を実際に呼ぶグルーコードで、READY_MERGE_GH_API で偽 API（tests/fake_github.py）に
# 向けて pytest で検査する（stdout の最後の `result:` 行・終了コード・PUT merge の回数）。
# 設定の読み取りは agent_doc.sh（pytest 済み）。
#
# CI で止めるジョブ名は、対象リポの docs/agents/pr-merge-gate.md（見出し
# 「## CI で止めるジョブ」）から agent_doc.sh で読む。
#
# 認証は環境の GH_TOKEN（無ければ GITHUB_TOKEN）を使う。gh CLI には依存しない
# （マージゲートは API を直接叩く → docs/decisions/0004-merge-gate-calls-the-github-api-directly.md）。
#
# 対象リポ: 環境変数 READY_MERGE_REPO_ROOT、無ければカレントの git 作業ツリー。
# 各リポの scripts/ci/ready_wait_merge.sh（中継）が READY_MERGE_REPO_ROOT を渡す。
#
# 使い方: ready_wait_merge.sh [--no-merge] [--skip-local-gate "<理由>"] [PR番号]（下の USAGE と同じ）
#   --no-merge: ready 化して CI を見届け、green でもマージせずに終了コード 0 で止める
#   （review-dialogue の 7-2a = needs-owner-merge の PR 用。マージはオーナーが行う）。
#   PR番号 省略時は現在の git ブランチに対応する open PR を自動解決する。
set -euo pipefail

# 結果の語彙。stdout の最終行に `result: <語>` を 1 行出し、呼び出し側（runbook・SKILL）はそこで分岐する。
# 語と終了コードの一覧は同じディレクトリの ready_wait_merge.words が正本（CI が runbook 7-2c の表と突き合わせる）。
# 人向けの日本語の文言はそのまま残すが、分岐の契約ではない。
# `set -e` で落ちた経路は RESULT が空のまま終わるので internal-error になる。
#
# 時間の設定（テスト用。環境変数で変える）: READY_MERGE_POLL_INTERVAL（CI の確認間隔、既定 30 秒）・
# READY_MERGE_TIMEOUT（CI 完了待ちの上限、既定 2400 秒）・
# READY_MERGE_PRECHECK_DELAY（既に ready の PR で CI run が見つからなかったとき、確かめ直すまでの待ち、既定 30 秒）。
RESULT=""
tmp_dir=""
# 語の行（ready_wait_merge.words: `<語> <終了コード> <do|judge> <次にやること>`）を引き、WORD_CODE（終了コード）と WORD_LINE（`<do|judge> <次にやること>`）に入れる。
# 引数の解釈より前に落ちる経路でも引けるよう、自分の隣を直に読む。行が無い・一覧が読めないときは WORD_CODE が空で、WORD_LINE は `judge` で人に知らせる。
lookup_word() {
  local words_file w code kind text
  WORD_CODE=""
  WORD_LINE=""
  words_file="$(dirname "${BASH_SOURCE[0]}")/ready_wait_merge.words"
  while read -r w code kind text; do
    if [ "$w" = "$1" ]; then
      WORD_CODE="$code"
      WORD_LINE="${kind} ${text}"
      break
    fi
  done < <(grep -v '^#' "$words_file" 2>/dev/null || true)
  : "${WORD_LINE:=judge 次にやることの一覧（ready_wait_merge.words）から「$1」の行を読めませんでした。PR 本体に [レビュー] で書き、ready-for-human を付けて人へ渡す}"
}
# 終了コードは語の行の第 2 列が決める。ただし落ちた経路（rc≠0、または語が未設定）で語の終了コードが 0 のときは 1 にする（成功を名乗らない）。
# 行を引けないときは、落ちたなら 1、そうでなければ 0。
finish() {
  local rc=$? failed=0 code
  trap - EXIT
  [ -z "$tmp_dir" ] || rm -rf "$tmp_dir"
  [ "$rc" -eq 0 ] || failed=1
  [ -n "$RESULT" ] || { RESULT="internal-error"; failed=1; }
  lookup_word "$RESULT"
  echo "$WORD_LINE"
  echo "result: ${RESULT}"
  code="${WORD_CODE:-$failed}"
  [ "$code" -ne 0 ] || code="$failed"
  exit "$code"
}
trap finish EXIT

# 失敗して終える。$1: 結果の語、$2 以降: 人向けの文言（見出し、補足の順に 1 引数 1 行で標準エラーへ）。終了コードは finish が語の行（ready_wait_merge.words）の第 2 列から決める。
# コマンド置換の中で呼ぶと RESULT が親に届かず internal-error になる。親のシェルで呼ぶこと。
die() {
  RESULT="$1"
  shift
  [ $# -eq 0 ] || printf '%s\n' "$@" >&2
  exit 1
}

# ---- 引数の解釈 ----
readonly USAGE='ready_wait_merge.sh [--no-merge] [--skip-local-gate "<理由>"] [PR番号]'

# 形: ready_wait_merge.sh [--skip-local-gate "<理由>"] [PR番号]（順不同）。
# 抜け道なので、理由なしは API を 1 つも呼ぶ前に拒否する（直後が無い・空・空白だけ・`--` 始まり）。
PR_NUMBER=""
SKIP_LOCAL_GATE_REASON=""
NO_MERGE=false
while [ $# -gt 0 ]; do
  case "$1" in
    --no-merge)
      NO_MERGE=true
      shift
      ;;
    --skip-local-gate)
      if [ $# -lt 2 ] || [ -z "${2//[[:space:]]/}" ] || [[ "$2" == --* ]]; then
        die usage-error "--skip-local-gate には理由が必須です（例: --skip-local-gate \"別 PR で検査済み\"）。理由なしでは手元ゲートを省略できません。"
      fi
      SKIP_LOCAL_GATE_REASON="$2"
      shift 2
      ;;
    --plugin-root)
      die stale-relay "リポの scripts/ci/ready_wait_merge.sh（中継）が古く、--plugin-root を本体へそのまま渡しています。" \
        "plugins/dev-workflow/templates/ready_wait_merge.sh で置き換えてください。"
      ;;
    -*)
      die usage-error "未知のオプションです: '$1'（使い方: ${USAGE}）"
      ;;
    *)
      if [ -n "$PR_NUMBER" ]; then
        die usage-error "PR番号は 1 つだけ指定してください: '${PR_NUMBER}' '$1'"
      fi
      PR_NUMBER="$1"
      shift
      ;;
  esac
done
readonly SKIP_LOCAL_GATE_REASON NO_MERGE
if [ -n "$PR_NUMBER" ] && ! [[ "$PR_NUMBER" =~ ^[0-9]+$ ]]; then
  die usage-error "PR番号は数字で指定してください: '${PR_NUMBER}'"
fi

# `cd` は `CDPATH` の export や関数/エイリアス上書きで解決先を印字したり別所へ飛んだりする。
# 隣のスクリプトを確実に指すため、この形で解決する。
SCRIPT_DIR="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
readonly JUDGE_SCRIPT="${SCRIPT_DIR}/judge_gate_checks.sh"
readonly AGENT_DOC_SCRIPT="${SCRIPT_DIR}/agent_doc.sh"

if [ -n "${READY_MERGE_REPO_ROOT:-}" ]; then
  REPO_ROOT="$READY_MERGE_REPO_ROOT"
else
  REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
fi
if [ -z "$REPO_ROOT" ] || [ ! -d "$REPO_ROOT" ]; then
  die config-error "対象リポジトリを解決できません（git 作業ツリーの中で実行するか、READY_MERGE_REPO_ROOT を指定してください）"
fi
readonly REPO_ROOT

# CI で止めるジョブ（空・見出し無しは agent_doc.sh が非ゼロで止める = fail-closed）。
# 1 行 1 ジョブの改行区切りのまま渡す（`test (3.13)` のように空白を含む名前があるため）。
GATE_BLOCKING_JOBS="$(bash "$AGENT_DOC_SCRIPT" "${REPO_ROOT}/docs/agents/pr-merge-gate.md" "CI で止めるジョブ")" ||
  die config-error "CI で止めるジョブの設定を読めません（docs/agents/pr-merge-gate.md）"
export GATE_BLOCKING_JOBS

# 待ち時間。テストが短くするための口（時計そのものは差し替えない）。非負の整数でなければ config-error。
_seconds_setting() {
  local variable="$1" env_name="$2" default="$3" value
  value="${!env_name-$default}"
  [[ "$value" =~ ^[0-9]+$ ]] || die config-error "${env_name} は非負の整数で指定してください: '${value}'"
  printf -v "$variable" '%s' "$value"
}
_seconds_setting POLL_INTERVAL_SECONDS READY_MERGE_POLL_INTERVAL 30
_seconds_setting TIMEOUT_SECONDS READY_MERGE_TIMEOUT 2400
_seconds_setting PRECHECK_DELAY_SECONDS READY_MERGE_PRECHECK_DELAY 30
readonly POLL_INTERVAL_SECONDS TIMEOUT_SECONDS PRECHECK_DELAY_SECONDS

# 向き先は READY_MERGE_GH_API で差し替えられる（未設定なら本物の GitHub）。テストが手元の偽 API
# サーバへ向けて、ready 化・マージ・コメントが呼ばれたかを検査するための口。
readonly GH_API="${READY_MERGE_GH_API:-https://api.github.com}"
readonly GH_GRAPHQL_API="${GH_API}/graphql"
# トークンを付けて送るので、向き先は本物の GitHub と loopback に限る（差し替え口が外へ送る道にならないように）。
# ポートは数字だけ（`http://127.0.0.1:80@evil.example` のような userinfo 付きで外のホストへ抜けられないように）。
if ! [[ "$GH_API" =~ ^(https://api\.github\.com|http://(127\.0\.0\.1|localhost):[0-9]+)$ ]]; then
  die config-error "READY_MERGE_GH_API には https://api.github.com か loopback（http://127.0.0.1:<ポート> / http://localhost:<ポート>）しか指定できません: ${GH_API}"
fi

# 1 回の API 呼び出しの上限秒数。接続がハングしても TIMEOUT_SECONDS（全体の待ち）が効くようにする。
# READY_MERGE_GH_API と同じく、テストが短くするための口（未設定なら 60 秒）。
readonly CURL_MAX_TIME_SECONDS="${READY_MERGE_CURL_MAX_TIME:-60}"

# マージ後の確認が、マージのコミットを取りに行く git のリモートと、コマンド 1 つあたりの上限秒数。
# READY_MERGE_GH_API と同じく、テストが手元の偽物へ向けるための口（未設定なら origin・10 分）。
readonly POST_MERGE_REMOTE="${READY_MERGE_GIT_REMOTE:-origin}"
readonly POST_MERGE_TIMEOUT_SECONDS="${READY_MERGE_POST_MERGE_TIMEOUT:-600}"

readonly TOKEN="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
if [ -z "$TOKEN" ]; then
  die config-error "GH_TOKEN（または GITHUB_TOKEN）が未設定です。"
fi

remote_url=$(git -C "$REPO_ROOT" remote get-url origin)
# remote の形（https・認証付き https・ssh://・scp 形・プロキシ経由・末尾の `/`・空の要素）によらず、`.git` を外した
# 末尾 2 要素（`[/:]` 区切り）を owner/repo とする。session_closeout の bundles.repo_from_remote_url と同じ規則で、
# 2 要素が取れないときは Python の ValueError と同じく止める。入力表は tests/conftest.py の REMOTE_URL_FORMS が両側で共有する。
owner_repo=$(printf '%s\n' "$remote_url" | sed -E 's#\.git$##; s#[/:]+#/#g; s#/$##; s#^.*/([^/]+/[^/]+)$#\1#')
if ! [[ "$owner_repo" =~ ^[^/]+/[^/]+$ ]]; then
  die config-error "origin の URL から owner/repo を読めません: ${remote_url}"
fi
readonly OWNER="${owner_repo%%/*}"
readonly REPO="${owner_repo##*/}"

# 認証ヘッダ・Accept・ステータス付与という共通部分だけをここに持つ。残りは呼び出し側の
# 追加引数（$@）で渡す。
#
# トークンは argv に載せず、無名パイプ（プロセス置換）でヘッダファイルとして渡す —
# 同一ホスト上の `ps` から見えないようにするため（値をログや標準出力に一切出さない、
# という docs/decisions/0004-merge-gate-calls-the-github-api-directly.md と同趣旨）。`-H @<(...)` は bash の process substitution で、
# ダブルクォートで囲むと展開されない（bash の仕様）ため意図的に無引用。
# ⚠️ この process substitution は事前に配列へ組み立てて後から curl に渡すと動かない
# （実測: fd が curl 実行前に閉じる）。同一コマンド行に書く必要がある。
_auth_curl() {
  # 接続失敗・上限超過は HTTP ステータス 000 の API 失敗として返す（呼び出し側が非 200 として扱う）。
  curl -sS --max-time "$CURL_MAX_TIME_SECONDS" -w '\n%{http_code}' \
    -H @<(printf 'Authorization: Bearer %s\n' "$TOKEN") \
    -H "Accept: application/vnd.github+json" \
    "$@" || true
}

# GitHub REST/GraphQL を叩く共通ヘルパ。レスポンスは本文の末尾に改行区切りで HTTP
# ステータスが付く形で返る（_api_body / _api_status で分離する）。
# $1: HTTP method, $2: 完全な URL, $3: リクエストボディ（省略可、JSON文字列）
_api() {
  local method="$1" url="$2" data="${3:-}"
  if [ -n "$data" ]; then
    _auth_curl -X "$method" -H "Content-Type: application/json" -d "$data" "$url"
  else
    _auth_curl -X "$method" "$url"
  fi
}

_api_body() { printf '%s' "$1" | sed '$d'; }
_api_status() { printf '%s' "$1" | tail -n1; }

# _api を呼び、応答を API_STATUS と API_BODY に入れる（コマンド置換の外で呼ぶので、続く die の RESULT が親に届く）。
# $1: HTTP method, $2: 完全な URL, $3: リクエストボディ（省略可）
_call() {
  local resp
  resp=$(_api "$1" "$2" "${3:-}")
  API_STATUS=$(_api_status "$resp")
  API_BODY=$(_api_body "$resp")
}

# _call を呼び、200 以外ならラベル付きメッセージを stderr に出して api-error で終える。
# $1: 失敗時のラベル, $2: HTTP method, $3: 完全な URL, $4: リクエストボディ（省略可）
_call_or_die() {
  _call "$2" "$3" "${4:-}"
  [ "$API_STATUS" = "200" ] || die api-error "${1}（HTTP ${API_STATUS}）: ${API_BODY}"
}

# check-runs を取り直し、judge_gate_checks.sh に渡して、結果を judge_output・judge_exit に置く。
# 判定の用法エラー（終了コード 0/1/2 以外）はここで judge-error として終える。
# コマンド置換の中で呼ばないこと（die と大域への代入が親のシェルで効く必要がある）。
# $1: check-runs の URL, $2: 応答を書くファイル, $3: baseline_id, $4: judge への追加の引数（省略可。`--presence` など）
_fetch_and_judge() {
  local url="$1" file="$2" baseline_id="$3"
  _call_or_die "check-runs 取得に失敗しました" GET "$url"
  printf '%s' "$API_BODY" > "$file"
  set +e
  # shellcheck disable=SC2086 # $4 は空か `--presence` のような 1 語
  judge_output=$(bash "$JUDGE_SCRIPT" ${4:-} "$file" "$baseline_id")
  judge_exit=$?
  set -e
  case "$judge_exit" in
    0 | 1 | 2) ;;
    *) die judge-error "判定スクリプトの用法エラー（終了コード ${judge_exit}）: ${judge_output}" ;;
  esac
}

# 手元ゲート。draft → ready 化する経路から呼ぶ。失敗したら exit 1 で ready 化に進ませない。
# 設定の読み取りは agent_doc.sh（見出しが無ければ何も出さない = 従来どおり。
# 見出しだけで箇条書きが空なら非ゼロ = ここで止まる）。
# $1: PR の head SHA（手元の HEAD と突き合わせる）, $2: PR 番号
run_local_gate() {
  local expected_head_sha="$1" pr_number="$2"
  local local_gate_commands comment_payload
  local local_head_sha gate_command gate_exit
  # 設定の読み取りは agent_doc.sh（見出しが無ければ何も出さない = 従来どおり。
  # 見出しだけで箇条書きが空なら非ゼロ = ここで止まる）。
  local_gate_commands="$(bash "$AGENT_DOC_SCRIPT" "${REPO_ROOT}/docs/agents/pr-merge-gate.md" "ready 前に実行するコマンド")"
  if [ -n "$SKIP_LOCAL_GATE_REASON" ] && [ -z "$local_gate_commands" ]; then
    echo "手元ゲートの設定が無いリポなので、省略するものがありません。--skip-local-gate は無視して続けます（コメントも残しません）。"
  elif [ -n "$SKIP_LOCAL_GATE_REASON" ]; then
    # 抜け道を使った理由は、ready 化の **前** に PR へ残す。残せないまま通さない（失敗したら ready にしない）。
    comment_payload=$(jq -n --arg body "[ready-merge] 手元ゲートを省略しました: ${SKIP_LOCAL_GATE_REASON}" '{body: $body}')
    _call POST "${GH_API}/repos/${OWNER}/${REPO}/issues/${pr_number}/comments" "$comment_payload"
    if [ "$API_STATUS" != "201" ]; then
      die skip-comment-failed "手元ゲートを省略した理由の PR コメントに失敗しました（HTTP ${API_STATUS}）: ${API_BODY}" \
        "理由を残せないまま省略できないので、ready にしません。"
    fi
    echo "手元ゲートを省略します（理由を PR #${pr_number} にコメントしました）: ${SKIP_LOCAL_GATE_REASON}"
  elif [ -n "$local_gate_commands" ]; then
    # 呼ぶのはオーナーだけでなく review-dialogue のレビュー側も含む。PR のブランチがチェック
    # アウトされているとは限らず、別のコードを検査して通ってしまう恐れがあるので、実行前に
    # 手元の HEAD が PR の head と一致し、未コミットの変更が無いことを確かめる。
    local_head_sha="$(git -C "$REPO_ROOT" rev-parse HEAD)"
    if [ "$local_head_sha" != "$expected_head_sha" ]; then
      die local-head-mismatch "手元の HEAD が PR #${pr_number} の head と一致しません。ready にしません。" \
        "  手元の HEAD: ${local_head_sha}" \
        "  PR の head : ${expected_head_sha}" \
        "PR のブランチをチェックアウトして最新にしてから再実行してください。"
    fi
    if [ -n "$(git -C "$REPO_ROOT" status --porcelain)" ]; then
      die local-dirty "作業ツリーに未コミットの変更があります。手元だけにある変更で通ってしまうため、ready にしません。" \
        "コミットするか退避してから再実行してください。"
    fi
    while IFS= read -r gate_command; do
      echo "手元ゲート: ${gate_command}"
      set +e
      # stdin を閉じる: ループの here-string を `bash -c` が継ぐと、stdin を読むコマンド（cat・ssh・
      # docker run -i など）が後続の行を飲み込み、後ろの失敗するコマンドが走らずにゲートが素通りする。
      (CDPATH='' \command cd -- "$REPO_ROOT" && bash -c "$gate_command" < /dev/null)
      gate_exit=$?
      set -e
      if [ "$gate_exit" -ne 0 ]; then
        die local-gate-failed "手元ゲートが失敗しました（終了コード ${gate_exit}）: ${gate_command}" "ready にしません。"
      fi
    done <<< "$local_gate_commands"
  fi
}

# マージ後の確認。マージに成功した後、マージでできた main のコミットで高速テストを 1 回流す。
# マージはもう済んでいるので、赤でも終了コード・「マージしました」の行は変えず、別の文言を標準エラーに出すだけ。
# 緑なら何も出さない（今の出力のまま）。見出しが無ければ何もしない。
# 流せなかったとき（設定が読めない・SHA が無い・取得できない・タイムアウト）も「赤」とは別の文言で残す
# （この赤は「どこにも記録されない」のが #73 の困りごとなので、確認できなかった事実も残す）。
# 新しい worktree なので依存（venv・node_modules 等）は無い。要るコマンドは自分で用意する形に書く。
# $1: マージでできたコミットの SHA（merge API の応答の sha、405 の後で取り直した PR が merged なら その merge_commit_sha。無ければ空）
run_post_merge_checks() {
  local merge_sha="$1" post_merge_commands worktree_dir post_command post_exit failed_command="" fetch_exit
  # 読めない設定（見出しだけで箇条書きが空）は、マージ済みなので止めずに知らせる。
  if ! post_merge_commands="$(bash "$AGENT_DOC_SCRIPT" "${REPO_ROOT}/docs/agents/pr-merge-gate.md" "マージ後に main で流すコマンド" 2>&1)"; then
    RESULT="merged-post-merge-unverified"
    echo "マージ後の確認の設定を読めませんでした（マージは完了済み）: ${post_merge_commands}" >&2
    return 0
  fi
  [ -n "$post_merge_commands" ] || return 0
  if [ -z "$merge_sha" ]; then
    RESULT="merged-post-merge-unverified"
    echo "マージ後の確認を実行できませんでした（マージのコミット SHA が分かりません。マージは完了済み）。" >&2
    return 0
  fi

  worktree_dir="${tmp_dir}/post-merge-worktree"
  set +e
  timeout "$POST_MERGE_TIMEOUT_SECONDS" git -C "$REPO_ROOT" fetch --quiet "$POST_MERGE_REMOTE" "$merge_sha" >/dev/null 2>&1
  fetch_exit=$?
  set -e
  if [ "$fetch_exit" -ne 0 ] || ! git -C "$REPO_ROOT" worktree add --quiet --detach "$worktree_dir" "$merge_sha" >/dev/null 2>&1; then
    RESULT="merged-post-merge-unverified"
    echo "マージ後の確認を実行できませんでした（マージのコミット ${merge_sha} を取得できません。マージは完了済み）。" >&2
    return 0
  fi
  while IFS= read -r post_command; do
    set +e
    (CDPATH='' \command cd -- "$worktree_dir" && timeout "$POST_MERGE_TIMEOUT_SECONDS" bash -c "$post_command" < /dev/null > "${tmp_dir}/post-merge.log" 2>&1)
    post_exit=$?
    set -e
    if [ "$post_exit" -ne 0 ]; then
      failed_command="$post_command"
      break
    fi
  done <<< "$post_merge_commands"
  if [ "$post_exit" -eq 124 ] && [ -n "$failed_command" ]; then
    RESULT="merged-post-merge-unverified"
    echo "マージ後の確認を実行できませんでした（タイムアウト ${POST_MERGE_TIMEOUT_SECONDS} 秒。マージは完了済み）: ${failed_command}" >&2
    echo "  マージのコミット: ${merge_sha}" >&2
  elif [ -n "$failed_command" ]; then
    RESULT="merged-post-merge-red"
    echo "マージ後の確認が失敗しました（終了コード ${post_exit}）: ${failed_command}" >&2
    echo "  マージのコミット: ${merge_sha}（PR #${PR_NUMBER} のマージは完了済み）" >&2
    # 組み合わせの相手を探す手がかり: マージのコミットの親（直前にマージされたもの。squash なら subject に `(#NN)`）。
    echo "  直前のコミット: $(git -C "$worktree_dir" log -1 --format=%s "${merge_sha}^" 2>/dev/null || true)" >&2
    tail -n 40 "${tmp_dir}/post-merge.log" >&2
  fi
  git -C "$REPO_ROOT" worktree remove --force "$worktree_dir" >/dev/null 2>&1 || true
}


# 直近の ready_for_review より前に始まった run の最大 id を BASELINE_ID に置く（そのイベントが無ければ 0）。
# 取れないときは api-error で止める（0 に倒すと古い run を今回の結果として読む）。
# _fetch_and_judge と同じく、コマンド置換の中で呼ばないこと。
_baseline_from_last_ready() {
  local page=1 events_file events_files=() judge_exit
  # 古い順に返るので、直近のイベントは最後のページにある。100 件に満たないページが終わり。
  # 形が想定外の応答はここでは止めず、下の judge に弾かせる。
  while :; do
    events_file="${tmp_dir}/events-${page}.json"
    _call_or_die "PR のイベントの取得に失敗しました" GET "${GH_API}/repos/${OWNER}/${REPO}/issues/${PR_NUMBER}/events?per_page=100&page=${page}"
    printf '%s' "$API_BODY" > "$events_file"
    events_files+=("$events_file")
    [ "$(jq 'length' "$events_file" 2>/dev/null || true)" = "100" ] || break
    page=$((page + 1))
  done
  _call_or_die "baseline 取得に失敗しました" GET "$CHECK_RUNS_URL"
  printf '%s' "$API_BODY" > "$runs_file"
  set +e
  BASELINE_ID=$(bash "$JUDGE_SCRIPT" --baseline "$runs_file" "${events_files[@]}")
  judge_exit=$?
  set -e
  [ "$judge_exit" -eq 0 ] || die judge-error "baseline の計算が想定外の終了コードです: ${judge_exit}"
}

# ---- PR 番号の解決 ----
if [ -z "$PR_NUMBER" ]; then
  branch=$(git -C "$REPO_ROOT" rev-parse --abbrev-ref HEAD)
  _call_or_die "PR検索に失敗しました" GET "${GH_API}/repos/${OWNER}/${REPO}/pulls?head=${OWNER}:${branch}&state=open"
  PR_NUMBER=$(printf '%s' "$API_BODY" | jq -r '.[0].number // empty')
  if [ -z "$PR_NUMBER" ]; then
    die pr-not-found "ブランチ '${branch}' に対応する open PR が見つかりません。PR番号を引数で指定してください。"
  fi
fi
readonly PR_NUMBER

echo "対象PR: #${PR_NUMBER}"

# ---- PR 状態の取得 ----
_call GET "${GH_API}/repos/${OWNER}/${REPO}/pulls/${PR_NUMBER}"
[ "$API_STATUS" != "404" ] || die pr-not-found "PR #${PR_NUMBER} が見つかりません（HTTP 404）"
[ "$API_STATUS" = "200" ] || die api-error "PR #${PR_NUMBER} の取得に失敗しました（HTTP ${API_STATUS}）: ${API_BODY}"
pr_body="$API_BODY"

pr_state=$(printf '%s' "$pr_body" | jq -r '.state')
pr_merged=$(printf '%s' "$pr_body" | jq -r '.merged')
pr_draft=$(printf '%s' "$pr_body" | jq -r '.draft')
pr_node_id=$(printf '%s' "$pr_body" | jq -r '.node_id')
pr_head_sha=$(printf '%s' "$pr_body" | jq -r '.head.sha')
readonly CHECK_RUNS_URL="${GH_API}/repos/${OWNER}/${REPO}/commits/${pr_head_sha}/check-runs?per_page=100"
tmp_dir=$(mktemp -d)
runs_file="${tmp_dir}/check-runs.json"

if [ "$pr_merged" = "true" ]; then
  die already-merged "PR #${PR_NUMBER} は既に merged です。"
fi
if [ "$pr_state" = "closed" ]; then
  die pr-closed "PR #${PR_NUMBER} は既に closed です。"
fi

# ---- ready化（既に ready ならスキップ。冪等性） ----
if [ "$pr_draft" = "true" ]; then
  # 手元ゲート（draft → ready 化する経路でだけ。ready 化前に手元で落ちるものを落とす）。
  run_local_gate "$pr_head_sha" "$PR_NUMBER"

  # ready化 **前** に、この head SHA の現在の最大 check run id を控える。
  # 本リポの正規のリカバリ運用（draft に戻して push 無しで再度 ready にする）では、
  # 同一 SHA に前サイクルの check run が残ったまま次のサイクルが始まる。これを控えず
  # 待機に入ると、新しい run がまだ現れていない間は前サイクルの結果（stale の
  # success/failure）を今回の結果として読んでしまう。
  # judge_gate_checks.sh にこの id を渡し、これより新しい run だけを見させる。
  # ここで失敗を 0 にフォールバックすると S-6 対策が無言で無効化され、stale な green を
  # 今回の結果として読んでマージしうる。他の API 失敗と同じく
  # _call_or_die で api-error に倒す（fail-open ではなく fail-closed）。
  _call_or_die "baseline 取得に失敗しました" GET "$CHECK_RUNS_URL"
  BASELINE_ID=$(printf '%s' "$API_BODY" | jq -r '[.check_runs[].id] | max // 0')
  readonly BASELINE_ID

  echo "PR #${PR_NUMBER} を ready for review にします。"
  # markPullRequestReadyForReview は GraphQL にしか無い（convertPullRequestToDraft と対称。
  # CI 側の「失敗時に draft へ戻す」ジョブと同じ理由）。
  #
  # ただし Claude Code セッション経由（本リポのリモート実行環境等）では、outbound の
  # agent proxy が生の /graphql エンドポイントを 403 で止め、代わりに
  # `POST /repos/{owner}/{repo}/pulls/{n}/ccr/ready_for_review` という REST shim へ
  # 誘導する（実測。プロキシの無い素の GitHub API では存在しないルート）。
  # まず GraphQL を試し、この既知のブロックのときだけ shim へフォールバックする —
  # そうすればプロキシの有無どちらでも動く。
  # shellcheck disable=SC2016 # 意図的な単引用: $id は GraphQL の変数で、シェルではなく
  # GitHub 側が下の variables から解決する。展開させると空文字になりクエリが壊れる。
  mutation='mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { number isDraft } } }'
  gql_payload=$(jq -n --arg query "$mutation" --arg id "$pr_node_id" '{query: $query, variables: {id: $id}}')
  _call POST "$GH_GRAPHQL_API" "$gql_payload"
  gql_status="$API_STATUS"
  gql_body="$API_BODY"

  if [ "$gql_status" = "403" ] && printf '%s' "$gql_body" | jq -e '.message | test("Claude Code sessions"; "i")' >/dev/null 2>&1; then
    echo "agent proxy が GraphQL をブロックしました。REST shim (ccr/ready_for_review) にフォールバックします。"
    _call POST "${GH_API}/repos/${OWNER}/${REPO}/pulls/${PR_NUMBER}/ccr/ready_for_review"
    if [ "$API_STATUS" != "200" ]; then
      die ready-failed "ready化に失敗しました（shim, HTTP ${API_STATUS}）: ${API_BODY}"
    fi
  elif [ "$gql_status" != "200" ] || printf '%s' "$gql_body" | jq -e '.errors' >/dev/null 2>&1; then
    die ready-failed "ready化に失敗しました（HTTP ${gql_status}）: ${gql_body}"
  fi
else
  echo "PR #${PR_NUMBER} は既に ready です。ready化はスキップします。"
  if [ -n "$SKIP_LOCAL_GATE_REASON" ]; then
    echo "すでに ready の PR では手元ゲートを実行しないので、--skip-local-gate は無視して続けます（コメントも残しません）。"
  fi
  # この head SHA には、前サイクルの run が残っていて今回の run がまだ無いことがある
  # （timeout の後の再実行など）。直近の ready 化より前に始まった run は、今回の結果として読まない。
  # この実行では ready 化しないので、直前の最大 id を控えられない。境目は PR のイベントから引く
  # （ready 化の直後でイベントの反映が遅れていると、前サイクルの run を読む余地は残る）。
  _baseline_from_last_ready
  readonly BASELINE_ID

  # ready 化後の push では CI が再実行されない（synchronize を意図的に持たない。
  # 対象リポの『CI が走る条件』を参照）。つまり「既に ready」な PR に新しい commit を
  # 積んだ直後にこのスクリプトを呼ぶと、その head SHA に対する check run が永遠に現れず、下の待機ループが
  # タイムアウトまで 40 分ハングする。ready 化をスキップする経路でだけ、
  # この head SHA にブロッキングジョブの run が1件もないことを早期に検知して
  # 即座に終える（total_count だと無関係な check run の存在で素通りしてしまうため、
  # ジョブ名で絞る。名前の絞り方は判定と同じ judge_gate_checks.sh --presence に任せる）。
  # PR を非 draft で開いた直後や ready 化した直後は、check run の登録が
  # 数秒〜数十秒遅れることがある。1回だけ猶予を置いて再確認し、
  # 「本当に CI が無い」と「まだ登録されていないだけ」を誤診しないようにする。
  precheck_present=false
  for _attempt in 1 2; do
    _fetch_and_judge "$CHECK_RUNS_URL" "$runs_file" "$BASELINE_ID" --presence
    if [ "$judge_exit" -eq 0 ]; then
      precheck_present=true
      break
    fi
    if [ "$_attempt" -eq 1 ]; then
      sleep "$PRECHECK_DELAY_SECONDS"
    fi
  done
  if [ "$precheck_present" = false ]; then
    die no-ci-run "この head SHA (${pr_head_sha}) に対する、直近の ready 化より後の CI run がありません。" \
      "ready化後の push では CI は再実行されません（対象リポの『CI が走る条件』を参照）。draft に戻してから再度 ready にしてください。"
  fi
fi

# ---- CI 完了待ち ----
# タイムアウトの起算点はここ（ready化 API 呼び出し / スキップの直後）に統一する。
echo "CI 完了待ち（最大 ${TIMEOUT_SECONDS} 秒、${POLL_INTERVAL_SECONDS} 秒間隔）..."
start_ts=$(date +%s)

while :; do
  elapsed=$(( $(date +%s) - start_ts ))
  if [ "$elapsed" -ge "$TIMEOUT_SECONDS" ]; then
    die timeout "タイムアウトしました（${TIMEOUT_SECONDS}秒）。判定不能のためマージしません。" \
      "確認: https://github.com/${OWNER}/${REPO}/pull/${PR_NUMBER}/checks"
  fi

  _fetch_and_judge "$CHECK_RUNS_URL" "$runs_file" "$BASELINE_ID"

  case "$judge_exit" in
    0)
      echo "$judge_output"
      if [ "$NO_MERGE" = "true" ]; then
        RESULT="green-no-merge"
        echo "CI green。マージせずに止めます。"
        exit 0
      fi
      echo "CI green。マージします。"
      break
      ;;
    1)
      die ci-red "CI red。マージしません。" "$judge_output"
      ;;
    2)
      sleep "$POLL_INTERVAL_SECONDS"
      ;;
  esac
done

# ---- マージ（squash。ブランチ削除はリポ設定の自動削除に任せる） ----
# `sha` を指定し、CI green を確認した head（pr_head_sha）以外へは絶対にマージしない。
# 40分の待機中に push が入ると head は変わるが CI は再実行されない（対象リポの『CI が走る条件』を参照）ため、
# sha を指定しないと「判定した SHA」と「実際にマージする SHA」がずれ、CI が一度も
# 走っていない新しい head を素通りでマージしうる（本ゲートの目的そのものに関わる）。ずれていれば GitHub 側が 409 を返すので、それを検出する。
merge_payload=$(jq -n --arg sha "$pr_head_sha" '{merge_method: "squash", sha: $sha}')
_call PUT "${GH_API}/repos/${OWNER}/${REPO}/pulls/${PR_NUMBER}/merge" "$merge_payload"
merge_resp_body="$API_BODY"
merge_commit_sha=""

# マージの PUT が 405 だったときの扱い。405 はコンフリクトとは限らない。同じ PR へのマージが先に走っていると
# `Merge already in progress` が返り、そのマージが済んでいることがある。どの message でも、決める前に PR を取り直す:
# - merged で、head が判定した head（pr_head_sha）と同じ → マージ済みとして続ける（merge_commit_sha を取り直しから入れる）
# - merged だが head が違う → CI を確かめていない head がマージされた。「マージしました」と言わず人へ渡す（api-error）
# - 取り直せなかった → 未マージを確かめられないので、message によらず merge-unconfirmed
# - 未マージ: `Merge already in progress` なら merge-unconfirmed（この後で済む可能性がある）、それ以外は merge-conflict
handle_merge_405() {
  local merged merged_head
  _call GET "${GH_API}/repos/${OWNER}/${REPO}/pulls/${PR_NUMBER}"
  if [ "$API_STATUS" != "200" ]; then
    die merge-unconfirmed "PR を取り直せませんでした（HTTP ${API_STATUS}）。マージの PUT は HTTP 405 で、GitHub 側でマージが済んでいる可能性があります: ${merge_resp_body}"
  fi
  merged=$(printf '%s' "$API_BODY" | jq -r '.merged' 2>/dev/null || true)
  if [ "$merged" = "true" ]; then
    merged_head=$(printf '%s' "$API_BODY" | jq -r '.head.sha // empty' 2>/dev/null || true)
    if [ "$merged_head" != "$pr_head_sha" ]; then
      die api-error "取り直した PR #${PR_NUMBER} は merged ですが、マージされた head ${merged_head:-（不明）} は CI を確かめた head ${pr_head_sha} と違います（マージの PUT は HTTP 405）: ${merge_resp_body}"
    fi
    echo "マージの PUT は HTTP 405 でしたが、取り直した PR #${PR_NUMBER} は merged です: ${merge_resp_body}"
    merge_commit_sha=$(printf '%s' "$API_BODY" | jq -r '.merge_commit_sha // empty' 2>/dev/null || true)
    return 0
  fi
  if printf '%s' "$merge_resp_body" | jq -e '.message | test("merge already in progress"; "i")' >/dev/null 2>&1; then
    die merge-unconfirmed "マージが進行中です（HTTP 405）。取り直した PR はまだ merged ではありません。GitHub 側でマージが済む可能性があります: ${merge_resp_body}"
  fi
  die merge-conflict "マージできません（HTTP 405）: ${merge_resp_body}"
}

case "$API_STATUS" in
  # マージは済んでいる: 応答が読めなくても止めない（`set -e` で「マージしました」の行が出ないのを防ぐ）。
  200) merge_commit_sha=$(printf '%s' "$merge_resp_body" | jq -r '.sha // empty' 2>/dev/null || true) ;;
  405) handle_merge_405 ;;
  409) die head-moved "マージできません（HTTP 409。判定した head ${pr_head_sha} から head が動きました）: ${merge_resp_body}" ;;
  000) die merge-unconfirmed "マージの応答を受け取れませんでした（HTTP 000）。GitHub 側でマージが済んでいる可能性があります: ${merge_resp_body}" ;;
  *) die api-error "マージに失敗しました（HTTP ${API_STATUS}）: ${merge_resp_body}" ;;
esac

RESULT="merged"
echo "PR #${PR_NUMBER} をマージしました。"

# ---- マージ後の確認（`--no-merge` はここへ来ない: green で上の break の前に exit 0 する） ----
run_post_merge_checks "$merge_commit_sha"
