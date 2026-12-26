"""hooks/impl/update-plugins.sh（本体）の検証（SessionStart でプラグイン自身を更新する hook）。中継側の検証は tests/test_relays.py。

`claude` を stub に差し替え、呼び出しの順序・ロック・fail-soft だけを見る。ネットワークには出ない。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import HOOKS

HOOK = HOOKS / "impl" / "update-plugins.sh"

STUB_CLAUDE = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_LOG}"
if [ -n "${STUB_FAIL_ON:-}" ] && [ "$*" = "${STUB_FAIL_ON}" ]; then
  exit 1
fi
exit 0
"""


def run(
    tmp_path: Path, *, with_claude: bool = True, fail_on: str = "", config: str | None = None,
    foreground: bool = True, path: str | None = None, stub: str = STUB_CLAUDE, extra_env: dict[str, str] | None = None,
    hook_input: str = "{}", script: Path = HOOK,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    project = tmp_path / "project"
    (project / "docs" / "agents").mkdir(parents=True, exist_ok=True)
    if config is not None:
        (project / "docs" / "agents" / "plugin-update.md").write_text(config, encoding="utf-8")
    log = tmp_path / "calls.log"
    if with_claude:
        stub_path = bindir / "claude"
        stub_path.write_text(stub)
        stub_path.chmod(0o755)
    env = {
        "PATH": path if path is not None else f"{bindir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(project),
        "STUB_LOG": str(log),
        "STUB_FAIL_ON": fail_on,
        "DEV_WORKFLOW_PLUGIN_UPDATE_LOCK": str(tmp_path / "update.lock"),
        "DEV_WORKFLOW_PLUGIN_UPDATE_LOG": str(tmp_path / "update.log"),
        **(extra_env or {}),
    }
    proc = subprocess.run(["bash", str(script), *(["--run"] if foreground else [])], input=hook_input, env=env, capture_output=True, text=True, check=False)
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, calls


CONFIG = """\
# 設定

## 更新するプラグイン

- `alpha-skills@alpha`
- `dev-workflow@hayato`

## 別の節

- `ignored@ignored`
"""


def test_default_updates_only_this_plugin_and_never_adds_or_installs(tmp_path: Path) -> None:
    proc, calls = run(tmp_path)
    assert proc.returncode == 0
    assert calls == ["plugin marketplace update hayato", "plugin update dev-workflow@hayato"]


def test_config_list_is_added_to_self_with_marketplaces_deduped(tmp_path: Path) -> None:
    config = CONFIG.replace("- `dev-workflow@hayato`", "- `beta-skills@alpha`")
    proc, calls = run(tmp_path, config=config)
    assert proc.returncode == 0
    assert calls == [
        "plugin marketplace update hayato",
        "plugin marketplace update alpha",
        "plugin update dev-workflow@hayato",
        "plugin update alpha-skills@alpha",
        "plugin update beta-skills@alpha",
    ]


def test_self_is_updated_even_when_config_omits_it_and_is_not_repeated(tmp_path: Path) -> None:
    _, calls = run(tmp_path, config=CONFIG)
    assert calls.count("plugin update dev-workflow@hayato") == 1
    assert calls[0] == "plugin marketplace update hayato"


def test_config_without_the_section_updates_self_only(tmp_path: Path) -> None:
    _, calls = run(tmp_path, config="# 設定\n\n## 別の節\n\n- `x@y`\n")
    assert calls == ["plugin marketplace update hayato", "plugin update dev-workflow@hayato"]


def test_marketplace_update_failure_still_updates_the_plugins(tmp_path: Path) -> None:
    proc, calls = run(tmp_path, config=CONFIG, fail_on="plugin marketplace update alpha")
    assert proc.returncode == 0
    assert calls[-2:] == ["plugin update dev-workflow@hayato", "plugin update alpha-skills@alpha"]


def test_update_failure_still_exits_zero_and_continues(tmp_path: Path) -> None:
    proc, calls = run(tmp_path, config=CONFIG, fail_on="plugin update dev-workflow@hayato")
    assert proc.returncode == 0
    assert calls[-1] == "plugin update alpha-skills@alpha"


def test_lock_fd_is_not_inherited_by_claude(tmp_path: Path) -> None:
    # claude の子が残っても flock を握り続けないこと: stub が fd 9 を開けていたら記録する。
    stub = '#!/usr/bin/env bash\n[ -e /proc/$$/fd/9 ] && echo "fd9-open" >> "${STUB_LOG}"\nexit 0\n'
    _, calls = run(tmp_path, stub=stub)
    assert "fd9-open" not in calls


def test_no_claude_cli_does_not_call_the_update(tmp_path: Path) -> None:
    proc, calls = run(tmp_path, with_claude=False)
    assert proc.returncode == 0
    assert calls == []


def test_skip_env_does_not_call_the_update(tmp_path: Path) -> None:
    proc, calls = run(tmp_path, extra_env={"DEV_WORKFLOW_SKIP_PLUGIN_UPDATE": "1"})
    assert proc.returncode == 0
    assert calls == []


def test_a_hook_run_with_the_inherited_environment_does_not_start_the_update(tmp_path: Path) -> None:
    # 新しいテストが `os.environ` を引き継いで hook を走らせても、本物の `claude plugin update` が動かないこと（#556）。
    # 偽の claude を PATH の先頭に置くので、歯止めが無くても本物は動かない。
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "claude").write_text(STUB_CLAUDE)
    (bindir / "claude").chmod(0o755)
    log = tmp_path / "calls.log"
    env = {
        **os.environ,
        "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
        "CLAUDE_PROJECT_DIR": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"),
        "STUB_LOG": str(log),
        "DEV_WORKFLOW_PLUGIN_UPDATE_LOCK": str(tmp_path / "update.lock"),
        "DEV_WORKFLOW_PLUGIN_UPDATE_LOG": str(tmp_path / "update.log"),
    }
    proc = subprocess.run(["bash", str(HOOK)], input="{}", env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    assert not log.exists(), log.read_text()


def test_second_run_is_skipped_while_lock_is_held(tmp_path: Path) -> None:
    lock = tmp_path / "update.lock"
    holder = subprocess.Popen(["flock", str(lock), "sleep", "5"])
    try:
        deadline = time.monotonic() + 5
        while not lock.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        proc, calls = run(tmp_path, extra_env={"DEV_WORKFLOW_PLUGIN_UPDATE_WAIT": "1"})
    finally:
        holder.kill()
        holder.wait()
    assert proc.returncode == 0
    assert calls == []


def test_default_mode_detaches_to_background_and_logs(tmp_path: Path) -> None:
    proc, _ = run(tmp_path, foreground=False)
    assert proc.returncode == 0
    log = tmp_path / "calls.log"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and len(log.read_text().splitlines() if log.exists() else []) < 2:
        time.sleep(0.05)
    assert log.read_text().splitlines() == ["plugin marketplace update hayato", "plugin update dev-workflow@hayato"]
    assert "背景で起動" in proc.stderr


def test_without_setsid_nothing_is_started_and_exit_is_zero(tmp_path: Path) -> None:
    # PATH を claude の stub と bash だけにする（setsid の無い環境）。
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("bash", "dirname", "awk"):
        os.symlink(shutil.which(name) or "", bindir / name)
    proc, calls = run(tmp_path, foreground=False, path=str(bindir))
    assert proc.returncode == 0
    assert calls == []
    assert "setsid が無い" in proc.stderr


def test_hooks_json_registers_session_start() -> None:
    hooks = json.loads((HOOKS / "hooks.json").read_text())["hooks"]
    assert [e["matcher"] for e in hooks["SessionStart"]] == ["startup", "compact"]
    commands = [h["command"] for entry in hooks["SessionStart"] for h in entry["hooks"]]
    assert commands == ["${CLAUDE_PLUGIN_ROOT}/hooks/update-plugins.sh"] * 2
    assert os.access(HOOK, os.X_OK)


# --- #234: 起動時の版が更新で古くなったら、新しい版を読むよう文脈で知らせる -------------------------
#
# クラウドの Setup script の結果はキャッシュされるので、セッションは古い版で起動しうる。プラグインの
# 読み込みはこの hook より前に終わるため、更新しても今のプロセスは古い版（CLAUDE_PLUGIN_ROOT）を読み続ける。
# hook は更新を待ってから、読み込んだ版と installed_plugins.json の installPath を比べ、違えば
# SessionStart の additionalContext で新しい版の置き場所を渡す。

OLD_ROOT_NAME = "old-version"
NEW_ROOT_NAME = "new-version"

# `plugin update dev-workflow@hayato` で installPath を新しい版へ書き換える stub（実物の update と同じ効果）。
UPDATING_STUB = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_LOG}"
[ -n "${STUB_SLEEP:-}" ] && sleep "${STUB_SLEEP}"
if [ "$*" = "plugin update dev-workflow@hayato" ] && [ -n "${STUB_NEW_ROOT:-}" ]; then
  mkdir -p "${STUB_NEW_ROOT}/skills"
  printf '{"version":2,"plugins":{"dev-workflow@hayato":[{"scope":"user","installPath":"%s"}]}}' "${STUB_NEW_ROOT}" \\
    > "${CLAUDE_CONFIG_DIR}/plugins/installed_plugins.json"
fi
exit 0
"""


def run_session_start(
    tmp_path: Path, *, update_to: str | None, wait: str = "10", sleep: str = "",
    hook_input: str = "{}", script: Path = HOOK, extra_env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    cfg = tmp_path / "cfg"
    cache = cfg / "plugins" / "cache" / "hayato" / "dev-workflow"
    old_root = cache / OLD_ROOT_NAME
    (old_root / "skills").mkdir(parents=True)
    (cfg / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"dev-workflow@hayato": [{"scope": "user", "installPath": str(old_root)}]}}),
    )
    new_root = cache / (update_to or OLD_ROOT_NAME)
    proc, _ = run(
        tmp_path, foreground=False, stub=UPDATING_STUB,
        extra_env={
            "CLAUDE_CONFIG_DIR": str(cfg),
            "CLAUDE_PLUGIN_ROOT": str(old_root),
            "STUB_NEW_ROOT": str(new_root) if update_to else "",
            "STUB_SLEEP": sleep,
            "DEV_WORKFLOW_PLUGIN_UPDATE_WAIT": wait,
            **(extra_env or {}),
        },
        hook_input=hook_input, script=script,
    )
    return proc, old_root, new_root


def additional_context(proc: subprocess.CompletedProcess[str]) -> str | None:
    if not proc.stdout.strip():
        return None
    out = json.loads(proc.stdout)
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    return out["hookSpecificOutput"]["additionalContext"]


def test_stale_loaded_version_is_told_where_the_updated_version_is(tmp_path: Path) -> None:
    proc, old_root, new_root = run_session_start(tmp_path, update_to=NEW_ROOT_NAME)
    assert proc.returncode == 0
    context = additional_context(proc)
    assert context is not None
    assert str(old_root) in context
    assert f"{new_root}/skills/" in context


def test_up_to_date_loaded_version_adds_no_context(tmp_path: Path) -> None:
    proc, _, _ = run_session_start(tmp_path, update_to=None)
    assert proc.returncode == 0
    assert additional_context(proc) is None


def test_update_that_outlasts_the_wait_adds_no_context_and_does_not_block(tmp_path: Path) -> None:
    started = time.monotonic()
    proc, _, _ = run_session_start(tmp_path, update_to=NEW_ROOT_NAME, wait="1", sleep="3")
    assert proc.returncode == 0
    assert time.monotonic() - started < 2.5
    assert additional_context(proc) is None


def test_while_another_update_holds_the_lock_it_waits_for_it_and_then_notifies(tmp_path: Path) -> None:
    # 並行セッションの更新がロックを握っている。相手が installPath を新しい版にしてロックを放したら、
    # 自分では更新せずに比べて知らせる（ロックが取れないまま「終わった」と取り違えない）。
    cfg = tmp_path / "cfg"
    new_root = cfg / "plugins" / "cache" / "hayato" / "dev-workflow" / NEW_ROOT_NAME
    lock = tmp_path / "update.lock"
    other = (
        f'sleep 1; mkdir -p "{new_root}/skills"; '
        f"printf '%s' '{json.dumps({'version': 2, 'plugins': {'dev-workflow@hayato': [{'scope': 'user', 'installPath': str(new_root)}]}})}' "
        f'> "{cfg}/plugins/installed_plugins.json"'
    )
    (cfg / "plugins").mkdir(parents=True)
    holder = subprocess.Popen(["flock", str(lock), "bash", "-c", other])
    try:
        deadline = time.monotonic() + 5
        while not lock.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        proc, _, _ = run_session_start(tmp_path, update_to=None, wait="10")
    finally:
        holder.wait(timeout=10)
    calls = (tmp_path / "calls.log").read_text().splitlines() if (tmp_path / "calls.log").exists() else []
    assert proc.returncode == 0
    assert calls == []
    context = additional_context(proc)
    assert context is not None
    assert f"{new_root}/skills/" in context


def test_lock_held_past_the_wait_adds_no_context(tmp_path: Path) -> None:
    # 別の更新が installPath を新しい版にしたあと、ロックを握ったまま終わらない。時間切れを「更新完了」と
    # 扱うと版の食い違いの通知が出るので、通知が出ないことで見分ける。
    install(tmp_path, NEW_ROOT_NAME)
    # 親が完了印を見る間隔（`sleep 0.1`）だけを伸ばし、子のロック待ち（1 秒）より親の待ちを確実に長くする。
    (tmp_path / "bin").mkdir()
    slow_sleep = tmp_path / "bin" / "sleep"
    slow_sleep.write_text('#!/bin/sh\n[ "$1" = 0.1 ] && set -- 0.3\nexec /bin/sleep "$@"\n')
    slow_sleep.chmod(0o755)
    lock = tmp_path / "update.lock"
    holder = subprocess.Popen(["flock", str(lock), "sleep", "5"])
    try:
        deadline = time.monotonic() + 5
        while not lock.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
        proc, _ = run(
            tmp_path, foreground=False,
            extra_env={"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"), "CLAUDE_PLUGIN_ROOT": str(version_root(tmp_path, OLD_ROOT_NAME)),
                       "DEV_WORKFLOW_PLUGIN_UPDATE_WAIT": "1"},
        )
    finally:
        holder.kill()
        holder.wait()
    assert proc.returncode == 0
    assert additional_context(proc) is None


def test_compact_renotifies_without_updating(tmp_path: Path) -> None:
    # 起動時の通知は compact で文脈から消えうるので、compact では比べて知らせ直す。更新はしない。
    old_root = version_root(tmp_path, OLD_ROOT_NAME)
    new_root = install(tmp_path, NEW_ROOT_NAME)
    proc, calls = run(
        tmp_path, foreground=False, hook_input='{"source": "compact"}',
        extra_env={"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"), "CLAUDE_PLUGIN_ROOT": str(old_root)},
    )
    assert proc.returncode == 0
    assert calls == []
    context = additional_context(proc)
    assert context is not None
    assert f"{new_root}/skills/" in context


def test_notice_names_the_same_root_the_relay_resolved(tmp_path: Path) -> None:
    # installPath の引き方は、中継（生成物）と本体の notify_if_stale に 1 つずつある。
    # このプロジェクト向けの記録と user スコープの記録が食い違う installed_plugins.json を、中継を通して解かせる。
    # 中継が選んだ版の本体が走り、その本体の通知が自分の置き場所（中継が選んだ版）を名指すことを確かめる。
    cfg = tmp_path / "cfg"
    cache = cfg / "plugins" / "cache" / "hayato" / "dev-workflow"
    project = tmp_path / "project"
    roots = {name: cache / name for name in ("project-version", "user-version", OLD_ROOT_NAME)}
    for root in roots.values():
        (root / "hooks" / "impl").mkdir(parents=True)
        (root / "skills").mkdir()
        body = root / "hooks" / "impl" / "update-plugins.sh"
        # どの版の本体が走ったかを記録してから、本物の本体へ渡す。
        body.write_text(f'#!/bin/bash\necho "body:{root.name}" >> "${{STUB_LOG}}"\nexec bash "{HOOK}" "$@"\n')
        body.chmod(0o755)
    os.utime(roots[OLD_ROOT_NAME] / "skills", (IMPORTED_AT[OLD_ROOT_NAME],) * 2)
    relay = HOOKS / "update-plugins.sh"
    (cfg / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"dev-workflow@hayato": [
        {"scope": "user", "installPath": str(roots["user-version"])},
        {"scope": "project", "projectPath": str(project), "installPath": str(roots["project-version"])},
    ]}}))
    proc, calls = run(
        tmp_path, foreground=False, hook_input='{"source": "compact"}', script=relay,
        extra_env={"CLAUDE_CONFIG_DIR": str(cfg), "CLAUDE_PLUGIN_ROOT": str(roots[OLD_ROOT_NAME])},
    )
    assert proc.returncode == 0
    assert calls == ["body:project-version"]
    context = additional_context(proc)
    assert context is not None
    assert f"{roots['project-version']}/skills/" in context
    assert str(roots["user-version"]) not in context


# --- #269: ccw-dispatch.md があるリポでは、作業の依頼を子セッションへ dispatch する規則を差し込む -----------

DISPATCH_RULE_MARK = "create-ccw-session スキルの「親の入口」"
DISPATCH_RULE = (
    "このリポは作業を子セッションへ dispatch する運用です（docs/agents/ccw-dispatch.md）。"
    "ファイル（コード・文書・設定）を変える依頼は、自分で始めず、create-ccw-session スキルの「親の入口」に従う"
    "（issue を確かめ、無ければ起票 → フロー案 → オーナー承認 → dispatch）。"
    "質問・調査・issue やラベルの操作、オーナーが「ここでやって」と言った作業は、そのままやってよい。"
    "最初の依頼が「issue #N / PR #N に取り組む。Skill ツールで〜を発動する」なら、あなたは dispatch された子なので、この規則には従わない。"
)


def enable_dispatch(tmp_path: Path) -> None:
    agents = tmp_path / "project" / "docs" / "agents"
    agents.mkdir(parents=True, exist_ok=True)
    (agents / "ccw-dispatch.md").write_text("# CCW 払い出し\n", encoding="utf-8")


def test_repo_with_ccw_dispatch_config_gets_the_dispatch_rule(tmp_path: Path) -> None:
    enable_dispatch(tmp_path)
    proc, _, _ = run_session_start(tmp_path, update_to=None)
    assert proc.returncode == 0
    context = additional_context(proc)
    assert context is not None
    assert context == DISPATCH_RULE


def test_dispatch_rule_is_given_again_after_compact(tmp_path: Path) -> None:
    enable_dispatch(tmp_path)
    proc, _, _ = run_session_start(tmp_path, update_to=None, hook_input='{"source":"compact"}')
    context = additional_context(proc)
    assert context is not None and DISPATCH_RULE_MARK in context


def test_dispatch_rule_and_stale_version_notice_arrive_in_one_context(tmp_path: Path) -> None:
    enable_dispatch(tmp_path)
    proc, old_root, new_root = run_session_start(tmp_path, update_to=NEW_ROOT_NAME)
    context = additional_context(proc)
    assert context is not None
    assert DISPATCH_RULE_MARK in context
    assert str(old_root) in context and f"{new_root}/skills/" in context


def test_dispatch_rule_is_given_even_when_the_update_outlasts_the_wait(tmp_path: Path) -> None:
    enable_dispatch(tmp_path)
    proc, _, _ = run_session_start(tmp_path, update_to=NEW_ROOT_NAME, wait="1", sleep="3")
    context = additional_context(proc)
    assert context is not None and DISPATCH_RULE_MARK in context


def test_dispatch_rule_is_given_when_plugin_update_is_skipped(tmp_path: Path) -> None:
    enable_dispatch(tmp_path)
    proc, _, _ = run_session_start(tmp_path, update_to=None, extra_env={"DEV_WORKFLOW_SKIP_PLUGIN_UPDATE": "1"})
    context = additional_context(proc)
    assert context is not None and DISPATCH_RULE_MARK in context


FENCED_CONFIG = """\
## 更新するプラグイン

- `alpha-skills@alpha`

```markdown
## 更新するプラグイン
- `evil@m2`
```

- `beta-skills@alpha`
"""


def test_a_bullet_in_a_code_fence_is_example_code_and_is_not_updated(tmp_path: Path) -> None:
    _, calls = run(tmp_path, config=FENCED_CONFIG)
    assert "plugin update evil@m2" not in calls
    assert calls[-2:] == ["plugin update alpha-skills@alpha", "plugin update beta-skills@alpha"]


def test_a_bullet_that_is_not_plugin_at_marketplace_is_not_updated(tmp_path: Path) -> None:
    _, calls = run(tmp_path, config="## 更新するプラグイン\n\n- `no-at-sign`\n- `a b@c`\n- `ok@m`\n")
    assert calls[-1] == "plugin update ok@m" and "plugin update no-at-sign" not in calls


def test_without_python3_only_this_plugin_is_updated(tmp_path: Path) -> None:
    """読み取りが動かないときは「設定が無いとき」と同じ側（自分自身だけ更新）に倒す。"""
    bindir = tmp_path / "pybin"
    bindir.mkdir()
    for tool in ("bash", "env", "sh", "dirname", "cat", "sed", "grep", "jq", "flock", "setsid", "sleep", "date", "mkdir", "tr", "head"):
        if found := shutil.which(tool):
            (bindir / tool).symlink_to(found)
    (tmp_path / "bin").mkdir()
    proc, calls = run(tmp_path, config=CONFIG, path=f"{tmp_path / 'bin'}:{bindir}")
    assert proc.returncode == 0
    assert calls == ["plugin marketplace update hayato", "plugin update dev-workflow@hayato"]


# --- #242: `dev-workflow:*` のスキルの発動でも、版の食い違いを調べて知らせる --------------------------------
#
# 入口は PostToolUse の Skill に登録済みの hook（本体 tdd-seam-policy.sh）。stdin は Claude Code が渡す JSON。

SKILL_HOOK = HOOKS / "impl" / "tdd-seam-policy.sh"


# 版を取り込んだ時刻（`skills` の更新時刻）。テストが版を置く順に左右されないように固定する。
IMPORTED_AT = {OLD_ROOT_NAME: 1_000_000, NEW_ROOT_NAME: 2_000_000, "newer-version": 3_000_000}


def version_root(tmp_path: Path, name: str) -> Path:
    root = tmp_path / "cfg" / "plugins" / "cache" / "hayato" / "dev-workflow" / name
    if not (root / "skills").exists():
        (root / "skills").mkdir(parents=True)
        os.utime(root / "skills", (IMPORTED_AT[name], IMPORTED_AT[name]))
    return root


def install(tmp_path: Path, name: str) -> Path:
    """installed_plugins.json の installPath を版 `name` にする（`plugin update` が済んだ状態）。"""
    root = version_root(tmp_path, name)
    (tmp_path / "cfg" / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"dev-workflow@hayato": [{"scope": "user", "installPath": str(root)}]}}),
    )
    return root


def fire_skill(
    tmp_path: Path, *, loaded: str | Path = OLD_ROOT_NAME, skill: str = "dev-workflow:ready-merge", session: str = "s1",
    extra_env: dict[str, str] | None = None,
) -> str | None:
    """版 `loaded` を読み込んだプロセスで Skill を発動し、差し込まれた文を返す（出なければ None）。"""
    proc, _ = run(
        tmp_path, foreground=False, stub=UPDATING_STUB, script=SKILL_HOOK,
        hook_input=json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Skill", "session_id": session,
                               "tool_input": {"skill": skill}}),
        extra_env={
            "CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"),
            "CLAUDE_PLUGIN_ROOT": str(loaded if isinstance(loaded, Path) else version_root(tmp_path, loaded)),
            "TMPDIR": str(tmp_path),
            **(extra_env or {}),
        },
    )
    assert proc.returncode == 0, proc.stderr
    if not proc.stdout.strip():
        return None
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse"
    return out["additionalContext"]


def test_skill_invocation_tells_a_stale_process_where_the_installed_version_is(tmp_path: Path) -> None:
    new_root = install(tmp_path, NEW_ROOT_NAME)
    context = fire_skill(tmp_path)
    assert context is not None
    assert str(version_root(tmp_path, OLD_ROOT_NAME)) in context
    assert f"{new_root}/skills/" in context


def test_the_same_version_is_told_once_per_session(tmp_path: Path) -> None:
    install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is not None
    assert fire_skill(tmp_path) is None
    assert fire_skill(tmp_path, session="s2") is not None


def test_up_to_date_loaded_version_adds_no_context_on_skill_invocation(tmp_path: Path) -> None:
    install(tmp_path, OLD_ROOT_NAME)
    assert fire_skill(tmp_path) is None


def test_a_newer_version_after_a_notice_replaces_the_one_told_before(tmp_path: Path) -> None:
    told = install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is not None
    newer = install(tmp_path, "newer-version")
    context = fire_skill(tmp_path)
    assert context is not None
    assert f"前に正とした版（{told}）は無効" in context
    assert f"今回の版（{newer}）を正とする" in context
    assert f"{newer}/skills/" in context
    assert fire_skill(tmp_path) is None


def test_after_a_notice_a_process_that_caught_up_is_still_told_the_current_version(tmp_path: Path) -> None:
    # 再開で読み込んだ版が installPath に追いついても、前の通知は文脈に残って古い版を指し続ける。
    told = install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is not None
    newer = install(tmp_path, "newer-version")
    context = fire_skill(tmp_path, loaded="newer-version")
    assert context is not None
    assert f"前に正とした版（{told}）は無効" in context
    assert f"今回の版（{newer}）を正とする" in context


# --- #242: 起動時と compact の知らせと、Skill 発動時の知らせの関係 ------------------------------------------


def session_start(tmp_path: Path, source: str, *, session: str = "s1") -> str | None:
    """版 OLD_ROOT_NAME を読み込んだプロセスの SessionStart。更新の stub は何も入れ替えない。"""
    proc, _ = run(
        tmp_path, foreground=False, stub=UPDATING_STUB,
        hook_input=json.dumps({"hook_event_name": "SessionStart", "source": source, "session_id": session}),
        extra_env={
            "CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"),
            "CLAUDE_PLUGIN_ROOT": str(version_root(tmp_path, OLD_ROOT_NAME)),
            "TMPDIR": str(tmp_path),
        },
    )
    assert proc.returncode == 0, proc.stderr
    return additional_context(proc)


def test_the_version_told_at_startup_is_not_told_again_on_skill_invocation(tmp_path: Path) -> None:
    install(tmp_path, NEW_ROOT_NAME)
    assert session_start(tmp_path, "startup") is not None
    assert fire_skill(tmp_path) is None


def test_a_version_told_only_by_compact_does_not_count_as_told(tmp_path: Path) -> None:
    told = install(tmp_path, NEW_ROOT_NAME)
    assert session_start(tmp_path, "startup") is not None
    newer = install(tmp_path, "newer-version")
    assert session_start(tmp_path, "compact") is not None
    assert session_start(tmp_path, "compact") is not None
    context = fire_skill(tmp_path)
    assert context is not None
    assert f"前に正とした版（{told}）は無効" in context
    assert f"今回の版（{newer}）を正とする" in context


# --- #242: Skill の発動で更新を背景で走らせ、結果は次の発動で比べる ------------------------------------------


def wait_until_installed(tmp_path: Path, root: Path) -> None:
    installed = tmp_path / "cfg" / "plugins" / "installed_plugins.json"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and str(root) not in installed.read_text():
        time.sleep(0.05)
    assert str(root) in installed.read_text()


def test_a_version_fetched_by_the_background_update_is_told_on_the_next_invocation(tmp_path: Path) -> None:
    install(tmp_path, OLD_ROOT_NAME)
    new_root = tmp_path / "cfg" / "plugins" / "cache" / "hayato" / "dev-workflow" / NEW_ROOT_NAME
    update = {"STUB_NEW_ROOT": str(new_root)}
    assert fire_skill(tmp_path, extra_env=update) is None
    wait_until_installed(tmp_path, new_root)
    context = fire_skill(tmp_path, extra_env=update)
    assert context is not None
    assert f"{new_root}/skills/" in context


def test_skill_invocation_does_not_wait_for_the_update(tmp_path: Path) -> None:
    install(tmp_path, OLD_ROOT_NAME)
    started = time.monotonic()
    fire_skill(tmp_path, extra_env={"STUB_SLEEP": "3"})
    assert time.monotonic() - started < 2.5


def test_skip_env_neither_updates_nor_notifies_on_skill_invocation(tmp_path: Path) -> None:
    install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path, extra_env={"DEV_WORKFLOW_SKIP_PLUGIN_UPDATE": "1"}) is None
    time.sleep(0.5)  # 背景で起動していれば、この間に stub が呼び出しを記録する
    assert not (tmp_path / "calls.log").exists()


def test_other_skills_neither_update_nor_notify(tmp_path: Path) -> None:
    install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path, skill="mattpocock-skills:code-review") is None
    time.sleep(0.5)
    assert not (tmp_path / "calls.log").exists()


# --- #619: installPath の版が読み込んだ版より前に取り込まれたものなら、正とは言わない ----------------------------


def test_an_installed_version_older_than_the_loaded_one_is_not_told(tmp_path: Path) -> None:
    install(tmp_path, OLD_ROOT_NAME)
    assert fire_skill(tmp_path, loaded=NEW_ROOT_NAME) is None


def test_an_installed_version_marked_as_orphaned_is_not_told(tmp_path: Path) -> None:
    # `.orphaned_at` は、Claude Code が別の版に置き換えた版に付ける印。
    (install(tmp_path, NEW_ROOT_NAME) / ".orphaned_at").write_text("0")
    assert fire_skill(tmp_path) is None


def assert_only_says_they_differ(context: str | None, loaded: Path, installed: Path) -> None:
    assert context is not None
    assert str(loaded) in context and str(installed) in context
    assert "どちらが新しいかは分からない" in context
    assert "正とする版は変えない" in context
    assert "を正とする。" not in context
    assert f"{installed}/skills/" not in context


@pytest.mark.parametrize("loaded_has_skills", [True, False], ids=["same-time", "loaded-gone"])
def test_when_the_order_is_unknown_only_the_difference_is_told_once(tmp_path: Path, loaded_has_skills: bool) -> None:
    installed = install(tmp_path, NEW_ROOT_NAME)
    loaded = version_root(tmp_path, OLD_ROOT_NAME)
    if loaded_has_skills:
        os.utime(loaded / "skills", (IMPORTED_AT[NEW_ROOT_NAME],) * 2)
    else:
        os.utime(installed / "skills", (1, 1))  # 消えた側を「古い」と読まないことを、相手の時刻が最小でも確かめる
        (loaded / "skills").rmdir()
    assert_only_says_they_differ(fire_skill(tmp_path, loaded=loaded), loaded, installed)
    assert fire_skill(tmp_path, loaded=loaded) is None


# 知らせた版の記録をまたぐ場合。


def test_an_installed_version_that_went_back_behind_the_told_one_is_not_told(tmp_path: Path) -> None:
    install(tmp_path, "newer-version")
    assert fire_skill(tmp_path) is not None
    install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is None


def test_a_loaded_version_newer_than_the_told_one_takes_back_the_notice(tmp_path: Path) -> None:
    # 再開で、前に正とした版（installPath のまま）より後の版が読み込まれた。前の通知は文脈に残っている。
    told = install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is not None
    context = fire_skill(tmp_path, loaded="newer-version")
    assert context is not None
    newer = version_root(tmp_path, "newer-version")
    assert f"前に正とした版（{told}）は無効" in context
    assert f"今回の版（{newer}）を正とする" in context
    assert f"{newer}/skills/" in context
    assert fire_skill(tmp_path, loaded="newer-version") is None


def test_an_orphaned_installed_version_still_lets_a_newer_loaded_one_take_back_the_notice(tmp_path: Path) -> None:
    told = install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is not None
    (told / ".orphaned_at").write_text("0")
    context = fire_skill(tmp_path, loaded="newer-version")
    assert context is not None
    newer = version_root(tmp_path, "newer-version")
    assert f"前に正とした版（{told}）は無効" in context
    assert f"今回の版（{newer}）を正とする" in context


def test_a_newer_installed_version_is_told_even_if_the_told_one_is_gone(tmp_path: Path) -> None:
    told = install(tmp_path, NEW_ROOT_NAME)
    assert fire_skill(tmp_path) is not None
    shutil.rmtree(told)
    newer = install(tmp_path, "newer-version")
    context = fire_skill(tmp_path)
    assert context is not None
    assert f"今回の版（{newer}）を正とする" in context


def test_compact_renotifies_the_told_version_when_the_installed_one_went_back(tmp_path: Path) -> None:
    told = install(tmp_path, "newer-version")
    assert session_start(tmp_path, "startup") is not None
    back = install(tmp_path, NEW_ROOT_NAME)
    context = session_start(tmp_path, "compact")
    assert context is not None
    assert f"{told}/skills/" in context
    assert str(back) not in context
