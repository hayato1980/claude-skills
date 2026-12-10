"""中継の表。gen.py が読む。出力先はリポの根からの相対パス。

kind: "hook" は hook.bash.in、"ci" は ci.bash.in を骨組みにする。
"""
from __future__ import annotations

from typing import Literal, TypedDict


class HookRelay(TypedDict):
    kind: Literal["hook"]
    outputs: list[str]


class CiRelay(TypedDict):
    kind: Literal["ci"]
    outputs: list[str]
    script: str  # プラグインの scripts/ にある呼び先
    repo_root_env: str  # 呼び先へ渡す REPO_ROOT の環境変数名
    plugin_root_option: bool  # 先頭の --plugin-root を受けるか
    header: str  # 冒頭のコメント（set -euo pipefail の直前まで）


Relay = HookRelay | CiRelay


HOOK_NAMES = ["update-plugins", "deny-mattpocock-implement", "pr-review-dispatch", "tdd-seam-policy"]

READY_WAIT_MERGE_HEADER = """\
# 共有プラグイン dev-workflow の ready_wait_merge.sh への中継。
#
# 本体のロジックはプラグイン側にある。このファイルは各リポの scripts/ci/ready_wait_merge.sh に
# そのまま置く。許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` が固定のパスを指す必要が
# あるため、中継を残している（先頭に bash を付けると auto mode で許可ルールが無効になる）。
#
# プラグイン本体の場所は、先頭に `--plugin-root <dir>` があればその版（スキルが読み込まれた版と同じものを呼ぶため）、
# 無ければ ~/.claude/plugins/installed_plugins.json から探す。<dir> は
# ${CLAUDE_CONFIG_DIR:-~/.claude}/plugins/cache/<マーケット>/dev-workflow/<版> でなければ止める。
# 使い方: scripts/ci/ready_wait_merge.sh [--plugin-root <dir>] [--no-merge] [--skip-local-gate "<理由>"] [PR番号]
"""

SESSION_CLOSEOUT_HEADER = """\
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
"""

RELAYS: list[Relay] = [
    {"kind": "hook", "outputs": [f"plugins/dev-workflow/hooks/{n}.sh" for n in HOOK_NAMES]},
    {
        "kind": "ci",
        "outputs": ["plugins/dev-workflow/templates/ready_wait_merge.sh", "scripts/ci/ready_wait_merge.sh"],
        "script": "ready_wait_merge.sh",
        "repo_root_env": "READY_MERGE_REPO_ROOT",
        "plugin_root_option": True,
        "header": READY_WAIT_MERGE_HEADER,
    },
    {
        "kind": "ci",
        "outputs": ["plugins/dev-workflow/templates/session_closeout.sh", "scripts/ci/session_closeout.sh"],
        "script": "session_closeout.sh",
        "repo_root_env": "SESSION_CLOSEOUT_REPO_ROOT",
        "plugin_root_option": True,
        "header": SESSION_CLOSEOUT_HEADER,
    },
]
