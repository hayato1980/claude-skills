"""`pull`: セッションの記録（jsonl）から直近の MCP の結果を取り出し、ファイルに書く。書いたパスを取得順に 1 行ずつ出す。

画面に返った結果は `<other-session …>` の封筒に包まれた `{"ccr":…}` の行を取り出す。結果が保存されたときは、本文に残る保存先を読む。
記録の形は Claude Code 内部のもので、読めないときは黙らず rc=1 で理由を出す。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from .envelope import ccr_line

_TOOL_PREFIX = "mcp__claude-code-remote__"
# 保存された結果の本文の文言（Claude Code 本体の実測）。MCP は末尾に `.` が付く。打ち切られた保存は JSON が欠けるので取り出さない。
_SAVED_PATTERNS = (re.compile(r"Output has been saved to (\S+?)\.?\s*$", re.MULTILINE),
                   re.compile(r"Full output saved to: (\S+)\s*$", re.MULTILINE))
_TRUNCATED_MARKERS = ("persist limit; only the first", "the saved file contains only the first")


def _blocks(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list) and all(isinstance(b, dict) for b in content):
        return "\n".join(str(b.get("text", "")) for b in content)
    raise ValueError(f"tool_result の content の形が想定と違う: {type(content).__name__}")


def _results(lines: list[str], tool: str) -> list[tuple[str, str]]:
    calls: set[str] = set()
    out: list[tuple[str, str]] = []
    for line in lines:
        event = json.loads(line)
        message = event.get("message") if isinstance(event, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                raise ValueError(f"記録の content の要素の形が想定と違う: {type(part).__name__}")
            if part.get("type") == "tool_use" and part.get("name") == _TOOL_PREFIX + tool:
                calls.add(part["id"])
            elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                if "content" not in part:
                    raise ValueError("tool_result に content が無い")
                out.append((part["tool_use_id"], _blocks(part["content"])))
    return out


def _saved_text(path: str) -> str:
    raw = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    return _blocks(data) if isinstance(data, list) else raw


def _payload(text: str, tool: str) -> str:
    if any(m in text for m in _TRUNCATED_MARKERS):
        raise ValueError("結果は途中で打ち切られて保存されている（JSON が欠けている）")
    for pattern in _SAVED_PATTERNS:
        found = pattern.search(text)
        if found:
            text = _saved_text(found.group(1))
            break
    line = ccr_line(text)
    if line is None and tool == "list_triggers":
        # list_triggers の結果は {"ccr":…} で包まれず、素の JSON で返る。
        return json.dumps(json.loads(text), ensure_ascii=False)
    if line is None:
        raise ValueError('結果の本文に {"ccr":…} の行が無い')
    return line


def _record(session_id: str) -> Path:
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    pattern = f"projects/*/{session_id}.jsonl"
    for found in config.glob(pattern):
        return found
    raise ValueError(f"セッションの記録が無い: {config / pattern}（セッションの本体の中で呼ぶ）")


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("1 以上を指定する")
    return value


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh pull", description=__doc__)
    ap.add_argument("--tool", required=True, choices=["list_sessions", "get_session", "list_triggers"], help="取り出す MCP のツール名")
    ap.add_argument("--last", type=_positive, default=1,
                    help="直近 N 件の呼び出しの結果を、取得順に出す（既定 1）。ページを足したら、これまでのページ数を渡して全ページを取り直す")
    ap.add_argument("--out", type=Path, required=True,
                    help="出力先のディレクトリ。ファイル名は `<tool>-<tool_use の id>.json`（同じ結果は同じ名前になり、別の結果を上書きしない）")
    ap.epilog = "呼んだセッション本体の記録だけを読む。サブエージェントの中では使えない（親の記録の古い結果を返しうる）。"
    args = ap.parse_args(argv)
    try:
        session_id = os.environ.get("CLAUDE_CODE_SESSION_ID")
        if not session_id:
            raise ValueError("環境変数 CLAUDE_CODE_SESSION_ID が未設定（セッションの中で呼ぶ）")
        results = _results(_record(session_id).read_text(encoding="utf-8").splitlines(), args.tool)
        if not results:
            raise ValueError(f"記録に {args.tool} の結果が無い")
        args.out.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        for call_id, text in results[-args.last:]:
            path = args.out / f"{args.tool}-{call_id}.json"
            path.write_text(_payload(text, args.tool), encoding="utf-8")
            paths.append(path)
    except (OSError, ValueError, KeyError) as e:
        print(f"記録から結果を取り出せない: {e}", file=sys.stderr)
        return 1
    print("\n".join(str(p) for p in paths))
    return 0
