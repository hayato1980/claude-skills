"""偽の GitHub API（loopback の HTTP サーバ）。

`serve` は ready_wait_merge.sh の向き先 READY_MERGE_GH_API に差す。応答はケースごとに差し替え、受けたリクエストは `requests` に (method, path, body) で残す。
`serve_routes` は session_closeout の adapter の向き先（`api`）に差す。応答は (method, path) ごとに決め、受けたリクエストは `Request` の列で返す。
応答の形は GitHub REST / GraphQL の実物に合わせる（本物に無い応答を返さない）。
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from conftest import SCRIPTS

SCRIPT = SCRIPTS / "ready_wait_merge.sh"
OWNER_REPO = "acme/widgets"
GATE_DOC = "## CI で止めるジョブ\n\n- `gate`\n"
PROXY_BLOCK = {"message": "This endpoint is blocked in Claude Code sessions. Use the REST shim instead."}


# 直近の ready 化の時刻と、その前（前サイクル）・後（今回）に始まった run の時刻。
BEFORE_READY = "2026-01-01T00:00:00Z"
READY_AT = "2026-01-01T00:10:00Z"
AFTER_READY = "2026-01-01T00:10:08Z"


def run(run_id: int, conclusion: str | None = "success", name: str = "gate", started_at: str = AFTER_READY) -> dict[str, object]:
    status = "completed" if conclusion else "in_progress"
    return {"id": run_id, "name": name, "status": status, "conclusion": conclusion, "html_url": "u", "started_at": started_at}


def old_run(run_id: int, conclusion: str | None = "success") -> dict[str, object]:
    """直近の ready 化より前に始まった run。"""
    return run(run_id, conclusion, started_at=BEFORE_READY)


def issue_event(event: str, created_at: str = READY_AT) -> dict[str, object]:
    """GET /issues/{n}/events の 1 件。"""
    return {"id": 1, "event": event, "created_at": created_at}


Response = tuple[int, object]
DROP = 0  # 応答の status にこれを返すと、偽サーバは応答せず接続を切る
# draft の PR: 最初の GET は ready 化前の baseline（run 無し）、以後は成功 run。
DRAFT_RUNS = [[], [run(5)]]


@dataclass
class FakeGitHub:
    pr: int = 7
    head_sha: str = "abc123"
    draft: bool = False
    pr_state: str = "open"
    pr_merged: bool = False
    # True なら、PUT merge を 1 回受けた後の GET /pulls/<n> は merged を返す（405 の後で取り直すと済んでいた、の再現）。
    merged_after_merge_put: bool = False
    # check-runs の応答の列。n 回目の GET は n 番目（尽きたら最後を繰り返す）。
    check_runs: list[list[dict[str, object]]] = field(default_factory=lambda: [[run(5)]])
    check_runs_status: int = 200
    # None 以外なら、check-runs の応答の本体をこれにする（HTTP 200 のまま形が想定外の応答の再現）。
    check_runs_body: object | None = None
    # GET /issues/<n>/events の全件（古い順）。page・per_page で切って返す。空は、最初から ready で開いた PR。
    events: list[dict[str, object]] = field(default_factory=list)
    comment_status: int = 201
    merge_sha: str = ""
    graphql: Response = (200, {"data": {"markPullRequestReadyForReview": {"pullRequest": {"number": 7, "isDraft": False}}}})
    shim: Response = (200, {})
    merge: Response | None = None  # None なら 200 で merge_sha を返す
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
    def ready_calls(self) -> int:
        return len(self.calls("POST", "/graphql"))

    @property
    def comments(self) -> list[str]:
        return [json.loads(body)["body"] for body in self.calls("POST", f"/issues/{self.pr}/comments")]

    @property
    def shim_calls(self) -> int:
        return len(self.calls("POST", f"/pulls/{self.pr}/ccr/ready_for_review"))

    def respond(self, method: str, path: str) -> Response:
        base = f"/repos/{OWNER_REPO}"
        if method == "GET" and path == f"{base}/pulls/{self.pr}":
            merged = self.pr_merged or (self.merged_after_merge_put and self.merge_calls > 0)
            pr = {
                "state": "closed" if merged else self.pr_state,
                "merged": merged,
                "merge_commit_sha": self.merge_sha or None,
                "draft": self.draft,
                "node_id": "N",
                "head": {"sha": self.head_sha},
            }
            return 200, pr
        if method == "GET" and path == f"{base}/commits/{self.head_sha}/check-runs":
            index = min(self._check_runs_gets, len(self.check_runs) - 1)
            self._check_runs_gets += 1
            if self.check_runs_status != 200:
                return self.check_runs_status, {"message": "boom"}
            if self.check_runs_body is not None:
                return 200, self.check_runs_body
            return 200, {"check_runs": self.check_runs[index]}
        if method == "GET" and path == f"{base}/issues/{self.pr}/events":
            query = parse_qs(urlsplit(self.requests[-1][1]).query)
            per_page = int(query.get("per_page", ["30"])[0])
            start = (int(query.get("page", ["1"])[0]) - 1) * per_page
            return 200, self.events[start : start + per_page]
        if method == "POST" and path == "/graphql":
            return self.graphql
        if method == "POST" and path == f"{base}/pulls/{self.pr}/ccr/ready_for_review":
            return self.shim
        if method == "POST" and path == f"{base}/issues/{self.pr}/comments":
            return self.comment_status, {"id": 1}
        if method == "PUT" and path == f"{base}/pulls/{self.pr}/merge":
            return self.merge or (200, {"merged": True, "sha": self.merge_sha})
        return 404, {"message": "unexpected"}


def _reply(handler: BaseHTTPRequestHandler, status: int, payload: object) -> None:
    data = json.dumps(payload).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _quiet(_self: BaseHTTPRequestHandler, *_args: object) -> None:
    pass


@contextmanager
def serve_handler(handler_cls: type[BaseHTTPRequestHandler], host: str = "127.0.0.1") -> Iterator[int]:
    """handler_cls を受ける HTTP サーバを起動し、ポートを返す。抜けるときに止める。"""
    server = ThreadingHTTPServer((host, 0), handler_cls)
    server.daemon_threads = True
    # serve_forever の既定 poll_interval は 0.5 秒で、shutdown() がその一巡を待つ。テスト 1 件ごとに最大 0.5 秒かかるので縮める。
    threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True).start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


@contextmanager
def serve(state: FakeGitHub) -> Iterator[str]:
    """state を応答する偽 GitHub を起動し、その URL（READY_MERGE_GH_API に渡す値）を返す。"""

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode() if length else ""
            state.requests.append((self.command, self.path, body))
            status, payload = state.respond(self.command, self.path.split("?")[0])
            if status == DROP:
                self.close_connection = True  # 応答を返さず切る（curl は接続失敗として HTTP 000 を報告する）
                return
            _reply(self, status, payload)

        do_GET = do_POST = do_PUT = _handle

        log_message = _quiet

    with serve_handler(Handler) as port:
        yield f"http://127.0.0.1:{port}"


@dataclass
class Request:
    method: str
    path: str  # クエリ付き
    content_type: str | None
    authorization: str | None
    body: bytes


@contextmanager
def serve_routes(routes: dict[tuple[str, str], Response | Callable[[str], Response]]) -> Iterator[tuple[str, list[Request]]]:
    """(method, クエリ抜きの path) ごとに決めた応答を返す偽 GitHub REST を起動し、(URL, 受けたリクエストの列) を返す。

    応答は固定の (status, payload)、またはクエリ付き path から返す関数。session_closeout の adapter の向き先（`api`）に差す。Content-Type が JSON でない POST は、本物と同じく 415 で返す。"""
    seen: list[Request] = []

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(Request(self.command, self.path, self.headers.get("Content-Type"), self.headers.get("Authorization"), raw))
            if self.command == "POST" and self.headers.get("Content-Type") != "application/json":
                status, payload = 415, {"message": "Unsupported Media Type"}
            else:
                route = routes.get((self.command, self.path.split("?")[0]), (404, {"message": "unexpected"}))
                status, payload = route(self.path) if callable(route) else route
            _reply(self, status, payload)

        do_GET = do_POST = _handle

        log_message = _quiet

    with serve_handler(Handler) as port:
        yield f"http://127.0.0.1:{port}", seen


@contextmanager
def serve_refused_endpoint() -> Iterator[tuple[str, list[str]]]:
    """token を送ってはいけない向き先を待ち受け、(URL, 届いた path の列) を返す。届いた要求には 404 を返す。

    127.0.0.2 は loopback 帯だが、許すのは 127.0.0.1 と localhost だけ。"""
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            seen.append(self.path)
            _reply(self, 404, {"message": "unexpected"})

        do_GET = do_POST = _handle

        log_message = _quiet

    with serve_handler(Handler, host="127.0.0.2") as port:
        yield f"http://127.0.0.2:{port}", seen


def run_script(repo: Path, api: str, *args: str, extra_env: dict[str, str | None] | None = None, script: Path = SCRIPT) -> subprocess.CompletedProcess[str]:
    # PRECHECK_DELAY の既定は 30 秒（本番の待ち）。待ちを見るテストは extra_env で上書きする。値が None の名前は環境から外す。
    env = {**os.environ, "GH_TOKEN": "t", "READY_MERGE_PRECHECK_DELAY": "0", "READY_MERGE_REPO_ROOT": str(repo), "READY_MERGE_GH_API": api, **(extra_env or {})}
    env = {name: value for name, value in env.items() if value is not None}
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, check=False, env=env, cwd=repo, timeout=60)


def last_result(proc: subprocess.CompletedProcess[str]) -> str | None:
    lines = [line for line in proc.stdout.splitlines() if line.startswith("result:")]
    return lines[-1] if lines else None


def outcome(proc: subprocess.CompletedProcess[str], github: FakeGitHub) -> tuple[str | None, int, int]:
    """ready_wait_merge.sh の結果で一緒に確かめる 3 つ: 最後の result: 行・終了コード・PUT merge の回数。"""
    return last_result(proc), proc.returncode, github.merge_calls
