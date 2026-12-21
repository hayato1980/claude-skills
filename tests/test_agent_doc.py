"""agent_doc.sh: docs/agents/*.md の「## 見出し」の下の箇条書き ``- `x` `` を読む（CLI を実行して確かめる）。

必須か任意かは引数ではなく agent-headings.json（headings = 必須 / optional_headings = 任意）から引く。
終了コード: 0 = 読めた（任意で無ければ何も出さず 0）/ 1 = ファイル無し・必須が無い・空・任意はあるのに空 / 3 = 用法エラー・一覧に無い見出し。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import SCRIPTS

SCRIPT = SCRIPTS / "agent_doc.sh"

JOBS = "CI で止めるジョブ"  # 必須
LOCAL = "ready 前に実行するコマンド"  # 任意
POST = "マージ後に main で流すコマンド"  # 任意
EFFORT = "effort 表に足す行"  # 任意（無ければ共通の表だけで引く）


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, check=False)


def read(tmp_path: Path, body: str | None, heading: str, name: str = "pr-merge-gate.md") -> subprocess.CompletedProcess[str]:
    doc = tmp_path / name
    if body is not None:
        doc.write_text(body, encoding="utf-8")
    return run(str(doc), heading)


# 見出し（必須 1 + 任意 2）× 規則。期待は (終了コード, 必須か) ごとに同じ形になる。
HEADINGS = [pytest.param(JOBS, id="required"), pytest.param(LOCAL, id="optional-local"), pytest.param(POST, id="optional-post")]


@pytest.mark.parametrize("heading", HEADINGS)
def test_single_bullet(tmp_path: Path, heading: str) -> None:
    proc = read(tmp_path, f"# x\n\n## {heading}\n\n- `a b`\n\n## 次\n", heading)
    assert (proc.returncode, proc.stdout) == (0, "a b\n")


@pytest.mark.parametrize("heading", HEADINGS)
def test_bullets_keep_order_and_inner_text_and_ignore_other_sections(tmp_path: Path, heading: str) -> None:
    body = f"## 別\n- `nope`\n\n## {heading}\n- `make a`\n- `x && y` — 説明\n\n## 次\n- `nope`\n"
    assert read(tmp_path, body, heading).stdout.splitlines() == ["make a", "x && y"]


@pytest.mark.parametrize("heading", HEADINGS)
def test_h3_does_not_end_the_section(tmp_path: Path, heading: str) -> None:
    body = f"## {heading}\n- `a`\n### 小見出し\n- `b`\n"
    assert read(tmp_path, body, heading).stdout.splitlines() == ["a", "b"]


@pytest.mark.parametrize("heading", HEADINGS)
def test_duplicate_headings_are_concatenated(tmp_path: Path, heading: str) -> None:
    body = f"## {heading}\n- `a`\n## 間\n## {heading}\n- `b`\n"
    assert read(tmp_path, body, heading).stdout.splitlines() == ["a", "b"]


@pytest.mark.parametrize("heading", HEADINGS)
def test_heading_must_match_the_whole_line(tmp_path: Path, heading: str) -> None:
    body = f"## {heading}です\n- `a`\n## {heading} \n- `b`\n"
    assert read(tmp_path, body, heading).stdout == ""


@pytest.mark.parametrize("heading", HEADINGS)
def test_heading_present_but_without_bullets_fails_loudly(tmp_path: Path, heading: str) -> None:
    proc = read(tmp_path, f"## {heading}\n\n文章だけ\n", heading)
    assert proc.returncode == 1
    assert heading in proc.stderr


@pytest.mark.parametrize("heading", HEADINGS)
def test_missing_file_fails(tmp_path: Path, heading: str) -> None:
    assert read(tmp_path, None, heading).returncode == 1


def test_missing_required_heading_fails_closed(tmp_path: Path) -> None:
    proc = read(tmp_path, "## 使い方\n- `x`\n", JOBS)
    assert proc.returncode == 1
    assert JOBS in proc.stderr


@pytest.mark.parametrize("heading", [LOCAL, POST, EFFORT])
def test_missing_optional_heading_does_nothing_and_succeeds(tmp_path: Path, heading: str) -> None:
    proc = read(tmp_path, f"## {JOBS}\n- `test`\n", heading)
    assert (proc.returncode, proc.stdout) == (0, "")


def test_heading_not_in_the_list_is_a_usage_error(tmp_path: Path) -> None:
    proc = read(tmp_path, "## 一覧に無い\n- `x`\n", "一覧に無い")
    assert proc.returncode == 3


@pytest.mark.parametrize("args", [[], ["only-doc"], ["a", "b", "c"]], ids=["none", "one", "three"])
def test_wrong_argument_count_is_a_usage_error(args: list[str]) -> None:
    assert run(*args).returncode == 3


def test_sourcing_does_not_change_the_callers_shell_options_and_a_failure_does_not_end_the_caller(tmp_path: Path) -> None:
    """source の約束: 呼び手の errexit / nounset / pipefail を変えない。rc 1 が返っても呼び手のシェルは続く。"""
    doc = tmp_path / "pr-merge-gate.md"
    doc.write_text(f"## {LOCAL}\n\n文章だけ\n", encoding="utf-8")  # 任意の見出しはあるのに箇条書きが空 = rc 1
    script = 'source "$1"; agent_doc_bullets "$2" "$3" 2>/dev/null; echo "rc=$? opts=$-"; set -o | grep -E "^(nounset|pipefail)"'
    proc = subprocess.run(["bash", "-c", script, "_", str(SCRIPT), str(doc), LOCAL], capture_output=True, text=True, check=False)
    first, *rest = proc.stdout.splitlines()
    assert first.startswith("rc=1 ") and "e" not in first.split("opts=")[1] and "u" not in first.split("opts=")[1]
    assert all(line.split()[1] == "off" for line in rest)



def test_effort_rows_are_read_one_per_line(tmp_path: Path) -> None:
    body = f"## {EFFORT}\n\n- `tdd high`\n- `review-dialogue high`（注記は外）\n\n## 次\n"
    proc = read(tmp_path, body, EFFORT, "ccw-dispatch.md")
    assert (proc.returncode, proc.stdout) == (0, "tdd high\nreview-dialogue high\n")


# フェンスの中の `## x` は見出しにしない（runbook_section.lines と同じ規則）。フェンスの細部の正しさは
# test_runbook_section.py が持つので、ここでは「agent_doc.sh が見出しとして読まない」ことだけを、規則の軸ごとに確かめる。
FENCE_CASES = [
    pytest.param("```", "```", id="backtick"),
    pytest.param("~~~", "~~~", id="tilde"),
    pytest.param("````", "````", id="long-open-long-close"),
    pytest.param("```", "`````", id="close-longer-than-open"),
    pytest.param("   ```", "   ```", id="indent-3"),
]


@pytest.mark.parametrize("heading", HEADINGS)
@pytest.mark.parametrize(("opener", "closer"), FENCE_CASES)
def test_heading_inside_a_fence_is_not_a_heading(tmp_path: Path, heading: str, opener: str, closer: str) -> None:
    """フェンスの中の `## 見出し` は節の始まりにならず、その下の箇条書きも読まない。"""
    body = f"{opener}\n## {heading}\n- `inside`\n{closer}\n\n## {heading}\n- `outside`\n"
    assert read(tmp_path, body, heading).stdout.splitlines() == ["outside"]


@pytest.mark.parametrize("heading", HEADINGS)
def test_a_fence_does_not_end_the_section_it_sits_in(tmp_path: Path, heading: str) -> None:
    """節の途中のフェンスの中の `## 別` で節は終わらない。フェンスの外の箇条書きは、フェンスの前後とも読む。"""
    body = f"## {heading}\n- `a`\n```\n## 別\n- `inside`\n```\n- `b`\n"
    assert read(tmp_path, body, heading).stdout.splitlines() == ["a", "b"]


@pytest.mark.parametrize("heading", HEADINGS)
def test_a_bullet_inside_a_fence_is_not_read(tmp_path: Path, heading: str) -> None:
    body = f"## {heading}\n- `a`\n~~~\n- `inside`\n~~~\n"
    assert read(tmp_path, body, heading).stdout.splitlines() == ["a"]


@pytest.mark.parametrize("heading", HEADINGS)
@pytest.mark.parametrize(
    ("opener", "closer"),
    [
        pytest.param("```", "~~~", id="other-char-does-not-close"),
        pytest.param("````", "```", id="shorter-does-not-close"),
        pytest.param("    ```", "    ```", id="indent-4-is-not-a-fence"),
    ],
)
def test_a_fence_that_does_not_open_or_close_keeps_the_rule(tmp_path: Path, heading: str, opener: str, closer: str) -> None:
    """閉じない・開かないフェンスの組は、規則どおりに読む。閉じない場合は、後ろの見出しも「中」になる。"""
    body = f"{opener}\n{closer}\n## {heading}\n- `x`\n"
    expected = ["x"] if opener.startswith("    ") else []
    assert read(tmp_path, body, heading).stdout.splitlines() == expected


@pytest.mark.parametrize("heading", [JOBS])
def test_heading_only_inside_a_fence_is_a_missing_required_heading(tmp_path: Path, heading: str) -> None:
    """必須の見出しがフェンスの中にしか無ければ、「見出しが無い」と同じ fail-closed（終了コード 1）。"""
    proc = read(tmp_path, f"```\n## {heading}\n- `x`\n```\n", heading)
    assert (proc.returncode, proc.stdout) == (1, "")
    assert heading in proc.stderr


@pytest.mark.parametrize("heading", [LOCAL, POST])
def test_optional_heading_only_inside_a_fence_does_nothing_and_succeeds(tmp_path: Path, heading: str) -> None:
    proc = read(tmp_path, f"```\n## {heading}\n- `x`\n```\n", heading)
    assert (proc.returncode, proc.stdout) == (0, "")


def test_a_cr_after_the_heading_is_still_not_a_match_outside_fences(tmp_path: Path) -> None:
    """行の完全一致（CR を残す）は、フェンスを見るようになっても変えない。"""
    doc = tmp_path / "pr-merge-gate.md"
    doc.write_bytes(f"## {JOBS}\r\n- `a`\r\n".encode())
    assert run(str(doc), JOBS).returncode == 1


@pytest.mark.parametrize("heading", [JOBS, LOCAL])
def test_when_the_fence_reader_cannot_run_it_fails_closed_even_for_an_optional_heading(tmp_path: Path, heading: str) -> None:
    """フェンスの外の行を取り出せない（python3 が動かない）ときは、読めたことにせず 1。任意の見出しでも「無い」扱いにしない。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "jq", "awk", "dirname", "cat"):
        (bin_dir / tool).symlink_to(shutil.which(tool) or tool)
    broken = bin_dir / "python3"
    broken.write_text("#!/bin/sh\nexit 9\n", encoding="utf-8")
    broken.chmod(0o755)
    doc = tmp_path / "pr-merge-gate.md"
    doc.write_text(f"## {heading}\n- `a`\n", encoding="utf-8")
    proc = subprocess.run(
        [str(bin_dir / "bash"), str(SCRIPT), str(doc), heading], capture_output=True, text=True, check=False, env={"PATH": str(bin_dir)}
    )
    assert (proc.returncode, proc.stdout) == (1, "")
    assert "フェンス" in proc.stderr
