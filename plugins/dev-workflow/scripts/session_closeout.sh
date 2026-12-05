#!/usr/bin/env bash
# session-closeout の機械的な部分（束ね・判定）の入口。直接ではなく、各リポの中継
# （templates/session_closeout.sh → scripts/ci/session_closeout.sh）から呼ばれる。
# 対象リポ: 環境変数 SESSION_CLOSEOUT_REPO_ROOT（中継が渡す）、無ければカレントの git 作業ツリー。
# 使い方: session_closeout.sh [counterpart|events|gate|self-archive] <保存ファイル>... [...]  （先頭の語が無ければ締めの判定）
#       session_closeout.sh pull --tool <list_sessions|get_session|list_triggers> [--last N] --out <dir>  （引数は語ごとに --help）
set -euo pipefail

here="$(CDPATH='' \command cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 が見つかりません。session-closeout の判定を実行できないため中断します。" >&2
  exit 1
fi
PYTHONPATH="$here${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m session_closeout "$@"
