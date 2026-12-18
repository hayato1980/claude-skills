"""GitHub への書き込み（issue コメントの POST）が JSON として届く。ダミーの受け口で、実際に送るヘッダーを見る。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from session_closeout import __main__ as cli


@pytest.fixture
def receiver(monkeypatch):
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            seen.append({"path": self.path, "content_type": self.headers.get("Content-Type"), "body": raw})
            if self.headers.get("Content-Type") != "application/json":
                self.send_response(415)
                self.end_headers()
                return
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(cli, "_GH_API", f"http://127.0.0.1:{server.server_port}")
    yield seen
    server.shutdown()


def test_issue_comment_post_is_sent_as_json(receiver):
    cli.github_poster("acme/widgets", "tok")(241, "払い出しの記録")

    assert len(receiver) == 1
    assert receiver[0]["path"] == "/repos/acme/widgets/issues/241/comments"
    assert receiver[0]["content_type"] == "application/json"
    assert json.loads(receiver[0]["body"]) == {"body": "払い出しの記録"}
