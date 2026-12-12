"""許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` が、スキルの呼び出しの形（--plugin-root 付き）に一致する。

限界: Claude Code の matcher そのものは呼べないので、`fnmatch` による近似である。確かめているのは
「前方一致のワイルドカード（末尾の `*`）が `--plugin-root` 付きの形と `bash` 前置の形をどう分けるか」だけで、
`[` や `?` の扱いなど matcher の細部が同じである保証は無い（判断 0006 の「そのツールで評価する」には届かない）。
"""

from __future__ import annotations

import fnmatch

import pytest

from conftest import settings_allow_rules

RULE_PREFIX = "Bash("


def allowed(command: str) -> bool:
    patterns = [r[len(RULE_PREFIX) : -1] for r in settings_allow_rules() if r.startswith(RULE_PREFIX)]
    return any(fnmatch.fnmatchcase(command, p) for p in patterns)


@pytest.mark.parametrize(
    "command",
    [
        "scripts/ci/ready_wait_merge.sh --plugin-root /root/.claude/plugins/cache/m/dev-workflow/abc 160",
        "scripts/ci/ready_wait_merge.sh --plugin-root /p --no-merge 160",
    ],
)
def test_plugin_root_付きの呼び出しは許可される(command: str) -> None:
    assert allowed(command)


def test_bash_を前置した形は許可されない() -> None:
    assert not allowed("bash scripts/ci/ready_wait_merge.sh --plugin-root /p 160")
