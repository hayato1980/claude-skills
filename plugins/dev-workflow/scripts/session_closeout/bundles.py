"""`list_sessions` の結果ファイルを読み、issue ごとの束に分ける。ネットワークには触らない。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARCHIVED = "SESSION_STATUS_ARCHIVED"
_ISSUE_TAG = re.compile(r"^issue-(\d+)$")
_PR_TAG = re.compile(r"^pr-(\d+)$")
_BUCKET_PREFIX = "SESSION_STATUS_BUCKET_"
# 判定表（judge.py）が前提にしている値。これ以外は黙って「終了」に倒さず止める（アーカイブは戻しにくい副作用）。
BUCKET_WORKING = _BUCKET_PREFIX + "WORKING"
BUCKET_BLOCKED = _BUCKET_PREFIX + "BLOCKED"
BUCKET_FAILED = _BUCKET_PREFIX + "FAILED"
KNOWN_BUCKETS = frozenset({BUCKET_WORKING, BUCKET_BLOCKED, BUCKET_FAILED, _BUCKET_PREFIX + "REVIEW_READY", _BUCKET_PREFIX + "COMPLETED"})


EXIT_INCOMPLETE = 2
EXIT_NEEDS_CONTEXT = 3
STOP_AFTER_ARCHIVED_SESSIONS = 200  # 末尾からアーカイブ済みの行がこの件数続いたら打ち切る。ページ数ではなく件数で数える（1 ページの件数を変えても判定が変わらない。#98）
LIST_SESSIONS_LIMIT = 20  # `list_sessions` を呼ぶときの `limit`。散文（runbook 手順 1）と stderr の指示の値の正本はここ（#98）
CLOSEOUT_LIST_SESSIONS_LIMIT = 100  # `session-closeout` の束ねは全ページを読むので大きく取る（呼び足しを増やさないため。#123）


def repo_from_remote_url(url: str) -> str:
    """`git remote get-url` の値から `owner/repo` を取る（https / ssh / プロキシ経由の形に対応）。"""
    parts = [p for p in re.split(r"[/:]", url.strip().removesuffix(".git")) if p]
    if len(parts) < 2:
        raise ValueError(f"リモート URL から owner/repo を読めない: {url!r}")
    return f"{parts[-2]}/{parts[-1]}"


def issue_branch(issue: int) -> str:
    return f"claude/issue-{issue}"


def bucket_short(bucket: str) -> str:
    return bucket.removeprefix(_BUCKET_PREFIX).lower()


@dataclass(frozen=True)
class SourceRef:
    """`session_context.sources[0].git_repository` の url と revision。"""

    url: str | None
    revision: str | None


def _source_ref(context: dict[str, Any] | None) -> SourceRef:
    sources = (context or {}).get("sources") or [{}]
    git_repository = sources[0].get("git_repository") or {}
    return SourceRef(url=git_repository.get("url"), revision=git_repository.get("revision"))


@dataclass(frozen=True)
class Session:
    id: str
    status: str
    bucket: str
    tags: tuple[str, ...]
    revision: str | None
    repo_url: str | None
    title: str
    # list_sessions の行には session_context が無い（get_session / create_session にだけ載る。#31）。
    context_known: bool = True
    # list_sessions の行の created_at（ISO 8601）。無い行は None（打ち切りの根拠にしない）。
    created_at: datetime | None = None
    # get_session の `parent_session_id`（`session_` 接頭辞に揃える）。list_sessions の行からは読まない。
    parent_id: str | None = None

    def issue_numbers(self) -> list[int]:
        return [int(m.group(1)) for t in self.tags if (m := _ISSUE_TAG.match(t))]

    def pr_numbers(self) -> list[int]:
        return [int(m.group(1)) for t in self.tags if (m := _PR_TAG.match(t))]

    def in_repo(self, repo: str) -> bool:
        """source の URL が対象リポ（`owner/repo`）か。大文字小文字と `.git` は無視する。"""
        url = (self.repo_url or "").rstrip("/").removesuffix(".git")
        return url.lower() == f"https://github.com/{repo}".lower()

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
    if "id" not in row:
        raise ValueError(f"list_sessions の行に id が無い: {sorted(row)}（手で抜いた行から落ちていないか）")
    status = row.get("session_status", "")
    bucket = row.get("status_bucket")
    context = row.get("session_context")
    ref = _source_ref(context)
    return Session(
        id=row["id"],
        status=status,
        bucket=bucket or "",
        tags=tuple(row.get("tags") or ()),
        revision=ref.revision,
        repo_url=ref.url,
        title=row.get("title", ""),
        context_known=context is not None,
        created_at=_lenient_timestamp(row.get("created_at")),
    )


def validate_buckets(pages: list[Page]) -> None:
    """生きた行の status_bucket が既知の値かを確かめる。判定に使う経路（gate / 締め）だけが呼ぶ。counterpart は使わないので呼ばない。"""
    for page in pages:
        for s in page.sessions:
            if s.status != ARCHIVED and s.bucket not in KNOWN_BUCKETS:
                raise ValueError(f"{s.id} の status_bucket が想定外: {s.bucket or None!r}（既知: {sorted(KNOWN_BUCKETS)}）")


def parse_page(text: str, *, allow_missing_data: bool = False) -> Page:
    """保存された結果ファイル（ラッパー行つき）か、素の JSON のどちらかを読む。

    `data` の無い結果は既定では読めない（取り違えたファイルや壊れた一覧を「空の最終ページ」と読まないため）。
    子の無いセッションからの `children=true` だけが `data` の無い短い結果を返す（#127）ので、その呼び出し元だけが `allow_missing_data` で空として読む。
    """
    payload: Any = None
    for line in text.splitlines():
        if line.lstrip().startswith('{"ccr"'):
            payload = json.loads(line)
            break
    if payload is None:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"list_sessions の結果として読めない: JSON 行が見つからない ({e})") from e
    body = payload.get("ccr", payload)
    if "data" not in body and not allow_missing_data:
        raise ValueError(f"list_sessions の結果として読めない: data キーが無い (keys={sorted(body)})")
    return Page(
        sessions=[_session(r) for r in body.get("data", [])],
        has_more=bool(body.get("has_more")),
        last_id=body.get("last_id"),
    )


def load_pages(paths: list[Path]) -> list[Page]:
    pages = []
    for p in paths:
        try:
            pages.append(parse_page(p.read_text(encoding="utf-8")))
        except ValueError as e:
            raise ValueError(f"{p}: {e}") from e
    return pages


def is_truncated(pages: list[Page], stop_after: int | None = None) -> bool:
    """続きがあるのに、末尾から `stop_after` 件がアーカイブ済みの行なので打ち切ってよい、か。

    一覧は新しい順なので、アーカイブ済みの行が続けばその先も古いアーカイブ済みとみなす（実測: #31）。
    ページ数ではなく行数で数える。ページ数だと `limit` を小さくしただけで打ち切りが早まり、
    その先の生きたセッションを落とす（#98）。
    空のページ（`has_more=true` なのに 0 件）は連続に数えず、そこで数えるのをやめる。取得の失敗や手で作ったページの疑いがあり、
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


def is_older_than(pages: list[Page], since: datetime | None) -> bool:
    """続きがあるのに、末尾のページが `since` より前の行に届いたので打ち切ってよい、か。

    一覧は新しい順で、対象のセッションは対象（issue / PR）の作成時刻より前には作られない。
    created_at の無い行は根拠にしない（その行だけでは「届いた」と決めない）。
    """
    if since is None or not pages or not pages[-1].has_more:
        return False
    return any(s.created_at is not None and s.created_at < since for s in pages[-1].sessions)


def next_after_id(pages: list[Page]) -> str | None:
    """取得順に渡されたページが揃っていれば None、続きがあれば次に渡す `after_id` を返す。

    ページの JSON は自分がどの `after_id` で引かれたかを持たないので、途中のページの抜けは検出できない。
    検出できるのは順序の崩れ（最終ページが末尾に無い）だけで、それは ValueError にする。
    打ち切るかどうか（`is_truncated` / `is_older_than`）は `read_listing` が 1 回だけ判定する。
    """
    for i, page in enumerate(pages[:-1]):
        if not page.has_more:
            raise ValueError(f"{i + 1} 枚目が最終ページ（has_more=false）なのに後ろにページがある。取得順に渡す")
    return pages[-1].last_id if pages[-1].has_more else None


def _detail_body(text: str) -> dict[str, Any]:
    payload: Any = None
    for line in text.splitlines():
        if line.lstrip().startswith("{"):
            try:
                payload = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if payload is None:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"get_session の結果として読めない: JSON 行が見つからない ({e})") from e
    body: dict[str, Any] = payload.get("ccr", payload)
    if "id" not in body or "session_context" not in body:
        raise ValueError(f"get_session の結果として読めない: id / session_context が無い (keys={sorted(body)})")
    return body


def parse_session_detail(text: str) -> tuple[str, SourceRef]:
    """`get_session` の結果ファイルから (id, リポジトリ URL, revision) を読む。"""
    body = _detail_body(text)
    return body["id"], _source_ref(body["session_context"])


def normalize_session_id(raw: str) -> str:
    """CCR の環境変数は `cse_<id>`、list_sessions / get_session の id は `session_<id>`（接尾辞が同じ）。`session_` に揃える。"""
    return "session_" + raw.removeprefix("cse_").removeprefix("session_")


def detail_session(text: str) -> Session:
    """`get_session` の結果ファイルから、行と同じ形の Session を作る（タグ・状態・リポジトリ・revision を持つ）。"""
    body = _detail_body(text)
    ref = _source_ref(body["session_context"])
    return Session(id=body["id"], status=body.get("session_status", ""), bucket="", tags=tuple(body.get("tags") or ()),
                   revision=ref.revision, repo_url=ref.url, title=body.get("title", ""),
                   parent_id=normalize_session_id(body["parent_session_id"]) if body.get("parent_session_id") else None)


def load_details(paths: list[Path]) -> dict[str, SourceRef]:
    details: dict[str, SourceRef] = {}
    for p in paths:
        try:
            sid, ref = parse_session_detail(p.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ValueError(f"{p}: {e}") from e
        details[sid] = ref
    return details


def fill_session_context(pages: list[Page], details: dict[str, SourceRef]) -> list[Page]:
    """`session_context` を持たない行に、`get_session` で読んだリポジトリと revision を足す。"""
    out = []
    for page in pages:
        sessions = [
            replace(s, repo_url=details[s.id].url, revision=details[s.id].revision, context_known=True)
            if not s.context_known and s.id in details else s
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
            numbers, pr_numbers = s.issue_numbers(), s.pr_numbers()
            if not numbers and not pr_numbers:
                excluded.append((s, "issue-<番号> / pr-<番号> タグが無い（手で開いたセッション）"))
                continue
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


class ListingIncomplete(Exception):
    """続きのページが要る。メッセージは次に引く `after_id` を含み、そのまま stderr に出す。"""


def read_listing(page_paths: list[Path], session_paths: list[Path], *, confirm_all: bool = False,
                 since: datetime | None = None, limit: int = LIST_SESSIONS_LIMIT) -> tuple[list[Page], bool]:
    """結果ファイルを読み、ページの不足を検出し、`get_session` の結果で `session_context` を補う。

    `confirm_all` のときは、行に載っている `session_context` を信じず、`get_session` の結果がある行だけ確かめ済みとする。
    `limit` は不足時に stderr へ出す呼び足しの件数（最初の 1 回と同じ値を呼び出し元が渡す）。
    戻り値は (ページ, 打ち切ったか)。不足は ListingIncomplete、読めない入力は ValueError / OSError。
    """
    pages = load_pages(page_paths)
    after_id = next_after_id(pages)  # 順序の誤りはここで検出する
    truncated = is_truncated(pages, STOP_AFTER_ARCHIVED_SESSIONS) or is_older_than(pages, since)
    if after_id is not None and not truncated:
        raise ListingIncomplete(f'ページが足りない: list_sessions(mine=true, limit={limit}, after_id="{after_id}") の結果を末尾に足す')
    if confirm_all:
        pages = [replace(p, sessions=[replace(s, context_known=False) for s in p.sessions]) for p in pages]
    return fill_session_context(pages, load_details(session_paths)), truncated


def needs_context_message(sessions: list[Session]) -> str:
    ids = " ".join(s.id for s in sessions)
    return f"list_sessions の行に session_context が無い。次の id を get_session で引き、保存された結果を --session で 1 つずつ足す: {ids}"
