#!/usr/bin/env python3
"""利用側リポの docs/agents/*.md を、契約（agent-headings.json）に沿って読む。読み取りの規則はここ 1 か所が持つ。

呼び手は次だけを使う（規則の中身は呼び手に見せない）。
  read     文書と見出しから、値の列を読む（`agent_doc.sh`・hook が使う）
  missing  spec と根から、足りない見出しを数える（コマンドラインで手元の文書を確かめる形）
  missing_headings  同じ判定を (path, 行) の列で返す（`check-agent-headings` の checker が Python から使う）
  read_rows      値の行と、値を読めなかった行を返す（読めない行を知らせる呼び手が Python から使う。`session_closeout dispatch-args`）
  section_lines  節の行をそのまま返す（値の形が決まっていない節を読む呼び手が使う。同上）
  add_missing_arguments・ignored  `missing` の引数の定義と、外すファイル（同じ引数を受ける checker が使う）

規則（両方に同じに効く）:
  - 見出しは「## 」で始まる行の完全一致（行末の空白・CR は不一致）。節は次の「## 」行で終わる（「### 」では終わらない）。
  - フェンス付きコードブロックの中の行は、見出しにも値にもしない（コード例で、設定ではない）。開閉の規則は `runbook_section.lines`。
  - 同じ見出しが重複していれば、文書の順に連結する。
  - 旧い名前（spec の former_headings）の節は、今の見出しの節と同じに読む（改名の移行期間）。
  - 必須の見出し（headings）が無い・空なら読めない。任意の見出し（optional_headings）は、無ければ何も出さず成功し、有るのに空ならエラー。
    ファイル単位の任意（optional）はファイル自体が無くてよい。
  - 値の形は spec が見出しごとに宣言する。既定は箇条書き ``- `x` ``（x を値にする）。value_keys に載せた見出しは `キー: 値` の行（値を値にする）。
  - read_rows と section_lines は、節が空でも成功する（「有るのに空ならエラー」は read だけ。空の扱いは呼び手が決める）。
  - read_rows が値の行のつもりとみなすのは、箇条書き（番号つきを含む）の行と、行頭がバッククォートの行。そのうち ``- `x` `` の形だけが値を持つ。

終了コード: 0 = 読めた・不足なし / 1 = 読めない・不足あり（fail-closed）/ 3 = 用法の誤り・spec が壊れている・spec に無い見出し。

使い方: agent_doc.py read [--spec SPEC] <doc.md> <見出し>      値を 1 行 1 個で標準出力へ
        agent_doc.py missing --spec SPEC [--root ROOT] [--ignore PATH]...   不足を 1 行 1 件で標準エラーへ
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from runbook_section import lines

DEFAULT_SPEC = Path(__file__).resolve().parent.parent / "agent-headings.json"

_BULLET = re.compile(r"- `([^`]+)`")
_ROW_LIKE = re.compile(r"\s*(?:[-*+]\s|[0-9]+[.)]\s|`)")


class SpecError(Exception):
    """見出しの一覧が読めない、または形が壊れている。"""


class ReadError(Exception):
    """文書から値を読めない。`code` は終了コード（1 = 読めない、3 = 用法）。"""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Entry:
    """spec の 1 ファイル分。"""

    path: str
    headings: tuple[str, ...]
    optional_headings: tuple[str, ...]
    optional: bool
    former: dict[str, tuple[str, ...]]
    value_keys: dict[str, str]

    def names_for(self, heading: str) -> set[str]:
        """今の見出しと旧い名前。"""
        return {heading, *self.former.get(heading, ())}

    def declared_headings(self) -> list[str]:
        """契約として宣言されている見出し全部（必須の headings、検査では求めない optional_headings、移行期間の旧い名前）。"""
        return [*self.headings, *self.optional_headings, *(n for names in self.former.values() for n in names)]


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def load_spec(path: Path) -> list[Entry]:
    """spec を読んで検証し、ファイルごとの Entry の列を返す。"""
    try:
        files = json.loads(path.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SpecError(f"見出しの一覧を読めません: {path} ({exc!r})") from exc
    if not isinstance(files, list) or not files:
        raise SpecError(f"見出しの一覧が空です: {path}")
    entries: list[Entry] = []
    for index, entry in enumerate(files):
        where = f"{path} の files[{index}]"
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise SpecError(f"{where} に文字列の path がありません")
        headings = entry.get("headings")
        if not _strings(headings) or not headings:
            raise SpecError(f"{where}（{entry['path']}）の headings は空でない文字列のリストにしてください")
        if not isinstance(entry.get("optional", False), bool):
            raise SpecError(f"{where}（{entry['path']}）の optional は真偽値にしてください")
        optional_headings = entry.get("optional_headings", [])
        if not _strings(optional_headings):
            raise SpecError(f"{where}（{entry['path']}）の optional_headings は空でない文字列のリストにしてください")
        former = entry.get("former_headings", {})
        if not isinstance(former, dict) or not all(
            key in [*headings, *optional_headings] and _strings(names) and names for key, names in former.items()
        ):
            raise SpecError(
                f"{where}（{entry['path']}）の former_headings は、headings / optional_headings の見出しから"
                "旧い名前（空でない文字列のリスト）への対応にしてください"
            )
        value_keys = entry.get("value_keys", {})
        if not isinstance(value_keys, dict) or not all(
            key in [*headings, *optional_headings] and isinstance(name, str) and name for key, name in value_keys.items()
        ):
            raise SpecError(
                f"{where}（{entry['path']}）の value_keys は、headings / optional_headings の見出しから"
                "キー名（空でない文字列）への対応にしてください"
            )
        entries.append(
            Entry(
                path=entry["path"],
                headings=tuple(headings),
                optional_headings=tuple(optional_headings),
                optional=entry.get("optional", False),
                former={k: tuple(v) for k, v in former.items()},
                value_keys=dict(value_keys),
            )
        )
    return entries


def _outside_fences(doc: Path) -> list[str]:
    """フェンスの外の行（改行を残す）。LF だけで割り、CR も不正な UTF-8 も落とさずそのまま読む。"""
    text = doc.read_bytes().decode("utf-8", errors="surrogateescape")
    return [line for _no, line, fenced in lines(text) if not fenced]


def _sections(outside: list[str], names: set[str]) -> list[list[str]] | None:
    """`names` のどれかと完全一致する「## 」見出しの節の本文（文書の順）。1 つも無ければ None。"""
    found: list[list[str]] | None = None
    current: list[str] | None = None
    for line in outside:
        if line.startswith("## "):
            current = None
            if line[3:].removesuffix("\n") in names:
                current = []
                found = (found or []) + [current]
        elif current is not None:
            current.append(line)
    return found


def _values(body: list[list[str]], key: str | None) -> list[str]:
    out: list[str] = []
    pattern = re.compile(rf"{re.escape(key)}: +(.*?)[ \t\r\n]*$") if key else _BULLET
    for section in body:
        for line in section:
            if m := pattern.match(line):
                out.append(m.group(1))
    return out


def _section(doc: Path, heading: str, spec: Path) -> tuple[Entry, list[list[str]] | None]:
    """見出しを持つ spec の 1 ファイル分と、節の本文。任意のファイル・見出しが無ければ本文は None、必須が無ければ ReadError。"""
    try:
        entries = load_spec(spec)
    except SpecError as exc:
        raise ReadError(3, str(exc)) from exc
    owner = next((e for e in entries if heading in e.headings or heading in e.optional_headings), None)
    if owner is None:
        raise ReadError(3, f"agent-headings.json に無い見出しです: {heading}")
    if not doc.is_file():
        if owner.optional:
            return owner, None  # ファイル単位の任意: 設定の無いリポは何もしない
        raise ReadError(1, f"設定ファイルがありません: {doc}")
    body = _sections(_outside_fences(doc), owner.names_for(heading))
    if body is None and heading not in owner.optional_headings:  # 任意の見出し: 設定の無いリポは何もしない
        raise ReadError(1, f"{doc} に『## {heading}』の見出しがありません")
    return owner, body


def read_values(doc: Path, heading: str, spec: Path = DEFAULT_SPEC) -> list[str]:
    """`doc` の見出し `heading`（と旧い名前）の節から、値を文書の順に読む。読めなければ ReadError。"""
    owner, body = _section(doc, heading, spec)
    if body is None:
        return []
    values = _values(body, owner.value_keys.get(heading))
    if not values:
        raise ReadError(1, f"{doc} に『## {heading}』の見出しはありますが、値（{_shape(owner.value_keys.get(heading))}）がありません")
    return values


def section_lines(doc: Path, heading: str, spec: Path = DEFAULT_SPEC) -> list[str] | None:
    """節のフェンスの外の行（行末の改行・空白を落とす）。任意の見出しが無ければ None。節が空でも読めたことにする。"""
    body = _section(doc, heading, spec)[1]
    return None if body is None else [line.rstrip() for section in body for line in section]


def read_rows(doc: Path, heading: str, spec: Path = DEFAULT_SPEC) -> list[tuple[str, str | None]] | None:
    """節の値の行のつもりの行を、文書の順に (行, 値) で返す。値を読めない行の値は None。任意の見出しが無ければ None。"""
    found = section_lines(doc, heading, spec)
    if found is None:
        return None
    return [(line, m.group(1) if (m := _BULLET.match(line)) else None) for line in found if _ROW_LIKE.match(line)]


def _shape(key: str | None) -> str:
    return f"{key}: ..." if key else "- `...`"


def missing_headings(spec: Path, root: Path, ignore: Collection[str] = ()) -> list[tuple[str, str]]:
    """spec の必須の見出しのうち、`root` 配下の文書に無いものを、(文書の path, 利用者向けの 1 行) で返す。SpecError は呼び手へ。

    任意の見出し（optional_headings）は求めない。旧い名前のどれかがあれば、今の見出しがあるのと同じに数える。
    見出しの有無だけを見る（節が空でも有るものは有る）。値が読めるかは `read_values` の問い。"""
    problems: list[tuple[str, str]] = []
    for entry in load_spec(spec):
        if entry.path in ignore:
            continue
        doc = root / entry.path
        if not doc.is_file():
            if not entry.optional:
                problems.append((entry.path, f"{entry.path}: ファイルがありません"))
            continue
        outside = _outside_fences(doc)
        problems += [
            (entry.path, f"{entry.path}: 見出し `## {heading}` がありません（行末の空白・CR も不一致になります）")
            for heading in entry.headings
            if _sections(outside, entry.names_for(heading)) is None
        ]
    return problems


def add_missing_arguments(parser: argparse.ArgumentParser) -> None:
    """`missing` の引数。同じ引数を受ける checker も使う。"""
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--ignore", action="append", default=[])
    parser.add_argument("--ignore-list", default="", help="空白区切りの除外ファイル。glob としては展開しない（そのまま文字列で照合する）")


def ignored(args: argparse.Namespace) -> set[str]:
    """`add_missing_arguments` の引数から、検査から外すファイル。"""
    return {*args.ignore, *args.ignore_list.split()}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    read = sub.add_parser("read")
    read.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    read.add_argument("doc", type=Path)
    read.add_argument("heading")
    add_missing_arguments(sub.add_parser("missing"))
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 3 if exc.code else 0
    if args.command == "missing":
        try:
            problems = missing_headings(args.spec, args.root, ignored(args))
        except SpecError as exc:
            print(exc, file=sys.stderr)
            return 3
        for _path, problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0
    try:
        values = read_values(args.doc, args.heading, args.spec)
    except ReadError as exc:
        print(exc, file=sys.stderr)
        return exc.code
    # 不正な UTF-8 はバイトのまま返す（stdout の errors が strict の環境でも落とさない）。
    sys.stdout.buffer.write("".join(f"{v}\n" for v in values).encode("utf-8", errors="surrogateescape"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
