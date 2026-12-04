"""session_closeout の中継（templates/session_closeout.sh）と本体の結線の契約。GitHub には触れない。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from conftest import PLUGIN, REPO_ROOT, TEMPLATES


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "scripts" / "ci").mkdir(parents=True)
    shutil.copy(TEMPLATES / "session_closeout.sh", repo / "scripts" / "ci" / "session_closeout.sh")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/acme/widgets"], check=True)
    return repo


def _cfg(tmp_path: Path, install: Path | None) -> Path:
    cfg = tmp_path / "claude"
    (cfg / "plugins").mkdir(parents=True)
    plugins = {"dev-workflow@hayato": [{"scope": "user", "installPath": str(install)}]} if install else {}
    (cfg / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": plugins}))
    return cfg


def _run(repo: Path, cfg: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(cfg), "GH_TOKEN": "t"}
    return subprocess.run([str(repo / "scripts/ci/session_closeout.sh"), *args], capture_output=True, text=True, env=env, cwd=repo)


def test_plugin_not_installed_fails_with_install_hint(tmp_path: Path) -> None:
    proc = _run(_repo(tmp_path), _cfg(tmp_path, None))
    assert proc.returncode == 1
    assert "claude plugin install dev-workflow@hayato" in proc.stderr


def test_relay_runs_the_plugin_script_against_the_calling_repo(tmp_path: Path) -> None:
    page = tmp_path / "page.json"
    page.write_text(json.dumps({"ccr": {"data": [
        {"id": "s1", "session_status": "SESSION_STATUS_IDLE", "status_bucket": "SESSION_STATUS_BUCKET_COMPLETED",
         "tags": ["issue-4"], "title": "t",
         "session_context": {"sources": [{"git_repository": {"url": "https://github.com/acme/other"}}]}},
    ], "has_more": False, "last_id": "s1"}}))
    proc = _run(_repo(tmp_path), _cfg(tmp_path, PLUGIN), str(page), "--format", "json")
    assert proc.returncode == 0, proc.stderr
    # git remote origin が acme/widgets なので、別リポ acme/other のセッションは対象外になる。
    assert json.loads(proc.stdout)["excluded"][0]["reason"] == "別リポ（https://github.com/acme/other）のセッション"


def test_relay_keeps_cwd_so_relative_result_paths_resolve(tmp_path: Path) -> None:
    # 呼び出し側の cwd がリポの外でも、相対パスの結果ファイルを読め、対象リポは中継が渡す。
    repo = _repo(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "page.json").write_text(json.dumps({"ccr": {"data": [], "has_more": False, "last_id": None}}))
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(_cfg(tmp_path, PLUGIN)), "GH_TOKEN": "t"}
    proc = subprocess.run(
        [str(repo / "scripts/ci/session_closeout.sh"), "page.json", "--format", "json"],
        capture_output=True, text=True, env=env, cwd=elsewhere,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["bundles"] == []


def _fake_version(cfg: Path, version: str) -> Path:
    """プラグインのキャッシュに見立てた版。本体は、自分の版名と受け取った引数を出すだけのスクリプト。"""
    root = cfg / "plugins" / "cache" / "hayato" / "dev-workflow" / version
    (root / "scripts").mkdir(parents=True)
    script = root / "scripts" / "session_closeout.sh"
    script.write_text(f'#!/usr/bin/env bash\necho "{version} $*"\n')
    script.chmod(0o755)
    return root


def test_plugin_root_runs_that_version_instead_of_the_recorded_one(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    old, new = _fake_version(cfg, "old"), _fake_version(cfg, "new")
    (cfg / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"dev-workflow@hayato": [{"scope": "user", "installPath": str(old)}]}}))
    proc = _run(_repo(tmp_path), cfg, "--plugin-root", str(new), "gate", "--issue", "1")
    assert (proc.returncode, proc.stdout.strip()) == (0, "new gate --issue 1")


def test_without_plugin_root_the_recorded_version_runs(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    old, _new = _fake_version(cfg, "old"), _fake_version(cfg, "new")
    (cfg / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"dev-workflow@hayato": [{"scope": "user", "installPath": str(old)}]}}))
    proc = _run(_repo(tmp_path), cfg, "gate", "--issue", "1")
    assert (proc.returncode, proc.stdout.strip()) == (0, "old gate --issue 1")


def test_plugin_root_outside_the_cache_stops_with_exit_1(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    outside = tmp_path / "elsewhere" / "dev-workflow"
    (outside / "scripts").mkdir(parents=True)
    script = outside / "scripts" / "session_closeout.sh"
    script.write_text('#!/usr/bin/env bash\necho ran\n')
    script.chmod(0o755)
    proc = _run(_repo(tmp_path), cfg, "--plugin-root", str(outside), "gate")
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert "plugins/cache" in proc.stderr


def test_plugin_root_in_the_cache_but_not_dev_workflow_stops_with_exit_1(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    other = cfg / "plugins" / "cache" / "hayato" / "other-plugin" / "v1"
    (other / "scripts").mkdir(parents=True)
    script = other / "scripts" / "session_closeout.sh"
    script.write_text('#!/usr/bin/env bash\necho ran\n')
    script.chmod(0o755)
    proc = _run(_repo(tmp_path), cfg, "--plugin-root", str(other), "gate")
    assert (proc.returncode, proc.stdout) == (1, "")


def _stub_at(root: Path) -> Path:
    (root / "scripts").mkdir(parents=True)
    script = root / "scripts" / "session_closeout.sh"
    script.write_text('#!/usr/bin/env bash\necho ran\n')
    script.chmod(0o755)
    return root


def test_plugin_root_nested_dev_workflow_under_another_plugin_stops(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    nested = _stub_at(cfg / "plugins" / "cache" / "hayato" / "other-plugin" / "v1" / "x" / "dev-workflow" / "y")
    proc = _run(_repo(tmp_path), cfg, "--plugin-root", str(nested), "gate")
    assert (proc.returncode, proc.stdout) == (1, "")


def test_plugin_root_deeper_than_the_version_directory_stops(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, None)
    deep = _stub_at(cfg / "plugins" / "cache" / "hayato" / "dev-workflow" / "v1" / "sub" / "dir")
    proc = _run(_repo(tmp_path), cfg, "--plugin-root", str(deep), "gate")
    assert (proc.returncode, proc.stdout) == (1, "")


def test_this_repos_relay_copy_matches_the_template() -> None:
    # 写しが古いまま残ると、新しい中継の機能（--plugin-root）が効かない。ファイル同士の一致だけを見る。
    assert (REPO_ROOT / "scripts" / "ci" / "session_closeout.sh").read_bytes() == (TEMPLATES / "session_closeout.sh").read_bytes()
