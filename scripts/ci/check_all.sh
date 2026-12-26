#!/usr/bin/env bash
# CI（.github/workflows/ci.yml）と、push 前に手元で流す確認（docs/agents/review-dialogue.md）が同じ 1 本を呼ぶ。
# 検査の一覧はここにだけ置く。1 つ失敗しても残りを流し、最後に失敗した検査の名前を並べて非 0 で終わる。全部通れば、最後の行に合格と出す。
#
# 前提: Python 3.13、jq、shellcheck、pytest、pyyaml、ruff==0.16.9、npx（任意: pytest-xdist。入っていれば pytest を並列にする）。
# 環境変数:
#   CHECK_DIFF_BASE     経緯の検査・テストの検査・孤立リンクの検査・判断の追記の検査が差分を取る基準、予算の検査が予算ファイルを読むベース（既定 origin/main）。`skip` で差分を見る検査を外し、予算の検査は HEAD の予算と比べる（main への push）。
#                       `skip` でなければ、未コミットの変更（未追跡を含む）があると失敗にする。
#                       旧名 CHECK_HISTORY_BASE も受ける（CHECK_DIFF_BASE が優先）。`origin/*` のときは先に `git fetch` で取り直す。
#   CHECK_PR_NUMBER     判断の番号検査と予算の検査に渡す PR 番号（任意。予算の検査がラベルを確かめるのに要る）。
#   CHECK_GITHUB_TOKEN  判断の番号検査と予算の検査だけに GH_TOKEN と GITHUB_TOKEN として渡す（任意。ほかの検査には渡さない）。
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

# GitHub を読む検査は GH_TOKEN を先に読むので、渡された token は両方の名前に入れて流す（この関数の中だけ）。
with_github_token() {
  [[ -n "${CHECK_GITHUB_TOKEN:-}" ]] && local -x GH_TOKEN="${CHECK_GITHUB_TOKEN}" GITHUB_TOKEN="${CHECK_GITHUB_TOKEN}"
  "$@"
}

decision_numbers() {
  local args=(--root .)
  [[ -n "${CHECK_PR_NUMBER:-}" ]] && args+=(--pr "${CHECK_PR_NUMBER}")
  with_github_token python scripts/ci/check_decision_numbers.py "${args[@]}"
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

context_budget() {
  local base
  base="$(diff_base)"
  # 予算の検査は差分でなく合計を見る。差分の基準が無い main への push では HEAD の予算と比べる。
  [[ "${base}" == skip ]] && base=HEAD
  local args=(check --root . --base "${base}")
  [[ -n "${CHECK_PR_NUMBER:-}" ]] && args+=(--pr "${CHECK_PR_NUMBER}")
  with_github_token python scripts/ci/check_context_budget.py "${args[@]}"
}

# 差分を見る検査。差分の基準が無い main への push（`skip`）では流さない。
diff_check() {
  local base
  base="$(diff_base)"
  [[ "${base}" == skip ]] && return 0
  python "$1" --root . --base "${base}"
}

# 差分を見る検査は commit 済みの中身しか見ないので、未コミットの変更があると何も見ずに通る。
# 検査が作るファイルを数えないよう、どの検査よりも前に作業ツリーを読み、結果は出力の末尾に残るように最後に出す。
uncommitted=""
status_failed=0
if [[ "$(diff_base)" != skip ]]; then
  uncommitted="$(git status --porcelain --untracked-files=normal)" || status_failed=1
fi

no_uncommitted_changes() {
  if ((status_failed)); then
    echo "git status に失敗しました。未コミットの変更の有無を確かめられません" >&2
    return 1
  fi
  [[ -z "${uncommitted}" ]] && return 0
  printf '%s\n' "${uncommitted}" >&2
  echo "未コミットの変更があります。差分を見る検査は commit 済みの中身しか見ないので、commit してから流してください" >&2
  return 1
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
run runbook python scripts/ci/check_runbook.py --plugin-root plugins/dev-workflow
run ready-wait-merge-words python scripts/ci/check_ready_wait_merge_words.py --words plugins/dev-workflow/scripts/ready_wait_merge.words --script plugins/dev-workflow/scripts/ready_wait_merge.sh --runbook plugins/dev-workflow/skills/review-dialogue/runbook.md
run decision-numbers decision_numbers
run absolute-paths python scripts/ci/check_absolute_paths.py --root .
run history-in-added-lines diff_check scripts/ci/check_history_in_added_lines.py
run test-file-reads diff_check scripts/ci/check_test_file_reads.py
run orphaned-links diff_check scripts/ci/check_orphaned_links.py
run decision-notes diff_check scripts/ci/check_decision_notes.py
run context-budget context_budget
run draft-ci python .github/actions/check-agent-headings/check_draft_ci.py --root . --ignore-list .github/workflows/record-budget-raise.yml
run plugin-validate npx --yes @anthropic-ai/claude-code plugin validate .
run uncommitted-changes no_uncommitted_changes

if ((${#failed[@]} > 0)); then
  echo "失敗した検査: ${failed[*]}" >&2
  exit 1
fi
echo "すべての検査に通りました"
