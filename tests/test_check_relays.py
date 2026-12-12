"""check_relays.py: 利用側リポの scripts/ci/ の中継の写しが、プラグインのテンプレートと一致しているか。

古い・実行権限無しの写しは ::error を出して終了コード 1。一致・無い・ignore は 0。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "check_relays.py"
NAMES = ("ready_wait_merge.sh", "session_closeout.sh")


class Result:
    def __init__(self, proc: subprocess.CompletedProcess[str]) -> None:
        self.returncode = proc.returncode
        self.stdout = proc.stdout
        self.out = proc.stdout + proc.stderr

    @property
    def annotations(self) -> list[str]:
        return [line for line in self.stdout.splitlines() if line.startswith("::error")]


def run(plugin: Path, root: Path, ignore: str = "") -> Result:
    cmd = [sys.executable, str(SCRIPT), "--plugin-root", str(plugin), "--root", str(root), "--ignore-list", ignore]
    return Result(subprocess.run(cmd, capture_output=True, text=True, check=False))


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
    assert not proc.annotations


def test_stale_copy_fails_with_diff_and_fix_command(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    for name in NAMES:
        copy(plugin, root, name)
    stale = root / "scripts" / "ci" / "session_closeout.sh"
    stale.write_text("#!/bin/bash\necho session_closeout.sh v1\n")
    stale.chmod(0o755)
    proc = run(plugin, root)
    assert proc.returncode == 1
    # GitHub の注釈は 1 行だけ載る。diff と直し方も、改行を %0A にした同じ注釈の中に入れる。
    assert len(proc.annotations) == 1
    note = proc.annotations[0]
    assert "scripts/ci/session_closeout.sh" in note
    assert "-echo session_closeout.sh v1%0A+echo session_closeout.sh v2" in note
    assert "ready_wait_merge.sh" not in note  # 一致している方は出さない
    # 直し方は利用者の手元で打てる形（ランナー上の絶対パスを出さない）。
    fix = 'cp "<プラグインの根>/templates/session_closeout.sh" scripts/ci/session_closeout.sh'
    assert f"{fix} && chmod +x scripts/ci/session_closeout.sh" in note
    assert str(plugin) not in proc.out


def test_annotation_escapes_percent(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    (plugin / "templates" / "ready_wait_merge.sh").write_bytes(b"echo 100%\n")
    copy(plugin, root, "ready_wait_merge.sh").write_bytes(b"echo 0\n")
    proc = run(plugin, root)
    assert proc.returncode == 1
    assert len(proc.annotations) == 1
    assert "+echo 100%25" in proc.annotations[0]


def test_missing_copy_is_not_a_problem(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    copy(plugin, root, "ready_wait_merge.sh")
    proc = run(plugin, root)
    assert proc.returncode == 0
    assert not proc.annotations


def test_copy_without_exec_bit_fails(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    copy(plugin, root, "ready_wait_merge.sh", executable=False)
    proc = run(plugin, root)
    assert proc.returncode == 1
    assert len(proc.annotations) == 1
    assert "実行権限" in proc.annotations[0]
    assert "chmod +x scripts/ci/ready_wait_merge.sh" in proc.out


def test_ignored_stale_copy_is_skipped(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    stale = copy(plugin, root, "session_closeout.sh", executable=False)
    stale.write_text("old\n")
    proc = run(plugin, root, ignore="scripts/ci/session_closeout.sh")
    assert proc.returncode == 0
    assert not proc.annotations
