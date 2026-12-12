"""偽の GitHub API（loopback の HTTP サーバ）。ready_wait_merge.sh の向き先 READY_MERGE_GH_API に差す。

応答はケースごとに差し替える。受けたリクエストは `requests` に (method, path, body) で残す。
応答の形は GitHub REST / GraphQL の実物に合わせる（本物に無い応答を返さない）。
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OWNER_REPO = "acme/widgets"
PROXY_BLOCK = {"message": "This endpoint is blocked in Claude Code sessions. Use the REST shim instead."}


def run(run_id: int, conclusion: str | None = "success", name: str = "gate") -> dict[str, object]:
    status = "completed" if conclusion else "in_progress"
    return {"id": run_id, "name": name, "status": status, "conclusion": conclusion, "html_url": "u"}


Response = tuple[int, object]


@dataclass
class FakeGitHub:
    pr: int = 7
    head_sha: str = "abc123"
    draft: bool = False
    pr_state: str = "open"
    pr_merged: bool = False
    # check-runs の応答の列。n 回目の GET は n 番目（尽きたら最後を繰り返す）。
    check_runs: list[list[dict[str, object]]] = field(default_factory=lambda: [[run(5)]])
    graphql: Response = (200, {"data": {"markPullRequestReadyForReview": {"pullRequest": {"number": 7, "isDraft": False}}}})
    shim: Response = (200, {})
    merge: Response = (200, {"merged": True, "sha": ""})
    requests: list[tuple[str, str, str]] = field(default_factory=list)
    _check_runs_gets: int = 0

    def calls(self, method: str, suffix: str) -> list[str]:
        return [body for m, path, body in self.requests if m == method and path.split("?")[0].endswith(suffix)]

    @property
    def merge_calls(self) -> int:
        return len(self.calls("PUT", f"/pulls/{self.pr}/merge"))

    @property
    def merge_bodies(self) -> list[dict[str, object]]:
        return [json.loads(body) for body in self.calls("PUT", f"/pulls/{self.pr}/merge")]

    @property
    def shim_calls(self) -> int:
        return len(self.calls("POST", f"/pulls/{self.pr}/ccr/ready_for_review"))

    def respond(self, method: str, path: str) -> Response:
        base = f"/repos/{OWNER_REPO}"
        if method == "GET" and path == f"{base}/pulls/{self.pr}":
            pr = {"state": self.pr_state, "merged": self.pr_merged, "draft": self.draft, "node_id": "N", "head": {"sha": self.head_sha}}
            return 200, pr
        if method == "GET" and path == f"{base}/commits/{self.head_sha}/check-runs":
            index = min(self._check_runs_gets, len(self.check_runs) - 1)
            self._check_runs_gets += 1
            return 200, {"check_runs": self.check_runs[index]}
        if method == "POST" and path == "/graphql":
            return self.graphql
        if method == "POST" and path == f"{base}/pulls/{self.pr}/ccr/ready_for_review":
            return self.shim
        if method == "PUT" and path == f"{base}/pulls/{self.pr}/merge":
            return self.merge
        return 404, {"message": "unexpected"}


@contextmanager
def serve(state: FakeGitHub, host: str = "127.0.0.1") -> Iterator[str]:
    """state を応答する HTTP サーバを起動し、その URL（READY_MERGE_GH_API に渡す値）を返す。抜けるときに止める。"""

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode() if length else ""
            state.requests.append((self.command, self.path, body))
            status, payload = state.respond(self.command, self.path.split("?")[0])
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = _handle

        def log_message(self, *_args: object) -> None:
            pass

    server = ThreadingHTTPServer((host, 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://{host}:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
