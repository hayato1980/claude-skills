#!/usr/bin/env bash
# PR マージゲートの判定。
#
# ready_wait_merge.sh がポーリングで取得した check-runs レスポンス（GitHub REST
# `GET /repos/{owner}/{repo}/commits/{ref}/check-runs`）をファイルで受け取り、
# マージしてよいかを判定する（`--baseline`・`--newest-id` では、判定に渡す baseline_id を計算する）。
# ネットワークには一切アクセスしない。
#
# ブロッキングジョブ名は環境変数 GATE_BLOCKING_JOBS（改行区切り。ジョブ名は空白を含みうる）で受ける。各リポの
# docs/agents/pr-merge-gate.md から ready_wait_merge.sh が読んで渡す（agent_doc.sh）。
# すべてが conclusion=success なら OK。
#
# 使い方: GATE_BLOCKING_JOBS="gate" judge_gate_checks.sh [--presence] <check-runs.json> [baseline_id]
#         judge_gate_checks.sh --baseline <check-runs.json> <events.json>...
#         judge_gate_checks.sh --newest-id <check-runs.json>
#   baseline_id（省略時 0）: この id 以下の check run は無視する。ready 化の直前に
#   控えた「その時点の最大 id」を渡すと、同一 head SHA で再 ready したときに前サイクルの
#   結果（stale）を今回の結果として読まない。
#   --presence: 結論は見ず、止めるジョブの run が 1 件でも現れているかだけを見る
#   （ready 化をスキップする経路の事前確認が使う。run が 1 件も無い = PENDING）。
#   --baseline: 判定はせず、baseline_id にする値を標準出力に 1 行で返す（既に ready の PR が使う）。
#   値は、最後の `ready_for_review` イベントより前に始まった（`started_at`）run の最大 id。
#   そのイベントが無ければ 0。events.json は `GET /repos/{owner}/{repo}/issues/{n}/events` の応答
#   （ページごとに 1 ファイル）。GATE_BLOCKING_JOBS は読まない。
#   --newest-id: 判定はせず、今ある run の最大 id を標準出力に 1 行で返す（run が無ければ 0）。draft の PR が
#   ready 化の直前に使う。ジョブ名では絞らない。GATE_BLOCKING_JOBS は読まない。
#
# 終了コード: 0=OK / 1=NG（マージしない）/ 2=PENDING（まだ判定できない）/ 3=用法エラー
#   --presence では、ジョブの run がある=0 / まだ 1 件も無い=2。1 は返さない。
#   --baseline・--newest-id では、値を出した=0 / 用法エラー=3。1・2 は返さない。
set -euo pipefail

readonly EXIT_OK=0
readonly EXIT_NG=1
readonly EXIT_PENDING=2
readonly EXIT_USAGE=3

# $1: ファイル。check-runs の応答として読めなければ用法エラーで終える。
require_check_runs() {
  if [ ! -f "$1" ]; then
    echo "check-runs ファイルがありません: ${1}" >&2
    exit "$EXIT_USAGE"
  fi

  if ! jq empty "$1" 2>/dev/null; then
    echo "check-runs ファイルを JSON として読めません: ${1}" >&2
    exit "$EXIT_USAGE"
  fi

  # 構文が正しい JSON でも check-runs の形とは限らない（トークン期限切れの
  # `{"message": "..."}` 等）。ここで弾かないと後段の jq が落ち、呼び出し側が終了コード 1 を
  # 「CI red」と誤解釈する。
  if ! jq -e 'has("check_runs") and (.check_runs | type == "array") and (.check_runs | all(type == "object"))' "$1" >/dev/null 2>&1; then
    echo "check-runs ファイルの形が想定と異なります（check_runs が配列でない、または要素が object でありません）: ${1}" >&2
    exit "$EXIT_USAGE"
  fi
}

if [ "${1:-}" = "--baseline" ]; then
  shift
  if [ $# -lt 2 ]; then
    echo "usage: $0 --baseline <check-runs.json> <events.json>..." >&2
    exit "$EXIT_USAGE"
  fi
  require_check_runs "$1"
  runs_file="$1"
  shift
  for events_file in "$@"; do
    # 時刻の無い ready_for_review を読み飛ばすと境目が 0 になり、古い run を読む。形の違いとして弾く。
    if ! jq -e 'type == "array" and all(type == "object" and (.event != "ready_for_review" or (.created_at | type) == "string"))' "$events_file" >/dev/null 2>&1; then
      echo "events ファイルの形が想定と異なります: ${events_file}" >&2
      exit "$EXIT_USAGE"
    fi
  done
  # 時刻はどちらも GitHub の UTC の ISO 8601（`...Z`）なので、文字列のまま比べる。
  # jq の順序では null が文字列より小さいので、まだ始まっていない run（started_at が null）は先に除く。
  jq -n --slurpfile runs "$runs_file" '
    ([inputs[] | select(.event == "ready_for_review") | .created_at] | max) as $ready
    | if $ready == null then 0
      else [$runs[0].check_runs[] | select(.started_at != null and .started_at < $ready) | .id] | max // 0
      end
  ' "$@"
  exit "$EXIT_OK"
fi

if [ "${1:-}" = "--newest-id" ]; then
  shift
  if [ $# -ne 1 ]; then
    echo "usage: $0 --newest-id <check-runs.json>" >&2
    exit "$EXIT_USAGE"
  fi
  require_check_runs "$1"
  jq '[.check_runs[].id] | max // 0' "$1"
  exit "$EXIT_OK"
fi

presence_only=false
if [ "${1:-}" = "--presence" ]; then
  presence_only=true
  shift
fi

if [ $# -lt 1 ] || [ $# -gt 2 ] || [[ "${1:-}" == -* ]]; then
  echo "usage: GATE_BLOCKING_JOBS=\"<job> を 1 行ずつ改行で区切った文字列\" $0 [--presence] <check-runs.json> [baseline_id]" >&2
  exit "$EXIT_USAGE"
fi

# 空のまま走ると「見るジョブが 0 個 = 常に OK」になり、CI を見ずにマージしうる。
# fail-closed で用法エラーにする。
# ジョブ名は 1 行 1 個。空行・空白だけの行は捨て、行の中は触らない（名前は空白を含みうる）。
mapfile -t BLOCKING_JOBS < <(printf '%s\n' "${GATE_BLOCKING_JOBS:-}" | sed '/^[[:space:]]*$/d')
if [ "${#BLOCKING_JOBS[@]}" -eq 0 ]; then
  echo "GATE_BLOCKING_JOBS が空です（CI で止めるジョブ名を改行区切りで指定してください）" >&2
  exit "$EXIT_USAGE"
fi

readonly runs_file="$1"
readonly baseline_id="${2:-0}"

if ! [[ "$baseline_id" =~ ^[0-9]+$ ]]; then
  echo "baseline_id は非負整数で指定してください: '${baseline_id}'" >&2
  exit "$EXIT_USAGE"
fi

require_check_runs "$runs_file"

# 名前が一致し、baseline より新しい run だけを、id の昇順に並べて返す（最後が最新）。
# 名前の絞り込みの規則はここだけ。判定（下）も --presence も同じ絞り方で読む。
runs_of() {
  jq -c --arg name "$1" --argjson baseline "$baseline_id" '
    [.check_runs[] | select(.name == $name and .id > $baseline)] | sort_by(.id)
  ' "$runs_file"
}

if [ "$presence_only" = true ]; then
  for job in "${BLOCKING_JOBS[@]}"; do
    # jq が失敗したら「無い」側（PENDING）に倒す（fail-closed）。
    if runs_of "$job" | jq -e 'length > 0' >/dev/null; then
      exit "$EXIT_OK"
    fi
  done
  exit "$EXIT_PENDING"
fi

ng=false
pending=false
for job in "${BLOCKING_JOBS[@]}"; do
  # 同一 head SHA に同名の check run が複数件残ることがある（draft のまま opened で
  # 一度 skip 実行され、その後 ready 化でもう一本走る等）。id が最大＝最新のものだけを見る。
  # 未出現なら last が null になり (last // {}) で空扱い。実行中は conclusion=null。
  # どちらも空文字に畳み込み「まだ判定できない」として同じ扱いにする。
  #
  # `read` ではなく `mapfile`: conclusion が空文字（先頭フィールド）のとき
  # `IFS=$'\t' read` は先頭の IFS 文字を読み飛ばし、2 フィールド目がずれる。
  mapfile -t _job_fields < <(
    runs_of "$job" | jq -r '(last // {}) | (.conclusion // ""), (.html_url // "")'
  )
  conclusion="${_job_fields[0]}"
  html_url="${_job_fields[1]}"

  if [ "$conclusion" = "success" ]; then
    continue
  elif [ -z "$conclusion" ]; then
    pending=true
  else
    ng=true
    echo "${job}: ${conclusion} ${html_url}"
  fi
done

# NG は PENDING より優先する（片方が既に落ちているなら、もう片方を待つ意味がない）。
if [ "$ng" = true ]; then
  exit "$EXIT_NG"
fi
if [ "$pending" = true ]; then
  exit "$EXIT_PENDING"
fi
exit "$EXIT_OK"
