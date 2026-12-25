"""偽の GitHub port（`session_closeout.port.GitHub`）。`main(github=)` に差して、サブコマンドの出力・終了コードを見る。

読み書きごとに応答する関数を渡す。渡していない読み書きが呼ばれたら失敗にする（呼ばれないことを確かめるため）。
本物の REST を叩く adapter は `fake_github.serve_routes`（偽 HTTP）で `tests/test_session_closeout_github.py` が見る。
"""

from __future__ import annotations

from collections.abc import Callable

from session_closeout.dispatch_record import DispatchRecord
from session_closeout.judge import IssueState, PullRequest
from session_closeout.threads import ReviewThread


def gate_github(issue: Callable[[int], IssueState] | None = None, records: tuple[DispatchRecord, ...] = ()) -> StubGitHub:
    """`gate` が読む GitHub: issue の状態（既定は open で PR 無し）と、dispatch の記録（既定は無し）。"""
    return StubGitHub(issue=issue or (lambda _n: IssueState(state="open", prs=[])), dispatch_records=lambda _n: records)


class StubGitHub:
    def __init__(
        self,
        *,
        issue: Callable[[int], IssueState] | None = None,
        dispatch_records: Callable[[int], tuple[DispatchRecord, ...]] | None = None,
        issue_title: Callable[[int], str] | None = None,
        pull: Callable[[int], PullRequest] | None = None,
        pull_labels: Callable[[int], frozenset[str]] | None = None,
        pull_body: Callable[[int], str] | None = None,
        review_threads: Callable[[int], list[ReviewThread]] | None = None,
        pull_mergeable_state: Callable[[int], str] | None = None,
        post_comment: Callable[[int, str], None] | None = None,
    ) -> None:
        self._issue, self._dispatch_records, self._pull = issue, dispatch_records, pull
        self._pull_body, self._review_threads, self._post_comment = pull_body, review_threads, post_comment
        self._pull_labels = pull_labels
        self._pull_mergeable_state = pull_mergeable_state
        self._issue_title = issue_title

    def issue(self, number: int) -> IssueState:
        assert self._issue is not None, "issue を読むはずがない"
        return self._issue(number)

    def issue_title(self, number: int) -> str:
        assert self._issue_title is not None, "issue のタイトルを読むはずがない"
        return self._issue_title(number)

    def dispatch_records(self, number: int) -> tuple[DispatchRecord, ...]:
        assert self._dispatch_records is not None, "dispatch の記録（issue のコメント）を読むはずがない"
        return self._dispatch_records(number)

    def pull(self, number: int) -> PullRequest:
        assert self._pull is not None, "PR を読むはずがない"
        return self._pull(number)

    def pull_labels(self, number: int) -> frozenset[str]:
        assert self._pull_labels is not None, "PR のラベルを読むはずがない"
        return self._pull_labels(number)

    def pull_mergeable_state(self, number: int) -> str:
        assert self._pull_mergeable_state is not None, "PR の mergeable_state を読むはずがない"
        return self._pull_mergeable_state(number)

    def pull_body(self, number: int) -> str:
        assert self._pull_body is not None, "PR の本文を読むはずがない"
        return self._pull_body(number)

    def review_threads(self, number: int) -> list[ReviewThread]:
        assert self._review_threads is not None, "PR のレビュースレッドを読むはずがない"
        return self._review_threads(number)

    def post_comment(self, issue: int, body: str) -> None:
        assert self._post_comment is not None, "コメントを書くはずがない"
        self._post_comment(issue, body)
