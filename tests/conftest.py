"""共有テストの定数と補助。ネットワークにも GitHub にも触れない。"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "lib"
PLUGIN = REPO_ROOT / "plugins" / "dev-workflow"
SCRIPTS = PLUGIN / "scripts"
HOOKS = PLUGIN / "hooks"
TEMPLATES = PLUGIN / "templates"


# check_all.sh が読む環境変数。ここに足せば、check_all.sh を流すテストの env から全部外れる。
CHECK_ALL_ENV_VARS = ("CHECK_HISTORY_BASE", "CHECK_DIFF_BASE", "CHECK_PR_NUMBER", "CHECK_GITHUB_TOKEN", "GITHUB_TOKEN")


def check_all_env(bin_dir: Path) -> dict[str, str]:
    """偽ツールの置き場を PATH の先頭に置き、check_all.sh が読む変数を外した環境。"""
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    for name in CHECK_ALL_ENV_VARS:
        env.pop(name, None)
    return env


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # jq が無い環境で黙って緑にしない: 全件 skip ではなく明示的に失敗させる。
    if shutil.which("jq") is None:
        raise pytest.UsageError("jq が必要です（スクリプトも hook も jq に依存する）")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """CI で止めるジョブだけを設定に持つ、コミット済みの偽の利用側リポジトリ（ready_wait_merge.sh のテスト用）。"""
    from fake_github import GATE_DOC, git

    path = tmp_path / "repo"
    (path / "docs" / "agents").mkdir(parents=True)
    git(tmp_path, "init", "-q", str(path))
    git(path, "remote", "add", "origin", "https://github.com/acme/widgets.git")
    (path / "docs" / "agents" / "pr-merge-gate.md").write_text(GATE_DOC, encoding="utf-8")
    git(path, "add", "-A")
    git(path, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "gate doc")
    return path


def settings_allow_rules() -> list[str]:
    """リポの `.claude/settings.json` の `permissions.allow`。"""
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return settings["permissions"]["allow"]
