#!/usr/bin/env bash
# CI（.github/workflows/ci.yml）と、push 前に手元で流す確認（docs/agents/review-dialogue.md）が同じ 1 本を呼ぶ。
# 検査の一覧はここにだけ置く。1 つ失敗しても残りを流し、最後に失敗した検査の名前を並べて非 0 で終わる。
#
# 前提: Python 3.13、jq、shellcheck、pytest、pyyaml、ruff==0.16.9、npx（任意: pytest-xdist。入っていれば pytest を並列にする）。
# 環境変数:
#   CHECK_DIFF_BASE     経緯の検査・テストの検査・孤立リンクの検査が差分を取る基準（既定 origin/main）。`skip` で検査を外す（main への push）。
#                       旧名 CHECK_HISTORY_BASE も受ける（CHECK_DIFF_BASE が優先）。`origin/*` のときは先に `git fetch` で取り直す。
#   CHECK_PR_NUMBER     判断の番号検査に渡す PR 番号（任意）。
#   CHECK_GITHUB_TOKEN  判断の番号検査だけに GITHUB_TOKEN として渡す（任意。ほかの検査には渡さない）。
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/../.." || exit 1

failed=()

run() {
  local name="$1"
  shift
  echo "::group::${name}"
  if ! "$@"; then
    failed+=("${name}")
    echo "FAILED: ${name}" >&2
  fi
  echo "::endgroup::"
}

no_private_names() {
  if git grep -nIiE '[k]eiba|[j]rvltsql|[t]erraform|[a]urora'; then
    echo "公開リポに載せてはいけない語が含まれています" >&2
    return 1
  fi
}

decision_numbers() {
  local args=(--root .)
  [[ -n "${CHECK_PR_NUMBER:-}" ]] && args+=(--pr "${CHECK_PR_NUMBER}")
  GITHUB_TOKEN="${CHECK_GITHUB_TOKEN:-${GITHUB_TOKEN:-}}" python scripts/ci/check_decision_numbers.py "${args[@]}"
}

diff_base() {
  echo "${CHECK_DIFF_BASE:-${CHECK_HISTORY_BASE:-origin/main}}"
}

# 差分の基準が origin/<branch> なら、先に取り直す。古い基準で差分を取ると、触っていないファイルまで差分に見える。
# 取れなかったときは隠さず、古い可能性を標準エラーに出して続ける。main が進んでいれば、その数も出す。
refresh_diff_base() {
  local base
  base="$(diff_base)"
  [[ "${base}" == origin/* ]] || return 0
  local branch="${base#origin/}"
  # refspec を明示する。省略すると、remote.origin.fetch が絞られた clone では FETCH_HEAD だけが進み、origin/<branch> が古いまま残る。
  if ! git fetch --quiet origin "+refs/heads/${branch}:refs/remotes/origin/${branch}"; then
    echo "警告: git fetch origin ${branch} に失敗した。${base} は古い可能性がある" >&2
    return 0
  fi
  local ahead
  ahead="$(git rev-list --count "HEAD..${base}" 2>/dev/null)" || return 0
  if [[ "${ahead}" =~ ^[1-9][0-9]*$ ]]; then
    echo "警告: ${branch} が ${ahead} コミット進んでいる（HEAD に取り込まれていない）" >&2
  fi
}

history_in_added_lines() {
  local base
  base="$(diff_base)"
  [[ "${base}" == skip ]] && return 0
  python scripts/ci/check_history_in_added_lines.py --root . --base "${base}"
}

test_file_reads() {
  local base
  base="$(diff_base)"
  [[ "${base}" == skip ]] && return 0
  python scripts/ci/check_test_file_reads.py --root . --base "${base}"
}

orphaned_links() {
  local base
  base="$(diff_base)"
  [[ "${base}" == skip ]] && return 0
  python scripts/ci/check_orphaned_links.py --root . --base "${base}"
}

refresh_diff_base

# pytest-xdist が入っていれば並列で流す（直列 約 80 秒 → 4 コアで約 25 秒）。無ければ直列のまま。
PYTEST_PARALLEL=()
python -c 'import xdist' 2>/dev/null && PYTEST_PARALLEL=(-n auto)

run shellcheck shellcheck lib/*.sh plugins/dev-workflow/scripts/*.sh plugins/dev-workflow/hooks/*.sh plugins/dev-workflow/hooks/impl/*.sh plugins/dev-workflow/templates/*.sh .github/actions/*/*.sh scripts/ci/*.sh
run ruff ruff check .
run relays python scripts/relays/gen.py --check
run pytest python -m pytest tests -q "${PYTEST_PARALLEL[@]}"
run no-private-names no_private_names
run agent-headings python scripts/ci/check_heading_references.py --spec plugins/dev-workflow/agent-headings.json --readme README.md --plugin-root plugins/dev-workflow
run link-anchors python scripts/ci/check_link_anchors.py --root .
run runbook-section-calls-review-dialogue python scripts/ci/check_runbook_section_calls.py --skill plugins/dev-workflow/skills/review-dialogue/SKILL.md --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md
run runbook-section-calls-child-review-dispatch python scripts/ci/check_runbook_section_calls.py --skill plugins/dev-workflow/skills/create-ccw-session/child-review-dispatch.md --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md
run runbook-uncalled-sections python scripts/ci/check_runbook_uncalled_sections.py --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md --reached-by plugins/dev-workflow/skills/review-dialogue/SKILL.md --reached-by plugins/dev-workflow/skills/create-ccw-session/child-review-dispatch.md --reached-by plugins/dev-workflow/skills/review-dialogue/runbook.md
run runbook-duplicate-headings python scripts/ci/check_runbook_duplicate_headings.py --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md
run injected-rules python scripts/ci/check_injected_rules.py --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md
run ready-wait-merge-words python scripts/ci/check_ready_wait_merge_words.py --words plugins/dev-workflow/scripts/ready_wait_merge.words --script plugins/dev-workflow/scripts/ready_wait_merge.sh --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md
run decision-numbers decision_numbers
run absolute-paths python scripts/ci/check_absolute_paths.py --root .
run history-in-added-lines history_in_added_lines
run test-file-reads test_file_reads
run orphaned-links orphaned_links
run draft-ci python .github/actions/check-agent-headings/check_draft_ci.py --root .
run plugin-validate npx --yes @anthropic-ai/claude-code plugin validate .

if ((${#failed[@]} > 0)); then
  echo "失敗した検査: ${failed[*]}" >&2
  exit 1
fi
