"""hooks/<名前>.sh（中継）の検証。判断 #63。

hook のプロセスは起動時の版のまま動き続ける。中継は、そのとき installed_plugins.json が指す版の
hooks/impl/<名前>.sh を exec する。旧版・新版の置き場所を一時ディレクトリに作り、実行して確かめる。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import HOOKS

NAMES = ("update-plugins.sh", "deny-mattpocock-implement.sh", "pr-review-dispatch.sh", "tdd-seam-policy.sh")
PLUGIN_KEY = "dev-workflow@hayato"

STUB = """#!/bin/bash
echo "{label} stdin=$(cat) args=$*"
echo "{label} err" >&2
exit {code}
"""


def make_version(root: Path, label: str, *, code: int = 0, with_impl: bool = True, relays: bool = False) -> Path:
    (root / "hooks" / "impl").mkdir(parents=True, exist_ok=True)
    if relays:
        for name in NAMES:
            shutil.copy(HOOKS / name, root / "hooks" / name)
    if with_impl:
        for name in NAMES:
            stub = root / "hooks" / "impl" / name
            stub.write_text(STUB.format(label=label, code=code))
            stub.chmod(0o755)
    return root


def write_installed(config_dir: Path, entries: list[dict[str, object]]) -> None:
    (config_dir / "plugins").mkdir(parents=True, exist_ok=True)
    (config_dir / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {PLUGIN_KEY: entries}}))


def run_relay(old: Path, name: str, config_dir: Path, *, stdin: str = "{}", env_path: str | None = None,
              extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(config_dir), "CLAUDE_PLUGIN_ROOT": str(old)}
    if env_path is not None:
        env["PATH"] = env_path
    env.update(extra_env or {})
    return subprocess.run(["bash", str(old / "hooks" / name)], input=stdin, capture_output=True, text=True, check=False, env=env)


@pytest.fixture
def versions(tmp_path: Path) -> tuple[Path, Path, Path]:
    old = make_version(tmp_path / "old", "OLD", relays=True)
    new = make_version(tmp_path / "new", "NEW")
    cfg = tmp_path / "cfg"
    write_installed(cfg, [{"scope": "user", "installPath": str(new), "version": "2"}])
    return old, new, cfg


@pytest.mark.parametrize("name", NAMES)
def test_runs_the_installed_versions_body(versions: tuple[Path, Path, Path], name: str) -> None:
    old, _, cfg = versions
    proc = run_relay(old, name, cfg, stdin='{"a":1}')
    assert proc.returncode == 0
    assert proc.stdout.strip() == 'NEW stdin={"a":1} args='


def test_exit_code_and_stderr_pass_through(tmp_path: Path) -> None:
    # deny hook は stderr の文言でモデルに理由を伝えるので、終了コードと一緒に素通しを確かめる。
    old = make_version(tmp_path / "old", "OLD", relays=True)
    new = make_version(tmp_path / "new", "NEW", code=2)
    cfg = tmp_path / "cfg"
    write_installed(cfg, [{"scope": "user", "installPath": str(new)}])
    proc = run_relay(old, "deny-mattpocock-implement.sh", cfg)
    assert proc.returncode == 2
    assert proc.stderr.strip() == "NEW err"


def test_prefers_project_scope_install_for_this_project(tmp_path: Path) -> None:
    old = make_version(tmp_path / "old", "OLD", relays=True)
    user = make_version(tmp_path / "user", "USER")
    proj = make_version(tmp_path / "proj", "PROJ")
    cfg = tmp_path / "cfg"
    project_dir = tmp_path / "work"
    project_dir.mkdir()
    write_installed(cfg, [
        {"scope": "user", "installPath": str(user)},
        {"scope": "project", "projectPath": str(project_dir), "installPath": str(proj)},
    ])
    proc = run_relay(old, "pr-review-dispatch.sh", cfg, extra_env={"CLAUDE_PROJECT_DIR": str(project_dir)})
    assert proc.stdout.startswith("PROJ ")


def _fresh(tmp_path: Path) -> tuple[Path, Path]:
    return make_version(tmp_path / "old", "OLD", relays=True), tmp_path / "cfg"


def _no_installed_json(tmp_path: Path) -> tuple[Path, Path]:
    return _fresh(tmp_path)


def _garbage_json(tmp_path: Path) -> tuple[Path, Path]:
    old, cfg = _fresh(tmp_path)
    (cfg / "plugins").mkdir(parents=True)
    (cfg / "plugins" / "installed_plugins.json").write_text("{not json")
    return old, cfg


def _plugin_not_listed(tmp_path: Path) -> tuple[Path, Path]:
    old, cfg = _fresh(tmp_path)
    write_installed(cfg, [])
    return old, cfg


def _install_path_missing(tmp_path: Path) -> tuple[Path, Path]:
    old, cfg = _fresh(tmp_path)
    write_installed(cfg, [{"scope": "user", "installPath": str(tmp_path / "does-not-exist")}])
    return old, cfg


def _no_body_in_new_version(tmp_path: Path) -> tuple[Path, Path]:
    old, cfg = _fresh(tmp_path)
    write_installed(cfg, [{"scope": "user", "installPath": str(make_version(tmp_path / "new", "NEW", with_impl=False))}])
    return old, cfg


def _body_not_executable(tmp_path: Path) -> tuple[Path, Path]:
    old, cfg = _fresh(tmp_path)
    new = make_version(tmp_path / "new", "NEW")
    for name in NAMES:
        (new / "hooks" / "impl" / name).chmod(0o644)
    write_installed(cfg, [{"scope": "user", "installPath": str(new)}])
    return old, cfg


# 新しい版の本体を呼べない状態。ケース名 → 組み立て（使う 1 件だけ組み立てる）。
BROKEN_CASES = {
    "no-installed-json": _no_installed_json,
    "garbage-json": _garbage_json,
    "plugin-not-listed": _plugin_not_listed,
    "install-path-missing": _install_path_missing,
    "no-body-in-new-version": _no_body_in_new_version,
    "body-not-executable": _body_not_executable,
}


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("case", BROKEN_CASES)
def test_falls_back_to_the_same_versions_body(tmp_path: Path, case: str, name: str) -> None:
    old, cfg = BROKEN_CASES[case](tmp_path)
    proc = run_relay(old, name, cfg, stdin='{"a":1}')
    assert proc.returncode == 0
    assert proc.stdout.strip() == 'OLD stdin={"a":1} args='


@pytest.mark.parametrize("name", NAMES)
def test_falls_back_when_jq_is_missing(versions: tuple[Path, Path, Path], tmp_path: Path, name: str) -> None:
    old, _, cfg = versions
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("bash", "cat"):
        found = shutil.which(tool)
        assert found
        (bindir / tool).symlink_to(found)
    proc = run_relay(old, name, cfg, stdin='{"a":1}', env_path=str(bindir))
    assert proc.returncode == 0
    assert proc.stdout.strip() == 'OLD stdin={"a":1} args='


def test_new_body_reads_its_own_files_not_claude_plugin_root(tmp_path: Path) -> None:
    # CLAUDE_PLUGIN_ROOT は、旧版のプロセスでは旧版の場所を指したまま。本体は自分の置き場所の周りを読む。
    real_plugin = HOOKS.parent
    old = tmp_path / "old"
    new = tmp_path / "new"
    for root in (old, new):
        shutil.copytree(real_plugin, root, ignore=shutil.ignore_patterns("__pycache__"))
    cfg = tmp_path / "cfg"
    write_installed(cfg, [{"scope": "user", "installPath": str(new)}])
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "claude/issue-63", str(repo)], check=True)
    payload = json.dumps({"tool_input": {"skill": "mattpocock-skills:tdd"}, "cwd": str(repo)})
    proc = run_relay(old, "tdd-seam-policy.sh", cfg, stdin=payload)
    ctx = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
    assert str(new / "skills" / "create-ccw-session" / "child-tdd-seam.md") in ctx
    assert str(new / "skills" / "review-dialogue" / "standards.md") in ctx
    assert str(old) not in ctx
