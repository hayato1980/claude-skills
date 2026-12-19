"""GitHub REST の adapter。issue / PR / コメントの読みと、issue コメントの書きを、ここ 1 か所で行う。

差し替えの口は向き先 `api`（既定は本物の GitHub）だけ。通信・応答の読み違いは、どの口でも `ValueError`（対象の番号入り）に包んで投げる。
token は環境の GH_TOKEN を先に、無ければ GITHUB_TOKEN（gh CLI には依存しない）。`check_decision_numbers.py` は Actions の中で動くので GITHUB_TOKEN を先にする。違いは意図。
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from .bundles import issue_branch
from .dispatch_record import Post, parse as parse_records
from .judge import DispatchRecord, IssueState, PullRequest

API = "https://api.github.com"
COMMENTS_PER_PAGE = 100

Fetch = Callable[[int], IssueState]
FetchPr = Callable[[int], PullRequest]


def token_from_env() -> str:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("GH_TOKEN（または GITHUB_TOKEN）が未設定です。")
    return token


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


def _pull(p: dict[str, Any], *, head: bool = False) -> PullRequest:
    """`head` は PR 束の役割判定に使うので、PR を 1 本で引いたときだけ読む（issue の PR 一覧の出力には載せない）。"""
    return PullRequest(number=p["number"], state=p["state"], merged=p.get("merged_at") is not None, draft=p["draft"],
                       head=p["head"]["ref"] if head else "")


def _comment_records(api: str, repo: str, issue: int, token: str) -> list[DispatchRecord]:
    """issue のコメントにある dispatch の記録（古い順）。コメントは 100 件ずつ、尽きるまで読む。"""
    found: list[DispatchRecord] = []
    page = 1
    while True:
        comments = _request(api, f"/repos/{repo}/issues/{issue}/comments?per_page={COMMENTS_PER_PAGE}&page={page}", token)
        for c in comments:
            found += parse_records(c.get("body") or "")
        if len(comments) < COMMENTS_PER_PAGE:
            return found
        page += 1


def _guarded(what: str, call: Callable[[], Any]) -> Any:
    """通信・応答の読み違いを `ValueError` に包む（失敗の包み方はここだけ）。"""
    try:
        return call()
    except (OSError, KeyError, json.JSONDecodeError) as e:
        raise ValueError(f"{what}: {type(e).__name__}: {e}") from e


def issue_fetcher(repo: str, token: str, api: str = API) -> Fetch:
    owner = repo.split("/")[0]

    def fetch(issue: int) -> IssueState:
        def read() -> IssueState:
            info = _request(api, f"/repos/{repo}/issues/{issue}", token)
            query = urllib.parse.urlencode({"head": f"{owner}:{issue_branch(issue)}", "state": "all", "per_page": 100})
            prs = [_pull(p) for p in _request(api, f"/repos/{repo}/pulls?{query}", token)]
            return IssueState(state=info["state"], prs=prs, created_at=info.get("created_at"),
                              records=tuple(_comment_records(api, repo, issue, token)))

        return _guarded(f"#{issue} の issue / PR を取れない", read)

    return fetch


def pr_fetcher(repo: str, token: str, api: str = API) -> FetchPr:
    def fetch(number: int) -> PullRequest:
        return _guarded(f"PR #{number} を取れない", lambda: _pull(_request(api, f"/repos/{repo}/pulls/{number}", token), head=True))

    return fetch


def poster(repo: str, token: str, api: str = API) -> Post:
    def post(issue: int, body: str) -> None:
        _guarded(f"#{issue} にコメントを書けない", lambda: _request(api, f"/repos/{repo}/issues/{issue}/comments", token, {"body": body}))

    return post
