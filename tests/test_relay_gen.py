"""中継スクリプトの生成器 scripts/relays/gen.py を、コマンドとして実行して確かめる。

この PR では今のバイト列を完全に再現する（正規化は後続）。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO_ROOT

GEN = REPO_ROOT / "scripts" / "relays" / "gen.py"
OUTPUTS = [
    *(f"plugins/dev-workflow/hooks/{n}.sh" for n in (
        "update-plugins", "deny-mattpocock-implement", "pr-review-dispatch", "tdd-seam-policy")),
    *(f"plugins/dev-workflow/templates/{n}.sh" for n in ("ready_wait_merge", "session_closeout")),
    *(f"scripts/ci/{n}.sh" for n in ("ready_wait_merge", "session_closeout")),
]


def run_gen(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(GEN), *args], capture_output=True, text=True, check=False
    )


def test_check_passes_on_committed_outputs() -> None:
    result = run_gen("--check")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("rel", OUTPUTS)
def test_generate_reproduces_committed_bytes(tmp_path: Path, rel: str) -> None:
    result = run_gen("--root", str(tmp_path))
    assert result.returncode == 0, result.stderr
    out = tmp_path / rel
    assert out.read_bytes() == (REPO_ROOT / rel).read_bytes()
    assert os.access(out, os.X_OK)


def test_check_fails_when_an_output_drifted(tmp_path: Path) -> None:
    assert run_gen("--root", str(tmp_path)).returncode == 0
    drifted = tmp_path / OUTPUTS[0]
    drifted.write_bytes(drifted.read_bytes() + b"# drift\n")
    result = run_gen("--check", "--root", str(tmp_path))
    assert result.returncode == 1
    assert OUTPUTS[0] in result.stderr


def test_check_fails_when_an_output_is_missing(tmp_path: Path) -> None:
    assert run_gen("--root", str(tmp_path)).returncode == 0
    (tmp_path / OUTPUTS[-1]).unlink()
    assert run_gen("--check", "--root", str(tmp_path)).returncode == 1
