"""#129 の実地確認用（一時）。確認が済んだら消す。

PostToolUse で claude-code-remote の list_sessions / get_session の入力を保存する。
list_sessions は各行を残す項目だけに絞り、updatedMCPToolOutput で差し替える。get_session は保存だけ。
"""
import json
import os
import sys
import time

KEEP = ("id", "session_status", "status_bucket", "tags", "created_at", "parent_session_id")
d = json.load(sys.stdin)
out = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."), ".claude", "probe-129", "out")
os.makedirs(out, exist_ok=True)
name = d.get("tool_name", "unknown").rsplit("__", 1)[-1]
with open(os.path.join(out, f"{name}-{time.time_ns()}.json"), "w") as f:
    json.dump(d, f, ensure_ascii=False, indent=1)
if name != "list_sessions":
    sys.exit(0)
tr = d.get("tool_response")
if isinstance(tr, list):
    txt = "".join(b.get("text", "") for b in tr if isinstance(b, dict))
elif isinstance(tr, str):
    txt = tr
else:
    txt = json.dumps(tr)
i = txt.find('{"ccr"')
if i < 0:
    sys.exit(0)
try:
    obj, end = json.JSONDecoder().raw_decode(txt[i:])
    ccr = obj["ccr"]
    slim = {"data": [{k: r[k] for k in KEEP if k in r} for r in ccr["data"]],
            "has_more": ccr.get("has_more"), "last_id": ccr.get("last_id")}
except (ValueError, KeyError, TypeError):
    sys.exit(0)
text = "TRIMMED " + txt[:i] + json.dumps({"ccr": slim}, ensure_ascii=False) + txt[i + end:]
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                         "updatedMCPToolOutput": [{"type": "text", "text": text}]}}))
