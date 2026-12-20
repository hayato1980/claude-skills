"""token を付けて送る GitHub の向き先の許可・拒否を、bash と Python の両実装に同じ表で流す。

bash は `ready_wait_merge.sh` の `READY_MERGE_GH_API`、Python は `session_closeout.github` の `GITHUB_API_URL`。
別実装が並ぶのは判断 0004 の結果なので、規則は 1 か所に集めず、ずれはこの表で止める。
許可するのは `https://api.github.com` と loopback（`http://127.0.0.1:<ポート>` / `http://localhost:<ポート>`）だけ。GHES は使えない。
"""

from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import pytest
from fake_github import run_script, serve_handler

from session_closeout import github
from session_closeout.__main__ import main

DEFAULT = "https://api.github.com"
PR = 7

# (向き先の値, 許可か)。空文字は未設定と同じ扱いで、既定の向き先になる。
ENDPOINT_TABLE: list[tuple[str, bool]] = [
    (DEFAULT, True),
    ("http://127.0.0.1:8080", True),
    ("http://localhost:8080", True),
    ("", True),
    ("http://127.0.0.2:8080", False),  # loopback 帯だが、許すのは 127.0.0.1 と localhost だけ
    ("http://127.0.0.1", False),  # ポート無し
    ("http://127.0.0.1:", False),
    ("http://127.0.0.1:80ab", False),
    ("http://127.0.0.1:８０", False),  # 全角の数字
    ("http://127.0.0.1:8080\n", False),  # 末尾の改行
    ("https://127.0.0.1:8080", False),  # loopback は http だけ
    ("http://api.github.com", False),
    ("https://api.github.com/", False),
    ("https://api.github.com.evil.example", False),
    ("https://api.github.com@evil.example", False),
    ("http://127.0.0.1:80@evil.example", False),  # userinfo に loopback を置いて外のホストへ抜ける
    ("http://localhost:80@127.0.0.2:8080", False),
    ("https://ghe.example.com/api/v3", False),  # GHES
]


@pytest.mark.parametrize(("value", "allowed"), ENDPOINT_TABLE, ids=[repr(v) for v, _ in ENDPOINT_TABLE])
def test_python_follows_the_endpoint_table(value: str, allowed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_API_URL", value)

    if allowed:
        assert github.api_from_env() == (value or DEFAULT)
    else:
        with pytest.raises(ValueError, match="GITHUB_API_URL"):
            github.api_from_env()


@pytest.mark.parametrize(("value", "allowed"), ENDPOINT_TABLE, ids=[repr(v) for v, _ in ENDPOINT_TABLE])
def test_bash_follows_the_endpoint_table(value: str, allowed: bool, repo: Path, tmp_path: Path) -> None:
    """`curl` を PATH 先頭のスタブに差し、許可なら宛先に curl が呼ばれ、拒否なら 1 度も呼ばれずに設定エラーで止まる。"""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "curl.log"
    stub = bindir / "curl"
    stub.write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" >> "$CURL_LOG"\nexit 7\n')
    stub.chmod(0o755)
    path = f"{bindir}:{os.environ['PATH']}"

    proc = run_script(repo, value, str(PR), extra_env={"PATH": path, "CURL_LOG": str(log)})

    called = log.read_text().splitlines() if log.exists() else []
    if allowed:
        assert any(arg.startswith((value or DEFAULT) + "/") for arg in called), (called, proc.stderr)
    else:
        assert called == []
        assert proc.returncode == 1
        assert "READY_MERGE_GH_API" in proc.stderr


def test_python_cli_sends_no_request_to_a_refused_endpoint(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass

    monkeypatch.setenv("GH_TOKEN", "tok")
    with serve_handler(Handler, host="127.0.0.2") as port:
        monkeypatch.setenv("GITHUB_API_URL", f"http://127.0.0.2:{port}")
        code = main(["threads", "--pr", str(PR), "--role", "fixer", "--repo", "acme/widgets"])

    assert code == 1
    assert seen == []
    assert "GITHUB_API_URL" in capsys.readouterr().err
