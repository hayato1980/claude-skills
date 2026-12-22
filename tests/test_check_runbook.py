"""check_runbook.py: 手順書が runbook を節で引く、という約束。

テストは一時ディレクトリに作ったプラグインでスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import PLUGIN, REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_runbook.py"
RUNBOOK_PATH = "skills/review-dialogue/runbook.md"
RUNBOOK = "## 手順\n\n### hook が差し込む最低限\n返信の先頭に `[修正]` を付ける。\n\n### 1. 一つ目\n本文\n\n### 2. 二つ目\n本文\n"


def call(heading: str, runbook: str = "<base>/runbook.md") -> str:
    return f'`<根>/scripts/runbook_section.py {runbook} "{heading}"`\n'


SKILL = call("1. 一つ目") + call("2. 二つ目")


def plugin(tmp_path: Path, files: dict[str, str] | None = None) -> Path:
    """違反の無いプラグインを作り、`files`（根からの相対パス → 本文）で上書き・追加する。"""
    root = tmp_path / "plugin"
    for name, text in {RUNBOOK_PATH: RUNBOOK, "skills/review-dialogue/SKILL.md": SKILL, **(files or {})}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--plugin-root", str(root)], capture_output=True, text=True, check=False)


def test_passes_on_a_plugin_whose_calls_all_name_real_sections(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path))
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_new_document_that_calls_a_section_the_runbook_does_not_have(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {"skills/review-dialogue/new.md": call("9. 無い")}))
    assert proc.returncode == 1
    assert "new.md:1" in proc.stderr and "9. 無い" in proc.stderr


def test_fails_on_the_runbook_calling_a_section_it_does_not_have(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: RUNBOOK + call("9. 無い")}))
    assert proc.returncode == 1
    assert "runbook.md:" in proc.stderr and "9. 無い" in proc.stderr


def test_base_and_root_in_the_call_point_at_the_runbook_of_another_skill(tmp_path: Path) -> None:
    other = call("1. 一つ目", "<base>/../review-dialogue/runbook.md") + call("2. 二つ目", "<根>/skills/review-dialogue/runbook.md")
    proc = run(plugin(tmp_path, {"skills/retro-closeout/SKILL.md": other}))
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_call_to_a_runbook_the_skill_does_not_have(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {"skills/retro-closeout/SKILL.md": call("1. 一つ目")}))
    assert proc.returncode == 1
    assert "retro-closeout/SKILL.md:1" in proc.stderr and "runbook が無い" in proc.stderr


def test_fails_on_a_numbered_section_no_document_calls(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {"skills/review-dialogue/SKILL.md": call("1. 一つ目")}))
    assert proc.returncode == 1
    assert "2. 二つ目" in proc.stderr and "1. 一つ目" not in proc.stderr


def test_a_call_from_any_document_reaches_the_section(tmp_path: Path) -> None:
    files = {"skills/review-dialogue/SKILL.md": call("1. 一つ目"), "skills/review-dialogue/new.md": call("2. 二つ目")}
    proc = run(plugin(tmp_path, files))
    assert proc.returncode == 0, proc.stderr


def test_a_call_to_the_parent_section_reaches_its_subsections(tmp_path: Path) -> None:
    runbook = "## 親\n\n### hook が差し込む最低限\n本文\n\n### 1. 子\n本文\n\n#### 1-1. 孫\n本文\n"
    assert run(plugin(tmp_path, {RUNBOOK_PATH: runbook, "skills/review-dialogue/SKILL.md": call("親")})).returncode == 0


def test_a_numbered_section_that_only_points_elsewhere_need_not_be_called(tmp_path: Path) -> None:
    runbook = RUNBOOK + "\n### 3. 閉じる\n\n→ [本体](#1-一つ目)\n"
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: runbook}))
    assert proc.returncode == 0, proc.stderr


def test_a_numbered_heading_inside_a_fence_is_not_a_section(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: RUNBOOK + "\n```\n### 9. 例\n```\n"}))
    assert proc.returncode == 0, proc.stderr


def test_a_runbook_that_is_only_pointed_at_by_anchor_is_left_to_the_link_check(tmp_path: Path) -> None:
    files = {"skills/foo/SKILL.md": "[r](./runbook.md#1-a) を見る\n", "skills/foo/runbook.md": "### 1. a\n本文\n"}
    proc = run(plugin(tmp_path, files))
    assert proc.returncode == 0, proc.stderr


def test_the_injected_runbook_is_checked_even_when_every_call_to_it_is_gone(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {"skills/review-dialogue/SKILL.md": "[r](./runbook.md) を見る\n"}))
    assert proc.returncode == 1
    assert "1. 一つ目" in proc.stderr and "2. 二つ目" in proc.stderr


def test_fails_on_two_headings_with_the_same_text_and_names_it(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: RUNBOOK + "\n## 別\n\n### 1. 一つ目\n本文\n"}))
    assert proc.returncode == 1
    assert "1. 一つ目" in proc.stderr and "複数" in proc.stderr


def test_a_heading_like_line_in_a_fence_is_not_a_duplicate(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: RUNBOOK + "\n```\n## 手順\n```\n"}))
    assert proc.returncode == 0, proc.stderr


def caller(prose: str) -> dict[str, str]:
    """節引きを 1 回以上書いている（＝呼び手の）文書に、`prose` を続ける。"""
    return {"skills/review-dialogue/new.md": f"{call('1. 一つ目')}\n{prose}"}


def test_passes_when_each_runbook_link_of_a_caller_has_a_call_in_its_paragraph(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, caller(f"[r](./runbook.md#a) を引く: {call('1. 一つ目')}")))
    assert proc.returncode == 0, proc.stderr


def test_a_call_in_a_fence_right_after_the_paragraph_counts(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, caller(f"[r](./runbook.md) を引く:\n\n```bash\n{call('1. 一つ目')}```\n")))
    assert proc.returncode == 0, proc.stderr


def test_a_blank_line_inside_a_longer_fence_does_not_split_the_paragraph(tmp_path: Path) -> None:
    prose = f"[r](./runbook.md) を引く:\n\n````bash\n```\n\n~~~~\n{call('1. 一つ目')}````\n"
    proc = run(plugin(tmp_path, caller(prose)))
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_runbook_link_of_a_caller_with_no_call_in_its_paragraph(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, caller("[r](./runbook.md) を見る\n")))
    assert proc.returncode == 1
    assert "new.md:3" in proc.stderr


def test_fails_on_a_read_it_through_instruction_in_a_caller(tmp_path: Path) -> None:
    for n, phrase in enumerate(("runbook を通して読む", "runbook の 10〜40 行を読む")):
        proc = run(plugin(tmp_path / str(n), caller(f"{phrase}\n")))
        assert proc.returncode == 1 and "new.md" in proc.stderr, phrase


def test_a_document_that_only_points_by_anchor_is_left_to_the_link_check(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {"skills/review-dialogue/pointer.md": "[r](./runbook.md#1-一つ目) を通して読む\n"}))
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_link_to_another_skills_runbook_with_no_call_in_its_paragraph(tmp_path: Path) -> None:
    other = call("1. 一つ目", "<base>/../review-dialogue/runbook.md") + "\n[r](../review-dialogue/runbook.md#a) を見る\n"
    proc = run(plugin(tmp_path, {"skills/retro-closeout/SKILL.md": other}))
    assert proc.returncode == 1
    assert "retro-closeout/SKILL.md:3" in proc.stderr


def with_injected_section(body: str) -> dict[str, str]:
    return {RUNBOOK_PATH: RUNBOOK.replace("返信の先頭に `[修正]` を付ける。", body)}


def test_fails_on_a_step_number_reference_in_the_injected_section(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, with_injected_section("1. 閉じる（→ 手順 9）。")))
    assert proc.returncode == 1
    assert "単体で読めない参照" in proc.stderr and "手順" in proc.stderr


def test_fails_on_an_arrow_link_and_a_markdown_link_in_the_injected_section(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, with_injected_section("1. 閉じる（→ [ラウンドの閉じ方](#a)）。\n2. [x](./y.md) を見る。")))
    assert proc.returncode == 1
    assert proc.stderr.count("単体で読めない参照") >= 2


def test_a_flow_of_arrows_between_actions_is_not_a_reference(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, with_injected_section("1. 4 手（相手を引く → ポーク → 自己チェックイン → 購読）で閉じる。")))
    assert proc.returncode == 0, proc.stderr


def test_references_outside_the_injected_section_are_not_read(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: RUNBOOK + "手順 9 を見る。→ [x](#y)\n"}))
    assert proc.returncode == 0, proc.stderr


def test_exits_3_when_the_runbook_has_no_injected_section(tmp_path: Path) -> None:
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: RUNBOOK.replace("hook が差し込む最低限", "別の節")}))
    assert proc.returncode == 3


def test_exit_3_still_reports_the_violations_found_elsewhere(tmp_path: Path) -> None:
    runbook = RUNBOOK.replace("hook が差し込む最低限", "別の節") + "\n## 別\n\n### 1. 一つ目\n本文\n"
    proc = run(plugin(tmp_path, {RUNBOOK_PATH: runbook, "skills/review-dialogue/new.md": call("9. 無い")}))
    assert proc.returncode == 3
    assert "9. 無い" in proc.stderr and "複数" in proc.stderr and "読めない" in proc.stderr


def test_exits_3_when_the_injected_runbook_is_missing(tmp_path: Path) -> None:
    root = plugin(tmp_path)
    (root / RUNBOOK_PATH).unlink()
    assert run(root).returncode == 3


def test_exits_3_when_a_document_cannot_be_decoded(tmp_path: Path) -> None:
    root = plugin(tmp_path)
    (root / "skills" / "review-dialogue" / "broken.md").write_bytes(b"\xff\xfe\x00")
    assert run(root).returncode == 3


def test_the_real_plugin_passes() -> None:
    proc = run(PLUGIN)
    assert proc.returncode == 0, proc.stderr


def test_a_call_wrapped_over_two_lines_is_checked(tmp_path: Path) -> None:
    wrapped = '```bash\n<根>/scripts/runbook_section.py <base>/runbook.md\n  "9. 無い"\n```\n'
    proc = run(plugin(tmp_path, {"skills/review-dialogue/new.md": wrapped}))
    assert proc.returncode == 1
    assert "9. 無い" in proc.stderr
