"""許可ルール `Bash(scripts/ci/ready_wait_merge.sh*)` が、スキルの呼び出しの形（--plugin-root 付き）に一致する。"""

from __future__ import annotations

import fnmatch
import json

import pytest

from conftest import REPO_ROOT

RULE_PREFIX = "Bash("


def allowed(command: str) -> bool:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    patterns = [r[len(RULE_PREFIX) : -1] for r in settings["permissions"]["allow"] if r.startswith(RULE_PREFIX)]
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
