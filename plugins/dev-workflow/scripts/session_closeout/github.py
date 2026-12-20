"""GitHub REST の adapter。issue / PR / コメント / PR のレビュースレッドの読みと、issue コメントの書きを、ここ 1 か所で行う。

このモジュールの中で差し替えられるのは向き先 `api`（既定は本物の GitHub）だけ。adapter ごと差し替える口は、`__main__.main(fetch=, fetch_pr=, post=, fetch_threads=, fetch_body=)` が別に持つ（入口で `(repo) -> 取得関数` の factory にして各サブコマンドの `run` へ渡す）。
通信・応答の読み違いは、どの口でも `ValueError`（対象の番号入り）に包んで投げる。`Fetch` / `FetchPr` / `Post` / `FetchBody` を注入する側も、失敗は `ValueError` で投げる（`main` はそれを終了コード 1 で返す。`body-check` だけは 3）。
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

from .body_check import FetchBody
from .bundles import issue_branch
from .dispatch_record import Post, parse as parse_records
from .judge import DispatchRecord, IssueState, PullRequest
from .threads import FetchThreads, ReviewThread, ThreadComment

API = "https://api.github.com"
COMMENTS_PER_PAGE = 100

Fetch = Callable[[int], IssueState]
FetchPr = Callable[[int], PullRequest]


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


def _with_head(p: dict[str, Any]) -> PullRequest:
    """PR を 1 本で引いたときだけ head を読む（PR 束の役割判定に使う。issue の PR 一覧の出力には載せない）。"""
    return replace(_pull(p), head=p["head"]["ref"])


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
        return _guarded(f"PR #{number} を取れない", lambda: _with_head(_request(api, f"/repos/{repo}/pulls/{number}", token)))

    return fetch


def body_fetcher(repo: str, token: str, api: str = API) -> FetchBody:
    """PR の本文（無ければ空文字）。"""

    def fetch(number: int) -> str:
        return _guarded(f"PR #{number} の本文を取れない", lambda: _request(api, f"/repos/{repo}/pulls/{number}", token).get("body") or "")

    return fetch


def poster(repo: str, token: str, api: str = API) -> Post:
    def post(issue: int, body: str) -> None:
        _guarded(f"#{issue} にコメントを書けない", lambda: _request(api, f"/repos/{repo}/issues/{issue}/comments", token, {"body": body}))

    return post


def _thread(api: str, repo: str, token: str, row: dict[str, Any]) -> ReviewThread:
    """`review_threads` の 1 行を、各 comment の本文（`pulls/comments/<id>`）を引いて `ReviewThread` に詰める。"""
    comments = tuple(ThreadComment(cid, _request(api, f"/repos/{repo}/pulls/comments/{cid}", token)["body"]) for cid in row["comment_ids"])
    return ReviewThread(path=row["path"], line=row["line"], resolved=row["resolved"], comments=comments)


def threads_fetcher(repo: str, token: str, api: str = API) -> FetchThreads:
    """PR のレビュースレッド（`ccr/review_threads`）を、本文つきで読む。"""

    def fetch(pr: int) -> list[ReviewThread]:
        def read() -> list[ReviewThread]:
            rows = _request(api, f"/repos/{repo}/pulls/{pr}/ccr/review_threads", token)
            return [_thread(api, repo, token, row) for row in rows]

        return _guarded(f"PR #{pr} のレビュースレッドを取れない", read)

    return fetch
