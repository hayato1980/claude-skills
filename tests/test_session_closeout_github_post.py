"""GitHub への書き込み（issue コメントの POST）が JSON として届く。ダミーの受け口で、実際に送るヘッダーを見る。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from typing import Any

import pytest
from fake_github import serve_handler

from session_closeout import __main__ as cli


@pytest.fixture
def receiver(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen.append({"path": self.path, "content_type": self.headers.get("Content-Type"), "body": raw})
            if self.headers.get("Content-Type") != "application/json":
                self.send_response(415)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args: object) -> None:
            pass

    with serve_handler(Handler) as port:
        monkeypatch.setattr(cli, "_GH_API", f"http://127.0.0.1:{port}")
        yield seen


def test_issue_comment_post_is_sent_as_json(receiver: list[dict[str, Any]]) -> None:
    cli.github_poster("acme/widgets", "tok")(241, "dispatch の記録")

    assert len(receiver) == 1
    assert receiver[0]["path"] == "/repos/acme/widgets/issues/241/comments"
    assert receiver[0]["content_type"] == "application/json"
    assert json.loads(receiver[0]["body"]) == {"body": "dispatch の記録"}
