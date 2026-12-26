"""束が「終わっている」かの判定。規則の置き場（判定ごとにすることは session-closeout の SKILL.md 手順 2）。ネットワークには触らない。"""

from __future__ import annotations

from dataclasses import dataclass

from .bundles import BUCKET_BLOCKED, BUCKET_FAILED, BUCKET_WORKING, Session, bucket_short

UNFINISHED = "未了"
NEEDS_OWNER = "要確認"
DONE = "終了"
READ_CONVERSATION = "会話で判定"

_STUCK = (BUCKET_FAILED, BUCKET_BLOCKED)


@dataclass(frozen=True)
class PullSummary:
    """issue から引く PR の一覧の 1 件。"""

    number: int
    state: str  # "open" | "closed"
    merged: bool
    draft: bool


@dataclass(frozen=True)
class PullRequest:
    """1 本で引いた PR。1 回の読みで全部そろう。"""

    number: int
    state: str  # "open" | "closed"
    merged: bool
    draft: bool
    head: str  # head ブランチ名（PR 束の役割判定に使う）
    title: str
    body: str  # 本文が無ければ空文字
    labels: frozenset[str]  # ラベル名
    mergeable_state: str  # コンフリクトは `dirty`、GitHub が計算中なら `unknown`


@dataclass(frozen=True)
class IssueState:
    """束の issue と PR の状態。取得は CLI 側（ここはネットワークに触らない）。"""

    state: str  # "open" | "closed"
    prs: list[PullSummary]


@dataclass(frozen=True)
class Verdict:
    kind: str
    reason: str
    issue_is_candidate: bool = False  # issue そのものを手順 4 の候補に入れるか


def _session_verdict(sessions: list[Session]) -> Verdict | None:
    """セッションの状態だけで決まる判定（working は未了、failed / blocked は要確認）。issue 束と PR 束で共通。"""
    working = [s for s in sessions if s.bucket == BUCKET_WORKING]
    if working:
        return Verdict(UNFINISHED, f"{working[0].id} が working")
    stuck = [s for s in sessions if s.bucket in _STUCK]
    if stuck:
        return Verdict(NEEDS_OWNER, f"{stuck[0].id} が status_bucket={bucket_short(stuck[0].bucket)}")
    return None


def judge(sessions: list[Session], issue_state: IssueState) -> Verdict:
    """束を丸ごと判定する。オーナーへの質問の有無は会話を読まないと分からないので、ここでは見ない（手順 3）。"""
    prs = issue_state.prs
    open_prs = [p for p in prs if p.state == "open"]
    if open_prs:
        p = open_prs[0]
        return Verdict(UNFINISHED, f"PR #{p.number} が {'draft' if p.draft else 'open'}")
    if (v := _session_verdict(sessions)) is not None:
        return v

    merged = [p for p in prs if p.merged]
    issue_open = issue_state.state == "open"
    if merged:
        reason = f"PR #{merged[0].number} merged"
        if issue_open:
            return Verdict(DONE, reason + "、issue は open（残作業の dispatch かクローズを提案）", True)
        return Verdict(DONE, reason)
    if prs:
        reason = f"PR #{prs[0].number} が未マージで closed"
        if issue_open:
            return Verdict(NEEDS_OWNER, reason + "、issue は open（捨てたのか作り直し中かを会話から）")
        return Verdict(DONE, reason)
    if issue_open:
        return Verdict(READ_CONVERSATION, "PR 無し・issue open（最後のターンで成果を出し切っていれば終了）", True)
    return Verdict(DONE, "PR 無し・issue closed")


def judge_pr(sessions: list[Session], pr: PullRequest) -> Verdict:
    """issue を持たない PR の束。PR の state が材料（merged / 未マージで closed は終了、open は未了）。"""
    if pr.state == "open":
        return Verdict(UNFINISHED, f"PR #{pr.number} が {'draft' if pr.draft else 'open'}")
    if (v := _session_verdict(sessions)) is not None:
        return v
    if pr.merged:
        return Verdict(DONE, f"PR #{pr.number} merged")
    return Verdict(DONE, f"PR #{pr.number} が未マージで closed")
