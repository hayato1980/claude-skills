"""check_relays.py: 利用側リポの scripts/ci/ の中継の写しが、プラグインのテンプレートと一致しているか。

動きに関わる行が違う写し・実行権限無しの写しは ::error を出して終了コード 1。
コメント・空行だけが違う写しは ::warning で 0。一致・無い・ignore は 0。
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from fake_github import Response as ApiResponse
from fake_github import serve_handler, serve_routes

SCRIPT = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "check_relays.py"
NAMES = ("ready_wait_merge.sh", "session_closeout.sh")
OFFLINE_API = "http://127.0.0.1:9"  # 何も待ち受けていない。テストは本物の GitHub に触れない。
TEMPLATE_PATH = "plugins/dev-workflow/templates/session_closeout.sh"
RAW = "https://raw.githubusercontent.com/hayato1980/claude-skills"


class Result:
    def __init__(self, proc: subprocess.CompletedProcess[str]) -> None:
        self.returncode = proc.returncode
        self.stdout = proc.stdout
        self.out = proc.stdout + proc.stderr

    @property
    def errors(self) -> list[str]:
        return [line for line in self.stdout.splitlines() if line.startswith("::error")]

    @property
    def warnings(self) -> list[str]:
        return [line for line in self.stdout.splitlines() if line.startswith("::warning")]


def run(plugin: Path, root: Path, ignore: str = "", ref: str = "main", api: str = OFFLINE_API) -> Result:
    cmd = [sys.executable, str(SCRIPT), "--plugin-root", str(plugin), "--root", str(root), "--ignore-list", ignore, "--ref", ref]
    env = {**os.environ, "GITHUB_API_URL": api, "GITHUB_TOKEN": "t"}
    return Result(subprocess.run(cmd, capture_output=True, text=True, check=False, env=env, timeout=60))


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
    assert not proc.errors


def test_stale_copy_fails_with_diff(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    for name in NAMES:
        copy(plugin, root, name)
    stale = root / "scripts" / "ci" / "session_closeout.sh"
    stale.write_text("#!/bin/bash\necho session_closeout.sh v1\n")
    stale.chmod(0o755)
    proc = run(plugin, root)
    assert proc.returncode == 1
    # GitHub の注釈は 1 行だけ載る。diff と直し方も、改行を %0A にした同じ注釈の中に入れる。
    assert len(proc.errors) == 1
    note = proc.errors[0]
    assert "scripts/ci/session_closeout.sh" in note
    assert "-echo session_closeout.sh v1%0A+echo session_closeout.sh v2" in note
    assert "ready_wait_merge.sh" not in note  # 一致している方は出さない
    assert str(plugin) not in proc.out  # ランナー上の絶対パスを出さない


def test_annotation_escapes_percent(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    (plugin / "templates" / "ready_wait_merge.sh").write_bytes(b"echo 100%\n")
    copy(plugin, root, "ready_wait_merge.sh").write_bytes(b"echo 0\n")
    proc = run(plugin, root)
    assert proc.returncode == 1
    assert len(proc.errors) == 1
    assert "+echo 100%25" in proc.errors[0]


def test_missing_copy_is_not_a_problem(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    copy(plugin, root, "ready_wait_merge.sh")
    proc = run(plugin, root)
    assert proc.returncode == 0
    assert not proc.errors


def test_copy_without_exec_bit_fails(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    copy(plugin, root, "ready_wait_merge.sh", executable=False)
    proc = run(plugin, root)
    assert proc.returncode == 1
    assert len(proc.errors) == 1
    assert "実行権限" in proc.errors[0]
    assert "chmod +x scripts/ci/ready_wait_merge.sh" in proc.out


def test_ignored_stale_copy_is_skipped(tmp_path: Path) -> None:
    plugin, root = setup(tmp_path)
    stale = copy(plugin, root, "session_closeout.sh", executable=False)
    stale.write_text("old\n")
    proc = run(plugin, root, ignore="scripts/ci/session_closeout.sh")
    assert proc.returncode == 0
    assert not proc.errors


TEMPLATE = b"#!/usr/bin/env bash\n# usage v2\n\nset -e\n  # indented v2\necho run\n"


def stale(tmp_path: Path, content: bytes, *, executable: bool = True, ref: str = "main", api: str = OFFLINE_API) -> Result:
    """テンプレートが TEMPLATE で、写しが content のリポを検査する。"""
    plugin, root = setup(tmp_path)
    (plugin / "templates" / "session_closeout.sh").write_bytes(TEMPLATE)
    dest = copy(plugin, root, "session_closeout.sh", executable=executable)
    dest.write_bytes(content)
    return run(plugin, root, ref=ref, api=api)


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(TEMPLATE.replace(b"# usage v2", b"# usage v1"), id="comment"),
        pytest.param(TEMPLATE.replace(b"  # indented v2", b"\t# indented v1"), id="indented-comment"),
        pytest.param(TEMPLATE.replace(b"# usage v2\n", b""), id="comment-removed"),
        pytest.param(TEMPLATE.replace(b"\n\n", b"\n"), id="blank-line-removed"),
    ],
)
def test_copy_differing_only_in_comments_or_blank_lines_warns(tmp_path: Path, content: bytes) -> None:
    proc = stale(tmp_path, content)
    assert proc.returncode == 0
    assert not proc.errors
    assert len(proc.warnings) == 1
    assert "scripts/ci/session_closeout.sh" in proc.warnings[0]


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(TEMPLATE.replace(b"echo run", b"echo old"), id="code"),
        pytest.param(TEMPLATE.replace(b"echo run", b"echo old").replace(b"# usage v2", b"# usage v1"), id="code-and-comment"),
        pytest.param(TEMPLATE.replace(b"echo run", b"echo run # v1"), id="trailing-comment-on-code-line"),
        pytest.param(TEMPLATE.replace(b"#!/usr/bin/env bash", b"#!/bin/sh"), id="shebang"),
        pytest.param(TEMPLATE.replace(b"#!/usr/bin/env bash\n", b""), id="shebang-removed"),
        pytest.param(b"\n" + TEMPLATE, id="shebang-not-on-first-line"),
        pytest.param(TEMPLATE.replace(b"\n", b"\r\n"), id="crlf"),
    ],
)
def test_copy_differing_in_behavior_lines_fails(tmp_path: Path, content: bytes) -> None:
    proc = stale(tmp_path, content)
    assert proc.returncode == 1
    assert len(proc.errors) == 1
    assert not proc.warnings


def test_comment_only_copy_without_exec_bit_fails(tmp_path: Path) -> None:
    proc = stale(tmp_path, TEMPLATE.replace(b"# usage v2", b"# usage v1"), executable=False)
    assert proc.returncode == 1
    assert len(proc.errors) == 1
    assert "chmod +x scripts/ci/session_closeout.sh" in proc.errors[0]
    assert len(proc.warnings) == 1


def blob_sha(content: bytes) -> str:
    """git の blob の SHA（contents API の `sha`）。"""
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def history(*versions: tuple[str, bytes]) -> dict[tuple[str, str], ApiResponse | object]:
    """テンプレートを変えたコミット（新しい順）と、その時点の中身を返す偽の API。"""
    base = "/repos/hayato1980/claude-skills"
    routes: dict = {("GET", f"{base}/commits"): (200, [{"sha": commit} for commit, _ in versions])}

    def contents(path: str) -> ApiResponse:
        commit = path.rsplit("ref=", 1)[1]
        return 200, {"sha": blob_sha(dict(versions)[commit])}

    routes[("GET", f"{base}/contents/{TEMPLATE_PATH}")] = contents
    return routes


def command(commit: str) -> str:
    rel = "scripts/ci/session_closeout.sh"
    return f"curl -fsSL {RAW}/{commit}/{TEMPLATE_PATH} -o {rel} && chmod +x {rel}"


@pytest.mark.parametrize(
    ("content", "level"),
    [(TEMPLATE.replace(b"echo run", b"echo old"), "errors"), (TEMPLATE.replace(b"v2", b"v1"), "warnings")],
    ids=["error", "warning"],
)
def test_fix_command_points_at_the_commit_holding_the_compared_template(tmp_path: Path, content: bytes, level: str) -> None:
    # ref（main）はアクションの取得後に先へ進みうる。一番新しいコミットの版は、比べたものと違う。
    with serve_routes(history(("newer111", b"#!/bin/bash\necho later\n"), ("compared222", TEMPLATE))) as (api, seen):
        proc = stale(tmp_path, content, api=api)
    [note] = getattr(proc, level)
    assert command("compared222") in note
    listing = seen[0]
    assert f"path={TEMPLATE_PATH.replace('/', '%2F')}" in listing.path
    assert "sha=main" in listing.path
    assert listing.authorization == "Bearer t"


@pytest.mark.parametrize(
    "routes",
    [
        pytest.param({}, id="api-error"),
        pytest.param(history(("newer111", b"echo later\n")), id="no-commit-matches"),
    ],
)
def test_fix_command_falls_back_to_the_ref_and_says_so(tmp_path: Path, routes: dict) -> None:
    with serve_routes(routes) as (api, _):
        proc = stale(tmp_path, TEMPLATE.replace(b"echo run", b"echo old"), ref="v9", api=api)
    assert proc.returncode == 1
    [note] = proc.errors
    assert command("v9") in note
    assert "比べた版と違うことがあります" in note


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(b"HTTP/1.1 200 OK\r\nContent-Length: 500\r\n\r\n[]", id="body-cut-short"),
        pytest.param(b"garbage\r\n\r\n", id="broken-status-line"),
    ],
)
def test_broken_api_response_does_not_change_the_result(tmp_path: Path, reply: bytes) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.wfile.write(reply)
            self.close_connection = True

        def log_message(self, *_args: object) -> None:
            pass

    with serve_handler(Handler) as port:
        proc = stale(tmp_path, TEMPLATE.replace(b"# usage v2", b"# usage v1"), api=f"http://127.0.0.1:{port}")
    assert proc.returncode == 0
    [note] = proc.warnings
    assert "比べた版と違うことがあります" in note


def test_matching_copies_do_not_call_the_api(tmp_path: Path) -> None:
    with serve_routes({}) as (api, seen):
        proc = stale(tmp_path, TEMPLATE, api=api)
    assert proc.returncode == 0
    assert seen == []
