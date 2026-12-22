"""中継スクリプトの生成器 scripts/relays/gen.py を、コマンドとして実行して確かめる。

この PR では今のバイト列を完全に再現する（正規化は後続）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO_ROOT
from relays import RELAYS

GEN = REPO_ROOT / "scripts" / "relays" / "gen.py"
OUTPUTS = [out for relay in RELAYS for out in relay["outputs"]]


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


def test_outputs_do_not_depend_on_the_plugin_body(tmp_path: Path) -> None:
    """サブコマンドを足しても中継が変わらない: 生成器だけを写し、本体が無い場所で生成しても、同じバイト列になる。"""
    copied = tmp_path / "scripts" / "relays"
    shutil.copytree(GEN.parent, copied, ignore=shutil.ignore_patterns("__pycache__"))
    out = tmp_path / "out"
    result = subprocess.run(
        [sys.executable, "-I", str(copied / GEN.name), "--root", str(out)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert [rel for rel in OUTPUTS if (out / rel).read_bytes() != (REPO_ROOT / rel).read_bytes()] == []


def test_hook_relays_are_identical_so_adding_a_hook_rewrites_no_other_relay(tmp_path: Path) -> None:
    assert run_gen("--root", str(tmp_path)).returncode == 0
    relays = sorted((tmp_path / "plugins" / "dev-workflow" / "hooks").glob("*.sh"))
    assert len(relays) >= 2
    assert len({p.read_bytes() for p in relays}) == 1
