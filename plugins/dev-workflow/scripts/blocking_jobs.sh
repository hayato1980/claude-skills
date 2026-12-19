#!/usr/bin/env bash
# CI で止めるジョブ名の正規化。ready_wait_merge.sh（事前確認）と judge_gate_checks.sh（判定）が
# 同じ規則で読むよう、ここ 1 か所に置く。
#
# 使い方: source blocking_jobs.sh; blocking_jobs_lines "<改行区切りのジョブ名>"
# 空行・空白だけの行を捨て、残りを 1 行 1 ジョブで出す（名前は空白を含みうるので、行の中は触らない）。

blocking_jobs_lines() {
  printf '%s\n' "${1:-}" | sed '/^[[:space:]]*$/d'
}
