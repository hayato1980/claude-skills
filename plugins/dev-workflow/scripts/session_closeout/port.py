"""GitHub の port: 締めの各サブコマンドが GitHub に頼む読み書き。リポに束縛した 1 つにして、呼び手が要るものだけをメソッドにする。

本物は `github.RestGitHub`（REST を直接叩く。判断 0004・0012）。テストは `main(github=...)` に偽物を 1 つ差す。
どのメソッドも、通信・応答の読み違いは `ValueError`（対象の番号入り）で投げる。この `ValueError` を終了コードにするのは呼び手。
戻り値の型は使う側のモジュールが持つ（`IssueState`・`PullRequest` は judge.py、`ReviewThread` は threads.py、`DispatchRecord` は dispatch_record.py）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .dispatch_record import DispatchRecord
    from .judge import IssueState, PullRequest
    from .threads import ReviewThread


class GitHub(Protocol):
    def issue(self, number: int) -> IssueState:
        """issue の state と、head が `claude/issue-<番号>` の PR 一覧。コメントは読まない。"""
        ...

    def issue_title(self, number: int) -> str:
        """issue のタイトル。番号が PR なら `ValueError`。"""
        ...

    def dispatch_records(self, number: int) -> tuple[DispatchRecord, ...]:
        """issue のコメントにある dispatch の記録（古い順）。読むのは `gate` だけ。"""
        ...

    def pull(self, number: int) -> PullRequest:
        """PR 1 本の state・head ブランチ・タイトル。"""
        ...

    def pull_labels(self, number: int) -> frozenset[str]:
        """PR に付いているラベル名。"""
        ...

    def pull_mergeable_state(self, number: int) -> str:
        """PR の `mergeable_state`（コンフリクトは `dirty`、GitHub が計算中なら `unknown`）。"""
        ...

    def pull_body(self, number: int) -> str:
        """PR の本文（無ければ空文字）。"""
        ...

    def review_threads(self, number: int) -> list[ReviewThread]:
        """PR のレビュースレッド（各 comment の本文つき）。"""
        ...

    def post_comment(self, issue: int, body: str) -> None:
        """issue にコメントを 1 件書く。"""
        ...
