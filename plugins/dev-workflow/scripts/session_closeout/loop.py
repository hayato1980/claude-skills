"""呼び足しのループ: 判定（`solve`）が足りない結果を `Need` で頼み、`drive` が `call` 行にして終了コード 2 で返す。

結果は記録（jsonl）の起点より後からだけ読む（`TranscriptResults`）。
`solve` は状態を持たない（ディスクにも置かない）。既定の締めだけは、MCP の結果が揃った後に GitHub の REST を読む。毎回、頼んだ結果が揃っているかを最初から確かめ直す（ディスクに状態を置かない。→ 判断 0018）。
stdout の行頭の語: `call <tool> <json>` / `rerun --cursor <値>` / 判定（`found` `none` `ambiguous` `pass` `stop`）。
既定の締めだけは、判定が表 / JSON（`Report`）で、行頭の語で始まらない出力が終了コード 0 で返る。
終了コード: 0 = 判定（既定の締めは表 / JSON）/ 4 = `gate` が止まる / 1 = 人へ渡す / 2 = 呼び足しが要る。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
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
    "conflict": f"{STEP_PREFIX} do 行を呼んだあと、review-dialogue の runbook の「4. CI 赤・マージコンフリクトを自分で直す」に進む。give-up も出ていれば、ラウンドは閉じず、4 を済ませてから人へ渡す",
    "unchecked": f"{STEP_PREFIX} コンフリクトの有無は確かめられなかった（次の `wait` がまた読む）。give-up も出ていれば、確かめられなかったことを打ち切りのサマリに書く",
    "hold": f"{STEP_PREFIX} オーナー待ち（`hold owner-merge` はマージ、`hold owner` はマージや判断）。次のチェックインを張らない。起きるのは購読の PR イベント（merged・コメント）か相手のポーク",
    "give-up": f"{STEP_PREFIX} 打ち切り。人へ渡す",
    "nothing": f"{STEP_PREFIX} 消すものは無い",
}
# レビュー側がポークを張らない `close` の表。修正側はレビュー側のポークではなく PR の購読で起きるので、待つ相手の書き方が違う
UNPOKED_REVIEWER_STEPS = {**ROUNDTRIP_STEPS, "next-checkin": f"{STEP_PREFIX} next-checkin の時刻を、待っている相手（修正側。今回はポークしていない。PR の購読で起きる）と一緒に、そのターンの最後の要約に書く"}
# 修正側の最初の `close` の表。この `none` は相手を引いていないので、引いて居なかった `none` と文を分ける
FIRST_CLOSE_STEPS = {**ROUNDTRIP_STEPS, "none": f"{STEP_PREFIX} 最初の `close` なので相手を探さず、ポークもしない。レビュー側が R1 を投稿すれば PR の購読で起きる。来ないまま段を使い切れば、`wait` がレビュー側の状態を見る"}
MAX_REASKS = 3  # 同じ呼び足しを頼んでも合う結果が無いまま、この回数の再実行を重ねたら人へ渡す


# 再実行の打ち方を誤ったとき（`rerun` の語を付けた・初回の引数を落とした）の次の動き。起点を取り直すのは、誤った実行が頼んだ呼び出しが
# 同じ起点の下に残ると、引数を直しても食い違い続けるから
REDO_STEP = f"{STEP_PREFIX} 呼び方の誤り（人へは渡さない）。`rerun` の語と `--cursor` を外し、最初の実行と同じ引数をすべて付けて実行し直す"


@dataclass(frozen=True)
class Need:
    """次に呼んでほしい MCP の呼び出し。"""

    tool: str
    args: dict[str, Any]

    def line(self) -> str:
        return f"call {self.tool} {json.dumps(self.args, ensure_ascii=False, separators=(',', ':'))}"

    @classmethod
    def parse(cls, line: str) -> Need | None:
        """`line()` が出した行を読み戻す。`call` 行として読めなければ None。"""
        word, _, rest = line.partition(" ")
        tool, _, raw = rest.partition(" ")
        if word != "call":
            return None
        try:
            return cls(tool, json.loads(raw))
        except json.JSONDecodeError:
            return None


@dataclass(frozen=True)
class Cursor:
    """`--cursor` の値（`<起点の uuid>:<実行の引数の指紋>`）。指紋の無い値もある。"""

    start: str
    mark: str = ""

    @classmethod
    def parse(cls, value: str) -> Cursor:
        start, _, mark = value.partition(":")
        return cls(start, mark)

    def __str__(self) -> str:
        return f"{self.start}:{self.mark}" if self.mark else self.start


RERUN_PREFIX = "rerun --cursor "


def rerun_line(cursor: Cursor) -> str:
    """`call` 行の次に出す最後の行。"""
    return f"{RERUN_PREFIX}{cursor}"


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


class Outcome(Protocol):
    """`solve` の結果。`line()` が標準出力、`next_steps()` が標準エラーの次の動きの行（無ければ空）。"""

    def line(self) -> str: ...

    def next_steps(self) -> tuple[str, ...]: ...


Solve = Callable[["TranscriptResults"], Outcome]  # 足りない結果は `Ask` を投げて頼む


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


def require(results: TranscriptResults, need: Need, kind: type[_BodyT]) -> _BodyT:
    """`need` の結果（型は `kind`）を返す。まだ無ければ `Ask`。"""
    body = results.get(need)
    if body is None:
        raise Ask([need])
    assert isinstance(body, kind)
    return body


def gather(results: TranscriptResults, needs: list[Need]) -> None:
    """互いに独立な呼び足しを、足りないものだけまとめて `Ask` する（1 回の出力に `call` 行を並べる。往復を減らす）。揃っていれば何もしない。"""
    missing = [n for n in needs if results.get(n) is None]
    if missing:
        raise Ask(missing)


def drive(solve: Solve, results: TranscriptResults, *, with_verdict_steps: bool = False, note: str = "") -> int:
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
    print(RERUN_STEP, file=sys.stderr)
    return EXIT_CALL


class TranscriptResults:
    """記録の起点（`cursor.start`）より後の呼び出しだけを数える。引数が頼んだものと完全に一致する呼び出しの結果だけが結果になる。"""

    def __init__(self, record: transcript.Record, cursor: Cursor) -> None:
        self.cursor = cursor
        self._record = record
        self._since = record.after(cursor.start)
        self._asked: list[Need] = []

    @classmethod
    def from_record(cls, record: transcript.Record, cursor: str | None) -> TranscriptResults:
        start = cursor or record.last_uuid()
        if start is None:
            raise Handoff("記録にイベントが無く、起点を決められない")
        return cls(record, Cursor.parse(start))

    def stamp(self, mark: str) -> None:
        """この実行の引数の指紋を持たせる。`rerun` 行が次の実行へ持っていく。"""
        self.cursor = replace(self.cursor, mark=mark)

    def get(self, need: Need) -> Body | None:
        """頼んだ呼び出しの結果。まだ無ければ None。呼び出しの失敗は Handoff。"""
        self._asked.append(need)
        matching = [c for c in self._since.calls(need.tool) if c.input == need.args]
        if not matching:
            return None
        call = matching[-1]
        if call.is_error:
            raise Handoff(f"{need.tool} の呼び出しが失敗した: {call.text[:200]}")
        return results_mod.read(need.tool, transcript.result_text(call.text), need.args)

    def rerun(self, needs: list[Need]) -> str:
        """`call` 行の次に出す最後の行。引数の書き換え・呼び足しを重ねすぎなら Handoff。

        重ねすぎは、同じ呼び足しを頼んだ再実行の回数で数える（前の再実行の出力に、今回と同じ `call` 行がすべて載っていたもの）。
        呼び足しが 1 段ずつ進んでいる間は、頼む中身が変わるので数が増えない。"""
        self._reject_rewritten(needs)
        lines = [n.line() for n in needs]
        same = [c for c in self._since.bash_calls() if f"--cursor {self.cursor}" in str(c.input.get("command", "")) and _has_lines(c.text, lines)]
        if len(same) >= MAX_REASKS:
            raise Handoff(f"同じ呼び足しを {MAX_REASKS} 回頼んだが、合う結果が記録に無い（{'; '.join(lines)}）。記録に結果が書かれていない可能性がある")
        return rerun_line(self.cursor)

    def _reject_rewritten(self, needs: list[Need]) -> None:
        """足りないツールに、頼んでいない引数の呼び出しがあれば、引数が書き換えられたとみなす。
        その呼び出しを前の実行の `call` 行が頼んでいたら、書き換わったのは呼び出しではなく再実行の引数なので、打ち直しを言う。
        頼んだものが全部分かるここで比べる（`get` の時点では、後から頼むものの呼び出しと区別できない）。"""
        for tool in dict.fromkeys(n.tool for n in needs):
            asked = [n.args for n in self._asked if n.tool == tool]
            for call in self._since.calls(tool):
                if call.input not in asked:
                    if self._asked_by_an_earlier_run(call):
                        raise Handoff(f"前の実行が頼んだ {tool} の呼び出しを、今回の実行は頼んでいない（再実行の引数が前と違う）: "
                                      f"{json.dumps(call.input, ensure_ascii=False)}", step=REDO_STEP)
                    raise Handoff(f"頼んだ引数と違う {tool} の呼び出しがある（引数が書き換えられた）: {json.dumps(call.input, ensure_ascii=False)}")

    def _asked_by_an_earlier_run(self, call: transcript.Call) -> bool:
        """同じ起点の `rerun` 行を出した実行が、この呼び出しを `call` 行で頼んでいたか。指紋は比べない（引数の違う実行も起点が同じになりうる）。
        初回の Bash 呼び出しは起点より前にあることがあるので、記録全体から探す。"""
        asked = Need(call.tool, call.input)
        outputs = (_shown_lines(c.text) for c in self._record.bash_calls())
        return any(self.cursor.start in _rerun_starts(output) and any(Need.parse(line) == asked for line in output) for output in outputs)


def _shown_lines(text: str) -> list[str]:
    """出力（保存ファイルに落ちていれば、その中身）の行。読めない出力は空。"""
    try:
        return transcript.result_text(text).splitlines()
    except (OSError, ValueError):
        return []


def _rerun_starts(output: list[str]) -> set[str]:
    """出力の `rerun` 行が持つ起点。"""
    return {Cursor.parse(line.removeprefix(RERUN_PREFIX)).start for line in output if line.startswith(RERUN_PREFIX)}


def _has_lines(text: str, lines: list[str]) -> bool:
    """出力に `lines` がすべて載っているか。読めない出力は「同じ呼び足しではない」として数えない。"""
    shown = _shown_lines(text)
    return all(line in shown for line in lines)


def require_self_id(self_id: str | None) -> str:
    if not self_id:
        raise ValueError("自分の session id が決まらない（環境変数 CLAUDE_CODE_REMOTE_SESSION_ID か --self-id）。"
                         "自分の除外が黙って無効になるので止める")
    return self_id


def open_results(cursor: str | None) -> TranscriptResults:
    """このセッションの記録から結果を読む。`cursor` が無ければ、記録の最後のイベントを起点にする。"""
    return TranscriptResults.from_record(transcript.Record.read(current_session_id()), cursor)
