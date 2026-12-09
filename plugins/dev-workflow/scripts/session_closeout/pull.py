"""`pull`: セッションの記録（jsonl）から直近の MCP の結果を取り出し、ファイルに書く。書いたパスを取得順に 1 行ずつ出す。

画面に返った結果は `<other-session …>` の封筒に包まれた `{"ccr":…}` の行を取り出す。結果が保存されたときは、本文に残る保存先を読む。
記録の形は Claude Code 内部のもので、読めないときは黙らず rc=1 で理由を出す。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import results, transcript


def _written(text: str, tool: str) -> str:
    """出力ファイルの中身。`{"ccr":…}` の行をそのまま書く（`list_triggers` だけは包まれない素の JSON も許す）。"""
    text = transcript.result_text(text)
    line = results.ccr_line(text)
    if line is None and tool == "list_triggers":
        return json.dumps(json.loads(text), ensure_ascii=False)
    if line is None:
        raise ValueError('結果の本文に {"ccr":…} の行が無い')
    return line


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
        found = transcript.calls(transcript.record(session_id).read_text(encoding="utf-8").splitlines(), args.tool)
        if not found:
            raise ValueError(f"記録に {args.tool} の結果が無い")
        args.out.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        for call in found[-args.last:]:
            path = args.out / f"{args.tool}-{call.id}.json"
            path.write_text(_written(call.text, args.tool), encoding="utf-8")
            paths.append(path)
    except (OSError, ValueError, KeyError) as e:
        print(f"記録から結果を取り出せない: {e}", file=sys.stderr)
        return 1
    print("\n".join(str(p) for p in paths))
    return 0
