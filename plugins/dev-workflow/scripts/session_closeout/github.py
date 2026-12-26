"""GitHub REST の adapter（`port.GitHub` の本物）。リポに束縛して、issue / PR / コメント / PR のレビュースレッドの読みと、issue コメントと commit status の書きを、ここ 1 か所で行う。

このモジュールの中で差し替えられるのは向き先 `api`（既定は本物の GitHub）だけ。port ごと差し替える口は、`__main__.main(github=)` が持つ。
通信・応答の読み違いは `ValueError`（対象の番号入り）に包んで投げる。終了コードにするのは呼び手の仕事で、ここは知らない。
token は環境の GH_TOKEN を先に、無ければ GITHUB_TOKEN（gh CLI には依存しない）。この CLI は Actions の外のセッションで動くので、GH_TOKEN 先は意図。
向き先は環境の `GITHUB_API_URL` で変えられるが、token を送るので許可する範囲を絞る（規則は `_ALLOWED_API`）。
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from .bundles import issue_branch
from .dispatch_record import DispatchRecord, parse as parse_records
from .judge import IssueState, PullRequest
from .threads import ReviewThread, ThreadComment

API = "https://api.github.com"
PER_PAGE = 100


def token_from_env() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("GH_TOKEN（または GITHUB_TOKEN）が未設定です。")
    return token


# token を付けて送るので、向き先は `https://api.github.com` と loopback（`http://127.0.0.1:<ポート>` / `http://localhost:<ポート>`）に限る。GHES は使えない。
# `ready_wait_merge.sh` の `READY_MERGE_GH_API` と同じ規則（別実装が並ぶのは判断 0004 の結果。ずれは tests/test_api_endpoint_guard.py の同じ表で止める）。
# ポートは数字だけ（userinfo 付きで外へ抜けさせない）。
_ALLOWED_API = re.compile(r"https://api\.github\.com|http://(127\.0\.0\.1|localhost):[0-9]+")


def api_from_env() -> str:
    """向き先。環境変数 `GITHUB_API_URL`（空なら本物の GitHub）が `_ALLOWED_API` に合えばそれ、外れれば `ValueError`。"""
    url = os.environ.get("GITHUB_API_URL") or API
    if not _ALLOWED_API.fullmatch(url):
        raise ValueError(
            f"GITHUB_API_URL には https://api.github.com か loopback（http://127.0.0.1:<ポート> / http://localhost:<ポート>）しか指定できません: {url!r}"
        )
    return url


def _request(api: str, path: str, token: str, data: dict[str, Any] | None = None) -> Any:
    """REST の呼び出し 1 本（`data` があれば POST）。読みも書きもここを通す。"""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    if data is not None:
        headers["Content-Type"] = "application/json"  # 無いと urllib が form-urlencoded を補い、GitHub が 415 を返す
    req = urllib.request.Request(
        api + path,
        data=json.dumps(data).encode() if data is not None else None,
        method="POST" if data is not None else "GET",
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def _pull(p: dict[str, Any]) -> PullRequest:
    return PullRequest(number=p["number"], state=p["state"], merged=p.get("merged_at") is not None, draft=p["draft"])


def _guarded(what: str, call: Callable[[], Any]) -> Any:
    """通信・応答の読み違いを `ValueError` に包む（失敗の包み方はここだけ）。"""
    try:
        return call()
    except (OSError, KeyError, json.JSONDecodeError) as e:
        raise ValueError(f"{what}: {type(e).__name__}: {e}") from e


class RestGitHub:
    """リポ `repo`（owner/repo）に束縛した、REST で読み書きする `port.GitHub`。"""

    def __init__(self, repo: str, token: str, api: str = API) -> None:
        self._repo, self._token, self._api = repo, token, api

    def _send(self, path: str, data: dict[str, Any] | None = None) -> Any:
        """リポ束縛のパスで REST を 1 本呼ぶ（`data` があれば POST）。読みも書きもここを通す。"""
        return _request(self._api, f"/repos/{self._repo}{path}", self._token, data)

    def _get(self, path: str) -> Any:
        return self._send(path)

    def issue(self, number: int) -> IssueState:
        def read() -> IssueState:
            info = self._get(f"/issues/{number}")
            query = urllib.parse.urlencode({"head": f"{self._repo.split('/')[0]}:{issue_branch(number)}", "state": "all", "per_page": 100})
            prs = [_pull(p) for p in self._get(f"/pulls?{query}")]
            return IssueState(state=info["state"], prs=prs)

        return _guarded(f"#{number} の issue / PR を取れない", read)

    def issue_title(self, number: int) -> str:
        def read() -> str:
            info = self._get(f"/issues/{number}")
            if "pull_request" in info:  # issues API は PR も返す
                raise ValueError(f"#{number} は issue ではなく PR（issue を持たない PR は --pr で渡す）")
            return info["title"]

        return _guarded(f"#{number} の issue を取れない", read)

    def _pages(self, path: str) -> list[Any]:
        """一覧を 100 件ずつ、尽きるまで読む。"""
        found: list[Any] = []
        page = 1
        while True:
            batch = self._get(f"{path}?per_page={PER_PAGE}&page={page}")
            found += batch
            if len(batch) < PER_PAGE:
                return found
            page += 1

    def dispatch_records(self, number: int) -> tuple[DispatchRecord, ...]:
        return _guarded(f"#{number} の dispatch の記録を取れない",
                        lambda: tuple(r for c in self._pages(f"/issues/{number}/comments") for r in parse_records(c.get("body") or "")))

    def issue_comments(self, number: int) -> list[dict[str, Any]]:
        """issue / PR のコメントの全件（投稿順）。応答の形のまま返す。"""
        return _guarded(f"#{number} のコメントを取れない", lambda: self._pages(f"/issues/{number}/comments"))

    def issue_events(self, number: int) -> list[dict[str, Any]]:
        """issue / PR のイベントの全件（古い順）。応答の形のまま返す。"""
        return _guarded(f"#{number} のイベントを取れない", lambda: self._pages(f"/issues/{number}/events"))

    def pull(self, number: int) -> PullRequest:
        """PR を 1 本で引いたときだけ head と title を読む（PR 束の役割判定に使う。`issue` の PR 一覧には載せない）。"""
        return _guarded(f"PR #{number} を取れない",
                        lambda: replace(_pull(p := self._get(f"/pulls/{number}")), head=p["head"]["ref"], title=p["title"]))

    def pull_labels(self, number: int) -> frozenset[str]:
        return _guarded(f"PR #{number} のラベルを取れない",
                        lambda: frozenset(label["name"] for label in self._get(f"/pulls/{number}")["labels"]))

    def pull_mergeable_state(self, number: int) -> str:
        return _guarded(f"PR #{number} の mergeable_state を取れない", lambda: self._get(f"/pulls/{number}")["mergeable_state"])

    def pull_body(self, number: int) -> str:
        return _guarded(f"PR #{number} の本文を取れない", lambda: self._get(f"/pulls/{number}").get("body") or "")

    def review_threads(self, number: int) -> list[ReviewThread]:
        """`ccr/review_threads` の各行を、各 comment の本文（`pulls/comments/<id>`）を引いて `ReviewThread` に詰める。"""

        def read() -> list[ReviewThread]:
            rows = self._get(f"/pulls/{number}/ccr/review_threads")
            return [ReviewThread(path=row["path"], line=row["line"], resolved=row["resolved"],
                                 comments=tuple(ThreadComment(cid, self._get(f"/pulls/comments/{cid}")["body"]) for cid in row["comment_ids"]))
                    for row in rows]

        return _guarded(f"PR #{number} のレビュースレッドを取れない", read)

    def open_pulls(self) -> list[dict[str, Any]]:
        """open の PR の全件。応答の形のまま返す。"""
        return _guarded("open の PR を取れない", lambda: self._pages("/pulls"))

    def pull_files(self, number: int) -> list[dict[str, Any]]:
        """PR の変更ファイルの全件。応答の形のまま返す。"""
        return _guarded(f"PR #{number} の変更ファイルを取れない", lambda: self._pages(f"/pulls/{number}/files"))

    def post_status(self, sha: str, data: dict[str, str]) -> None:
        """コミット `sha` に commit status を 1 件書く。"""
        _guarded(f"{sha} に status を書けない", lambda: self._send(f"/statuses/{sha}", data))

    def post_comment(self, issue: int, body: str) -> None:
        _guarded(f"#{issue} にコメントを書けない", lambda: self._send(f"/issues/{issue}/comments", {"body": body}))


def from_env(repo: str) -> RestGitHub:
    """環境の token と向き先（`token_from_env`・`api_from_env`）で `repo` に束縛する。読めなければ `ValueError`。"""
    return RestGitHub(repo, token_from_env(), api=api_from_env())
