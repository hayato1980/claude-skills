"""`list_sessions` の結果を読み、issue ごとの束に分ける。ネットワークには触らない。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from . import results

ARCHIVED = "SESSION_STATUS_ARCHIVED"
PENDING = "SESSION_STATUS_PENDING"  # 上限などでまだ起動していない
RUNNING = "SESSION_STATUS_RUNNING"
_ISSUE_TAG = re.compile(r"^issue-(\d+)$")
_PR_TAG = re.compile(r"^pr-(\d+)$")
_ISSUE_BRANCH = re.compile(r"claude/issue-(\d+)")
_BUCKET_PREFIX = "SESSION_STATUS_BUCKET_"
# 判定表（judge.py）が前提にしている値。これ以外は黙って「終了」に倒さず止める（アーカイブは戻しにくい副作用）。
BUCKET_WORKING = _BUCKET_PREFIX + "WORKING"
BUCKET_BLOCKED = _BUCKET_PREFIX + "BLOCKED"
BUCKET_FAILED = _BUCKET_PREFIX + "FAILED"
KNOWN_BUCKETS = frozenset({BUCKET_WORKING, BUCKET_BLOCKED, BUCKET_FAILED, _BUCKET_PREFIX + "REVIEW_READY", _BUCKET_PREFIX + "COMPLETED"})


STOP_AFTER_ARCHIVED_SESSIONS = 200  # 末尾からアーカイブ済みの行がこの件数続いたら打ち切る。ページ数ではなく件数で数える（1 ページの件数を変えても判定が変わらない。#98）
LIST_SESSIONS_LIMIT = 20  # `list_sessions` を呼ぶときの `limit`。散文（runbook 手順 1）と stderr の指示の値の正本はここ（#98）
LIST_TRIGGERS_LIMIT = 100  # `list_triggers` を呼ぶときの `limit`。`self-archive` の呼び足しの値の正本はここ（#150）
CLOSEOUT_LIST_SESSIONS_LIMIT = 100  # `session-closeout` の束ねは全ページを読むので大きく取る（呼び足しを増やさないため。#123）


def repo_from_remote_url(url: str) -> str:
    """`git remote get-url` の値から `owner/repo` を取る（https / ssh / プロキシ経由の形に対応）。"""
    parts = [p for p in re.split(r"[/:]", url.strip().removesuffix(".git")) if p]
    if len(parts) < 2:
        raise ValueError(f"リモート URL から owner/repo を読めない: {url!r}")
    return f"{parts[-2]}/{parts[-1]}"


def issue_branch(issue: int) -> str:
    return f"claude/issue-{issue}"


def issue_of(head: str | None) -> int | None:
    """`issue_branch` の逆。`claude/issue-<N>`（`owner:` 付きも可）なら N。"""
    if not head:
        return None
    m = _ISSUE_BRANCH.fullmatch(head.split(":", 1)[-1])
    return int(m.group(1)) if m else None


def issue_tag(issue: int) -> str:
    return f"issue-{issue}"


def pr_tag(pr: int) -> str:
    return f"pr-{pr}"


def bucket_short(bucket: str) -> str:
    return bucket.removeprefix(_BUCKET_PREFIX).lower()


@dataclass(frozen=True)
class SourceRef:
    """`session_context.sources[].git_repository` の 1 要素の url と revision。"""

    url: str | None
    revision: str | None


def _is_repo(url: str | None, repo: str) -> bool:
    """source の URL が `repo`（`owner/repo`）か。大文字小文字と `.git` は無視する。"""
    return (url or "").rstrip("/").removesuffix(".git").lower() == f"https://github.com/{repo}".lower()


def _source_ref(context: dict[str, Any] | None, linked_repo: str | None) -> SourceRef:
    """`linked_repo` があれば、全要素からそのリポの source を選ぶ（`add_repo` で足したリポは起動時のリポの後ろに並ぶ）。無ければ先頭（除外の理由にも出る）。"""
    sources = (context or {}).get("sources") or [{}]
    repositories = [s.get("git_repository") or {} for s in sources]
    found = next((r for r in repositories if linked_repo and _is_repo(r.get("url"), linked_repo)), repositories[0])
    return SourceRef(url=found.get("url"), revision=found.get("revision"))


@dataclass(frozen=True)
class Session:
    id: str
    status: str
    bucket: str
    tags: tuple[str, ...]
    revision: str | None
    repo_url: str | None
    title: str
    # list_sessions の行には session_context が無い（get_session / create_session にだけ載る。#31）。行から作った値は False で、repo_url と revision は未確認。
    context_known: bool = True
    # list_sessions の行の created_at（ISO 8601）。無い行は None（打ち切りの根拠にしない）。
    created_at: datetime | None = None
    # get_session の `parent_session_id`（`session_` 接頭辞に揃える）。list_sessions の行からは読まない。
    parent_id: str | None = None

    def issue_numbers(self) -> list[int]:
        return [int(m.group(1)) for t in self.tags if (m := _ISSUE_TAG.match(t))]

    def pr_numbers(self) -> list[int]:
        return [int(m.group(1)) for t in self.tags if (m := _PR_TAG.match(t))]

    def lacks_issue_and_pr_tags(self) -> bool:
        """issue-<番号> / pr-<番号> のタグが一つも無いか（`tdd` などほかのタグは数えない）。"""
        return not self.issue_numbers() and not self.pr_numbers()

    def in_repo(self, repo: str) -> bool:
        return _is_repo(self.repo_url, repo)

    def role(self, issue: int) -> str:
        """役割は revision で見る（tags のフロー語では見ない → dev-workflow の runbook「相手を引く」）。"""
        return self.role_on(issue_branch(issue))

    def reviews(self, head_branch: str) -> bool:
        """revision が対象ブランチ（issue なら `claude/issue-<番号>`、PR なら head ブランチ名）そのものならレビュー側。"""
        return self.revision == head_branch

    def role_on(self, head_branch: str) -> str:
        return "レビュー側" if self.reviews(head_branch) else "修正側"


@dataclass(frozen=True)
class Page:
    sessions: list[Session]
    has_more: bool
    last_id: str | None


def parse_timestamp(text: str) -> datetime:
    """ISO 8601（`Z` つきも可）を、時刻帯つきの datetime にする。時刻帯が無ければ UTC とみなす。"""
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError(f"時刻として読めない: {text!r}（ISO 8601 で渡す）") from e
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _lenient_timestamp(text: str | None) -> datetime | None:
    """行の created_at。読めない値は None に倒す（打ち切りの根拠にしない）。--since 側の入力は parse_timestamp で厳格に見る。"""
    if not text:
        return None
    try:
        return parse_timestamp(text)
    except ValueError:
        return None


def _session(row: dict[str, Any]) -> Session:
    return Session(
        id=row["id"],
        status=row.get("session_status", ""),
        bucket=row.get("status_bucket") or "",
        tags=tuple(row.get("tags") or ()),
        revision=None,
        repo_url=None,
        title=row.get("title", ""),
        context_known=False,
        created_at=_lenient_timestamp(row.get("created_at")),
    )


def validate_buckets(pages: list[Page]) -> None:
    """生きた行の status_bucket が既知の値かを確かめる。"""
    for page in pages:
        for s in page.sessions:
            if s.status != ARCHIVED and s.bucket not in KNOWN_BUCKETS:
                raise ValueError(f"{s.id} の status_bucket が想定外: {s.bucket or None!r}（既知: {sorted(KNOWN_BUCKETS)}）")


def page_from(page: results.SessionsPage) -> Page:
    return Page(
        sessions=[_session(r) for r in page.rows],
        has_more=page.has_more,
        last_id=page.last_id,
    )


def is_truncated(pages: list[Page], stop_after: int | None = None) -> bool:
    """続きがあるのに、末尾から `stop_after` 件がアーカイブ済みの行なので打ち切ってよい、か。

    一覧は新しい順なので、アーカイブ済みの行が続けばその先も古いアーカイブ済みとみなす（実測: #31）。
    ページ数ではなく行数で数える。ページ数だと `limit` を小さくしただけで打ち切りが早まり、
    その先の生きたセッションを落とす（#98）。
    空のページ（`has_more=true` なのに 0 件）は連続に数えず、そこで数えるのをやめる。取得の失敗の疑いがあり、
    それで「古いアーカイブ済みが続いた」と決めると未取得の生きたセッションを落とすため、続きを引かせる。
    """
    if stop_after is None or not pages or not pages[-1].has_more:
        return False
    run = 0
    for page in reversed(pages):
        if not page.sessions:
            return False
        for s in reversed(page.sessions):
            if s.status != ARCHIVED:
                return run >= stop_after
            run += 1
            if run >= stop_after:
                return True
    return False


TRUNCATED = "truncated"
OLDER = "older"


def stop_reason(pages: list[Page], since: datetime | None) -> str | None:
    """続きがあっても、これ以上ページを読まずに判定してよいなら、その理由（`TRUNCATED`: `is_truncated`、`OLDER`: `is_older_than`）。読み続けるなら None。判定はここの 1 か所。"""
    if is_truncated(pages, STOP_AFTER_ARCHIVED_SESSIONS):
        return TRUNCATED
    return OLDER if is_older_than(pages, since) else None


def is_older_than(pages: list[Page], since: datetime | None) -> bool:
    """続きがあるのに、末尾のページが `since` より前の行に届いたので打ち切ってよい、か。

    一覧は新しい順で、対象のセッションは対象（issue / PR）の作成時刻より前には作られない。
    created_at の無い行は根拠にしない（その行だけでは「届いた」と決めない）。
    """
    if since is None or not pages or not pages[-1].has_more:
        return False
    return any(s.created_at is not None and s.created_at < since for s in pages[-1].sessions)


def normalize_session_id(raw: str) -> str:
    """CCR の環境変数は `cse_<id>`、list_sessions / get_session の id は `session_<id>`（接尾辞が同じ）。`session_` に揃える。"""
    return "session_" + raw.removeprefix("cse_").removeprefix("session_")


def session_from(detail: results.SessionDetail, linked_repo: str | None) -> Session:
    """`repo_url` と `revision` を読む source は `_source_ref` が選ぶ。

    `linked_repo` は、対象との結びつきを id（親子・dispatch の記録）で確かめられる呼び手だけが渡す。`issue-<番号>` タグはリポを区別しないので、
    一覧から引くときは None にする（先頭の source が別リポの、同じ番号のセッションを混ぜない）。"""
    body = detail.body
    ref = _source_ref(detail.context, linked_repo)
    return Session(id=detail.id, status=body.get("session_status", ""), bucket="", tags=tuple(body.get("tags") or ()),
                   revision=ref.revision, repo_url=ref.url, title=body.get("title", ""),
                   parent_id=normalize_session_id(body["parent_session_id"]) if body.get("parent_session_id") else None)


def fill_session_context(pages: list[Page], details: dict[str, SourceRef]) -> list[Page]:
    """source が未確認の行に、`get_session` で読んだリポジトリと revision を足す。"""
    out = []
    for page in pages:
        sessions = [
            replace(s, repo_url=details[s.id].url, revision=details[s.id].revision, context_known=True)
            if s.id in details else s
            for s in page.sessions
        ]
        out.append(replace(page, sessions=sessions))
    return out


@dataclass
class Grouping:
    bundles: dict[int, list[Session]]
    excluded: list[tuple[Session, str]]
    archived: int
    needs_context: list[Session]
    pr_bundles: dict[int, list[Session]] = field(default_factory=dict)  # `pr-<番号>` タグの束（issue を持たない PR）
    truncated_after: int | None = None  # 打ち切ったとき、末尾から続いたアーカイブ済みの件数


def _wanted(n: int, only: set[int] | None, narrowed: bool) -> bool:
    """絞り込みが無ければ全部、絞り込みがあれば `only` に入っているものだけ（渡していない側の種類は対象にしない）。"""
    return n in only if only is not None else not narrowed


def group(pages: list[Page], self_id: str | None, issues: set[int] | None, repo: str,
          truncated_after: int | None = None, prs: set[int] | None = None) -> Grouping:
    """archive 済み・自分・別リポのセッションを除き、`issue-<番号>` タグで束ねる。同じ id は 1 回だけ数える。"""
    bundles: dict[int, list[Session]] = {}
    pr_bundles: dict[int, list[Session]] = {}
    excluded: list[tuple[Session, str]] = []
    archived = 0
    needs_context: list[Session] = []
    seen: set[str] = set()
    for page in pages:
        for s in page.sessions:
            if s.id in seen:
                continue
            seen.add(s.id)
            if s.status == ARCHIVED:
                archived += 1
                continue
            if s.id == self_id:
                excluded.append((s, "自分自身"))
                continue
            if s.lacks_issue_and_pr_tags():
                excluded.append((s, "issue-<番号> / pr-<番号> タグが無い（手で開いたセッション）"))
                continue
            numbers, pr_numbers = s.issue_numbers(), s.pr_numbers()
            # --issue / --pr のどちらかを渡したら、渡していない側の種類は対象にしない。
            narrowed = issues is not None or prs is not None
            targets = [n for n in numbers if _wanted(n, issues, narrowed)]
            pr_targets = [n for n in pr_numbers if _wanted(n, prs, narrowed)]
            if not targets and not pr_targets:
                excluded.append((s, "引数で指定した issue / PR ではない"))
                continue
            if not s.context_known:
                needs_context.append(s)
                continue
            if not s.in_repo(repo):
                reason = "source のリポジトリが無い" if s.repo_url is None else f"別リポ（{s.repo_url}）のセッション"
                excluded.append((s, reason))
                continue
            for n in targets:
                bundles.setdefault(n, []).append(s)
            for n in pr_targets:
                pr_bundles.setdefault(n, []).append(s)
    return Grouping(bundles=dict(sorted(bundles.items())), pr_bundles=dict(sorted(pr_bundles.items())), excluded=excluded, archived=archived, needs_context=needs_context,
                    truncated_after=truncated_after)
