"""check_relays.py: 利用側リポの scripts/ci/ の中継の写しが、プラグインのテンプレートと一致しているか。

最初のリリースは ::warning を出すだけで、終了コードは 0（周知の後に失敗へ切り替える）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "check_relays.py"
NAMES = ("ready_wait_merge.sh", "session_closeout.sh")


def run(plugin: Path, root: Path, ignore: str = "") -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), "--plugin-root", str(plugin), "--root", str(root), "--ignore-list", ignore]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def setup(tmp_path: Path) -> tuple[Path, Path]:
    plugin = tmp_path / "plugin"
    (plugin / "templates").mkdir(parents=True)
    for name in NAMES:
        (plugin / "templates" / name).write_text(f"#!/bin/bash\necho {name} v2\n")
    root = tmp_path / "repo"
    (root / "scripts" / "ci").mkdir(parents=True)
    return plugin, root


def copy(plugin: Path, root: Path, name: str, *, executable: bool = True) -> Path:
    dest = root / "scripts" / "ci" / name
    dest.write_bytes((plugin / "templates" / name).read_bytes())
    dest.chmod(0o755 if executable else 0o644)
    return dest


def test_matching_executable_copies_pass_silently(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    for name in NAMES:
        copy(plugin, root, name)
    proc = run(plugin, root)
    assert proc.returncode == 0
    assert "::warning" not in proc.stdout + proc.stderr


def test_stale_copy_warns_with_diff_and_fix_command(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    for name in NAMES:
        copy(plugin, root, name)
    stale = root / "scripts" / "ci" / "session_closeout.sh"
    stale.write_text("#!/bin/bash\necho session_closeout.sh v1\n")
    stale.chmod(0o755)
    proc = run(plugin, root)
    out = proc.stdout + proc.stderr
    assert proc.returncode == 0
    assert "::warning" in proc.stdout
    assert "scripts/ci/session_closeout.sh" in out
    assert "-echo session_closeout.sh v1" in out and "+echo session_closeout.sh v2" in out
    assert "cp " in out and "chmod +x scripts/ci/session_closeout.sh" in out
    assert "ready_wait_merge.sh" not in out  # 一致している方は出さない


def test_missing_copy_is_not_a_problem(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    copy(plugin, root, "ready_wait_merge.sh")
    proc = run(plugin, root)
    assert proc.returncode == 0
    assert "::warning" not in proc.stdout + proc.stderr


def test_copy_without_exec_bit_warns(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    copy(plugin, root, "ready_wait_merge.sh", executable=False)
    proc = run(plugin, root)
    assert proc.returncode == 0
    assert "::warning" in proc.stdout
    assert "実行権限" in proc.stdout + proc.stderr
    assert "chmod +x scripts/ci/ready_wait_merge.sh" in proc.stdout + proc.stderr


def test_ignored_stale_copy_is_skipped(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    stale = copy(plugin, root, "session_closeout.sh", executable=False)
    stale.write_text("old\n")
    proc = run(plugin, root, ignore="scripts/ci/session_closeout.sh")
    assert proc.returncode == 0
    assert "::warning" not in proc.stdout + proc.stderr
