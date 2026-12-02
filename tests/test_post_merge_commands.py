"""post_merge_commands.sh: 各リポの docs/agents/pr-merge-gate.md から「マージ後に main で流すコマンド」を読む。

契約は local_gate_commands.sh と同じ: 見出し `## マージ後に main で流すコマンド` の下の箇条書き ``- `コマンド` ``。
見出しが無ければ何も出さず 0（後方互換）。見出しはあるのに箇条書きが空なら非ゼロ。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from conftest import SCRIPTS

SCRIPT = SCRIPTS / "post_merge_commands.sh"


def run(doc: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), str(doc)], capture_output=True, text=True, check=False)


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "pr-merge-gate.md"
    path.write_text(body, encoding="utf-8")
    return path


def test_missing_heading_does_nothing_and_succeeds(tmp_path: Path) -> None:
    proc = run(write(tmp_path, "## CI で止めるジョブ\n- `test`\n"))
    assert (proc.returncode, proc.stdout) == (0, "")


def test_commands_keep_written_order_and_ignore_other_sections(tmp_path: Path) -> None:
    body = "## ready 前に実行するコマンド\n- `nope`\n\n## マージ後に main で流すコマンド\n- `make a`\n- `make b` — 説明\n\n## 次\n- `nope`\n"
    assert run(write(tmp_path, body)).stdout.splitlines() == ["make a", "make b"]


def test_heading_without_bullets_fails_loudly(tmp_path: Path) -> None:
    proc = run(write(tmp_path, "## マージ後に main で流すコマンド\n\n文章だけ\n"))
    assert proc.returncode != 0
    assert "マージ後に main で流すコマンド" in proc.stderr
