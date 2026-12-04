"""`pull`: セッションの記録（jsonl）から直近の MCP の結果を取り出し、ファイルに書く。書いたパスを取得順に 1 行ずつ出す。

画面に返った結果は `<other-session …>` の封筒に包まれた `{"ccr":…}` の行を取り出す。
記録の形は Claude Code 内部のもので、読めないときは黙らず rc=1 で理由を出す。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_TOOL_PREFIX = "mcp__claude-code-remote__"


def _results(lines: list[str], tool: str) -> list[str]:
    calls: set[str] = set()
    out: list[str] = []
    for line in lines:
        event = json.loads(line)
        content = (event.get("message") or {}).get("content")
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "tool_use" and part.get("name") == _TOOL_PREFIX + tool:
                calls.add(part["id"])
            elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                body = part["content"]
                out.append(body if isinstance(body, str) else "\n".join(b.get("text", "") for b in body))
    return out


_SAVED_MARKER = "Full output saved to: "


def _payload(text: str) -> str:
    if _SAVED_MARKER in text:
        saved = text.split(_SAVED_MARKER, 1)[1].splitlines()[0].strip()
        text = Path(saved).read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.lstrip().startswith('{"ccr"'):
            json.loads(line)
            return line.strip()
    raise ValueError("結果の本文に {\"ccr\":…} の行が無い")


def run(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_closeout.sh pull", description=__doc__)
    ap.add_argument("--tool", required=True, choices=["list_sessions", "get_session"])
    ap.add_argument("--last", type=int, default=1)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        record = next(config.glob(f"projects/*/{os.environ['CLAUDE_CODE_SESSION_ID']}.jsonl"))
        texts = _results(record.read_text(encoding="utf-8").splitlines(), args.tool)
        if not texts:
            raise ValueError(f"記録に {args.tool} の結果が無い")
        args.out.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        for i, text in enumerate(texts[-args.last:]):
            path = args.out / f"{args.tool}-{i + 1}.json"
            path.write_text(_payload(text), encoding="utf-8")
            paths.append(path)
    except (OSError, ValueError, KeyError, StopIteration) as e:
        print(f"記録から結果を取り出せない: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print("\n".join(str(p) for p in paths))
    return 0
