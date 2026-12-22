"""呼び足しのループ: 判定（`solve`）が足りない結果を `Need` で頼み、`drive` が `call` 行にして終了コード 2 で返す。

結果の出どころは `Results` の adapter が持つ: 既定は記録（jsonl）の起点より後（`TranscriptResults`）、予備は保存ファイル（`FileResults`）。
`solve` は状態を持たない（ディスクにも置かない）。既定の締めだけは、MCP の結果が揃った後に GitHub の REST を読む。毎回、頼んだ結果が揃っているかを最初から確かめ直す（ディスクに状態を置かない。→ 判断 0018）。
stdout の行頭の語: `call <tool> <json>` / `rerun --cursor <uuid>`（ファイル渡しは `append-file`）/ 判定（`found` `none` `ambiguous` `pass` `stop`）。
既定の締めだけは、判定が表 / JSON（`Report`）で、行頭の語で始まらない出力が終了コード 0 で返る。
終了コード: 0 = 判定（既定の締めは表 / JSON）/ 4 = `gate` が止まる / 1 = 人へ渡す / 2 = 呼び足しが要る。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeVar

from . import results as results_mod
from . import transcript
from .environment import current_session_id
from .results import Body

EXIT_VERDICT = 0
EXIT_HANDOFF = 1
EXIT_CALL = 2
EXIT_STOP = 4  # `gate` が止まる（判定の一種。`Stop`）
STEP_PREFIX = "次:"  # 標準エラーに出す、次の動きの行の先頭。標準出力の行頭の語（`call` / `rerun` / `do` / 判定）とは別
RERUN_STEP = f"{STEP_PREFIX} call 行を引数のまま全部呼び、最後の rerun 行の引数を付けて同じコマンドを再実行する"
APPEND_FILE_STEP = f"{STEP_PREFIX} call 行を引数のまま全部呼び、結果を保存したファイルを引数に足して同じコマンドを再実行する"
HANDOFF_STEP = f"{STEP_PREFIX} 機械では進められない。上の理由を伝えて人へ渡す"
# 標準出力の行頭の語 → 次の動き。表示の順もこの順。`counterpart` は呼び出し側に依らない意味だけを言い、ポークに固有の指示は `roundtrip` の表だけが持つ。
COUNTERPART_STEPS = {
    "found": f"{STEP_PREFIX} 出た session id が相手",
    "none": f"{STEP_PREFIX} 相手はいない（正常）",
    "ambiguous": f"{STEP_PREFIX} どれも相手としない。1 本を選ばず、人へ渡す",
}
ROUNDTRIP_STEPS = {
    "none": f"{STEP_PREFIX} 相手はいない（正常）。ポークは飛ばす",
    "do": f"{STEP_PREFIX} do 行を、出た順に引数のまま呼ぶ（成功した行は結果を見て再実行しない。最初に失敗した行（`create_trigger` の `run_once_at` の拒否を含む）で止め、残りは呼ばずに、張り直さず同じサブコマンドを再実行する）",
    "warn": f"{STEP_PREFIX} warn 行の予約は `end` が拾えない。往復の予約なら `delete_trigger` で手で消し、往復と無関係なら無視する",
    "next-checkin": f"{STEP_PREFIX} next-checkin の時刻を、待っている相手（ポーク済みか）と一緒に、そのターンの最後の要約に書く",
    "hold": f"{STEP_PREFIX} オーナー待ち（`hold owner-merge` はマージ、`hold owner` はマージや判断）。次のチェックインを張らない。起きるのは購読の PR イベント（merged・コメント）か相手のポーク",
    "give-up": f"{STEP_PREFIX} 打ち切り。人へ渡す",
    "nothing": f"{STEP_PREFIX} 消すものは無い",
}
MAX_REASKS = 3  # 同じ呼び足しを頼んでも合う結果が無いまま、この回数の再実行を重ねたら人へ渡す


@dataclass(frozen=True)
class Need:
    """次に呼んでほしい MCP の呼び出し。"""

    tool: str
    args: dict[str, Any]

    def line(self) -> str:
        return f"call {self.tool} {json.dumps(self.args, ensure_ascii=False, separators=(',', ':'))}"


@dataclass(frozen=True)
class Verdict:
    kind: str  # found | none | ambiguous
    ids: tuple[str, ...] = ()

    def line(self) -> str:
        return f"{self.kind} {','.join(self.ids)}".strip()

    def next_steps(self) -> tuple[str, ...]:
        return steps_for(COUNTERPART_STEPS, [self.kind])


@dataclass(frozen=True)
class Stop:
    """dispatch を止める判定。理由を 1 行ずつ（`stop <コード> <理由>`）出し、終了コード 4。"""

    lines: tuple[str, ...]

    def line(self) -> str:
        return "\n".join(self.lines)

    def next_steps(self) -> tuple[str, ...]:
        return ()


@dataclass(frozen=True)
class Report:
    """判定が文章（表・JSON）になる問い合わせ（既定の締め）の結果。そのまま出し、終了コード 0。"""

    text: str

    def line(self) -> str:
        return self.text

    def next_steps(self) -> tuple[str, ...]:
        return ()


class Ask(Exception):
    """足りない結果。`solve` の中から投げ、`drive` が `call` 行にして終了コード 2 で返す。"""

    def __init__(self, needs: list[Need]) -> None:
        self.needs = needs


class Handoff(Exception):
    """機械では進められない。理由を stderr に出し、終了コード 1 で人へ渡す。自分で回復できるときは `step` に次の動きを持たせる。"""

    def __init__(self, reason: str, step: str = HANDOFF_STEP) -> None:
        super().__init__(reason)
        self.step = step


HANDOFF_ERRORS = (Handoff, OSError, ValueError, KeyError)  # 人へ渡す例外の組。`launch`（setup）と `drive`（solve）が同じ組を捕まえ、`hand_off` で出す


def hand_off(error: Exception, note: str, with_verdict_steps: bool) -> int:
    """人へ渡す: 理由と `note` を標準エラーに出し、次の動きを足して終了コード 1。出し方はここだけが持つ（失敗した段・例外の種類によらず同じ言い分）。"""
    print(f"{error}{note}", file=sys.stderr)
    say_next_steps(with_verdict_steps, error.step if isinstance(error, Handoff) else HANDOFF_STEP)
    return EXIT_HANDOFF


class Results(Protocol):
    def get(self, need: Need) -> Body | None:
        """頼んだ呼び出しの結果。まだ無ければ None。呼び出しの失敗は Handoff。"""

    def rerun(self, needs: list[Need]) -> str:
        """`call` 行の次に出す最後の行。引数の書き換え・呼び足しを重ねすぎなら Handoff。"""


class Outcome(Protocol):
    """`solve` の結果。`line()` が標準出力、`next_steps()` が標準エラーの次の動きの行（無ければ空）。"""

    def line(self) -> str: ...

    def next_steps(self) -> tuple[str, ...]: ...


Solve = Callable[[Results], Outcome]  # 足りない結果は `Ask` を投げて頼む


def steps_for(table: dict[str, str], words: Iterable[str]) -> tuple[str, ...]:
    """表の順に、出た語（行頭の語）の次の動きだけを返す。"""
    present = set(words)
    return tuple(text for word, text in table.items() if word in present)


def say_next_steps(enabled: bool, *lines: str) -> None:
    """次の動きの行を標準エラーに出す（`enabled` のときだけ）。"""
    if enabled:
        for line in lines:
            print(line, file=sys.stderr)


_BodyT = TypeVar("_BodyT")


def require(results: Results, need: Need, kind: type[_BodyT]) -> _BodyT:
    """`need` の結果（型は `kind`）を返す。まだ無ければ `Ask`。"""
    body = results.get(need)
    if body is None:
        raise Ask([need])
    assert isinstance(body, kind)
    return body


def gather(results: Results, needs: list[Need]) -> None:
    """互いに独立な呼び足しを、足りないものだけまとめて `Ask` する（1 回の出力に `call` 行を並べる。往復を減らす）。揃っていれば何もしない。"""
    missing = [n for n in needs if results.get(n) is None]
    if missing:
        raise Ask(missing)


def drive(solve: Solve, results: Results, *, with_verdict_steps: bool = False, note: str = "") -> int:
    """呼び足しの次の動きは、全サブコマンドで標準エラーに足す。`with_verdict_steps` が真なら、判定と人へ渡す行の次の動きも足す（`counterpart` と `roundtrip`）。
    人へ渡すときは、理由の末尾に `note` を足す。"""
    try:
        try:
            out = solve(results)
        except Ask as ask:
            needs = ask.needs
            last = results.rerun(needs)
        else:
            print(out.line())
            say_next_steps(with_verdict_steps, *out.next_steps())
            return EXIT_STOP if isinstance(out, Stop) else EXIT_VERDICT
    except HANDOFF_ERRORS as e:
        return hand_off(e, note, with_verdict_steps)
    print("\n".join([*(n.line() for n in needs), last]))
    print(RERUN_STEP if last.startswith("rerun") else APPEND_FILE_STEP, file=sys.stderr)
    return EXIT_CALL


class TranscriptResults:
    """記録の起点（`cursor`）より後の呼び出しだけを数える。引数が頼んだものと完全に一致する呼び出しの結果だけが結果になる。"""

    def __init__(self, record: transcript.Record, cursor: str) -> None:
        self.cursor = cursor
        self._since = record.after(cursor)
        self._asked: list[Need] = []

    @classmethod
    def from_record(cls, record: transcript.Record, cursor: str | None) -> TranscriptResults:
        start = cursor or record.last_uuid()
        if start is None:
            raise Handoff("記録にイベントが無く、起点を決められない")
        return cls(record, start)

    def get(self, need: Need) -> Body | None:
        self._asked.append(need)
        matching = [c for c in self._since.calls(need.tool) if c.input == need.args]
        if not matching:
            return None
        call = matching[-1]
        if call.is_error:
            raise Handoff(f"{need.tool} の呼び出しが失敗した: {call.text[:200]}")
        return results_mod.read(need.tool, transcript.result_text(call.text), need.args)

    def rerun(self, needs: list[Need]) -> str:
        """同じ呼び足しを頼んだ再実行の回数で数える（前の再実行の出力に、今回と同じ `call` 行がすべて載っていたもの）。
        呼び足しが 1 段ずつ進んでいる間は、頼む中身が変わるので数が増えない。"""
        self._reject_rewritten(needs)
        lines = [n.line() for n in needs]
        same = [c for c in self._since.bash_calls() if f"--cursor {self.cursor}" in str(c.input.get("command", "")) and _has_lines(c.text, lines)]
        if len(same) >= MAX_REASKS:
            raise Handoff(f"同じ呼び足しを {MAX_REASKS} 回頼んだが、合う結果が記録に無い（{'; '.join(lines)}）。記録に結果が書かれていない可能性がある")
        return f"rerun --cursor {self.cursor}"

    def _reject_rewritten(self, needs: list[Need]) -> None:
        """足りないツールに、頼んでいない引数の呼び出しがあれば、引数が書き換えられたとみなす。
        頼んだものが全部分かるここで比べる（`get` の時点では、後から頼むものの呼び出しと区別できない）。"""
        for tool in dict.fromkeys(n.tool for n in needs):
            asked = [n.args for n in self._asked if n.tool == tool]
            for call in self._since.calls(tool):
                if call.input not in asked:
                    raise Handoff(f"頼んだ引数と違う {tool} の呼び出しがある（引数が書き換えられた）: {json.dumps(call.input, ensure_ascii=False)}")


def _has_lines(text: str, lines: list[str]) -> bool:
    """出力（保存ファイルに落ちていれば、その中身）に `lines` がすべて載っているか。読めない出力は「同じ呼び足しではない」として数えない。"""
    try:
        shown = transcript.result_text(text).splitlines()
    except (OSError, ValueError):
        return False
    return all(line in shown for line in lines)


class FileResults:
    """予備: 保存ファイルから読む。ページを持つツール（`list_sessions` / `list_triggers`）はページを取得順に、`get_session` は id で引く。"""

    def __init__(self, pages: list[Path], sessions: list[Path], children: Path | None = None, triggers: list[Path] | None = None) -> None:
        self._sessions = sessions
        self._children = children
        # ツール名 → 取得順のページのファイル。ページを持つツールを足すときは、ここに 1 行足し、ページの型を `results.PagedBody` に加える。
        self._paged = {"list_sessions": pages, "list_triggers": triggers or []}
        self._asked: dict[str, int] = {}

    def get(self, need: Need) -> Body | None:
        if need.tool == "list_sessions" and need.args.get("children"):
            return self._read(need, self._children) if self._children else None
        if need.tool in self._paged:
            # ページは取得順に渡される。`solve` は 1 回の実行の中で先頭から順に頼むので、n 回目の頼みには n 番目のファイルを返す
            # （ページの JSON は自分がどの after_id / cursor で引かれたかを持たない）。
            files = self._paged[need.tool]
            n = self._asked.get(need.tool, 0)
            self._asked[need.tool] = n + 1
            if n >= len(files):
                return None
            page = self._read(need, files[n])
            assert isinstance(page, results_mod.PagedBody)
            # 打ち切りで読まないファイルが残るのは正しいので、余りを見るのは続きの無いページを読んだときだけ。
            if not page.continues and n + 1 < len(files):
                raise ValueError(f"{files[n]}: 続きの無いページの後ろにまだファイルがある。ページは取得順に渡す")
            return page
        if need.tool == "get_session":
            wanted = need.args.get("session_id")
            for p in self._sessions:
                session = self._read(need, p)
                assert isinstance(session, results_mod.SessionDetail)
                if session.id == wanted:
                    return session
        return None

    @staticmethod
    def _read(need: Need, path: Path) -> Body:
        try:
            return results_mod.read(need.tool, path.read_text(encoding="utf-8"), need.args)
        except ValueError as e:
            raise ValueError(f"{path}: {e}") from e

    def rerun(self, needs: list[Need]) -> str:
        return "append-file"


def require_self_id(self_id: str | None) -> str:
    if not self_id:
        raise ValueError("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
                         "自分の除外が黙って無効になるので止める")
    return self_id


def open_results(pages: list[Path], sessions: list[Path], children: Path | None, cursor: str | None,
                 triggers: list[Path] | None = None) -> Results:
    """結果の出どころを選ぶ。結果ファイルが渡されていればその予備の入口（`FileResults`）、無ければ記録（`TranscriptResults`）。"""
    if pages or sessions or children or triggers:
        return FileResults(pages, sessions, children, triggers)
    return TranscriptResults.from_record(transcript.Record.read(current_session_id()), cursor)
