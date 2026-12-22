"""check_link_anchors.py: 文書の相対リンクとその見出しアンカーが切れていないか。

テストは一時ディレクトリに作った文書でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from gitrepo import write

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_link_anchors.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True, check=False)


def test_passes_when_every_link_and_anchor_resolves(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "# 題\n\n## 呼び出し例\n\n[同じ階層](b.md#呼び出し例) [ファイル内](#呼び出し例) [./付き](./b.md#呼び出し例)\n")
    write(tmp_path, "docs/b.md", "## 呼び出し例\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_broken_anchor_in_a_link_without_dot_slash(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](b.md#無い見出し)\n")
    write(tmp_path, "docs/b.md", "## 有る見出し\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/a.md" in proc.stderr and "無い見出し" in proc.stderr


def test_fails_on_a_broken_in_file_anchor(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "## 有る見出し\n\n[x](#無い見出し)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/a.md" in proc.stderr and "無い見出し" in proc.stderr


def test_fails_on_a_link_to_a_missing_file_even_without_an_anchor(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](無いファイル.md) [y](./も無い.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "無いファイル.md" in proc.stderr and "も無い.md" in proc.stderr


def test_ignores_external_links_and_non_markdown_targets(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[w](https://example.com/x#y) [m](mailto:a@b.c) [s](run.sh) [t](run.sh#L3)\n")
    write(tmp_path, "docs/run.sh", "echo\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_passes_on_this_repository() -> None:
    proc = run(REPO_ROOT)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_missing_file_in_a_link_with_a_title(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", '[x](missing.md "題名")\n')
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "missing.md" in proc.stderr


def test_accepts_a_percent_encoded_anchor(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "## 見出し\n\n[c](#%E8%A6%8B%E5%87%BA%E3%81%97)\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_ignores_links_inside_fenced_code_blocks(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "例:\n\n```\n[g](inside-code.md)\n```\n\n~~~md\n[h](also-inside.md#x)\n~~~\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_checks_links_after_a_closed_fence(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "```\n[g](inside.md)\n```\n\n[x](outside.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "outside.md" in proc.stderr and "inside.md" not in proc.stderr


def test_a_shorter_or_other_fence_does_not_close_a_fence_so_links_inside_stay_unread(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "````\n```\n[g](inside.md)\n~~~~\n[h](inside2.md)\n````\n\n[x](outside.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "outside.md" in proc.stderr and "inside" not in proc.stderr


def test_a_heading_like_line_inside_a_fence_is_not_an_anchor_target(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "```\n## 偽の見出し\n```\n\n[x](#偽の見出し)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "偽の見出し" in proc.stderr


def test_a_form_feed_before_the_quoted_heading_does_not_hide_a_broken_prose_reference(tmp_path: Path) -> None:
    write(tmp_path, "docs/b.md", "# B\n")
    write(tmp_path, "docs/c.md", "x `b.md`\x0c「無い見出し」\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/c.md" in proc.stderr and "無い見出し" in proc.stderr


def test_does_not_scan_markdown_outside_readme_docs_and_plugins(tmp_path: Path) -> None:
    write(tmp_path, ".pytest_cache/README.md", "[x](missing.md)\n")
    write(tmp_path, ".claude/worktrees/w/notes.md", "[x](missing.md)\n")
    write(tmp_path, "README.md", "[ok](docs/a.md)\n")
    write(tmp_path, "docs/a.md", "# a\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_scans_plugins_and_readme(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/skills/s/SKILL.md", "[x](missing.md)\n")
    write(tmp_path, "README.md", "[y](gone.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "missing.md" in proc.stderr and "gone.md" in proc.stderr


def test_exits_3_when_root_is_not_a_directory(tmp_path: Path) -> None:
    proc = run(tmp_path / "nope")
    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr


def test_exits_3_when_a_document_is_not_utf8(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_bytes(b"\xff\xfe\x00bad")
    proc = run(tmp_path)
    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr


def test_fails_on_a_prose_reference_to_a_heading_the_file_does_not_have(tmp_path: Path) -> None:
    write(tmp_path, "docs/decisions/0001-x.md", "規則は `plugins/p/skills/s/runbook.md` の「移した節」に置く。\n")
    write(tmp_path, "plugins/p/skills/s/runbook.md", "## 別の節\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "docs/decisions/0001-x.md" in proc.stderr and "移した節" in proc.stderr


def test_passes_when_a_prose_reference_names_an_existing_heading(tmp_path: Path) -> None:
    write(tmp_path, "docs/decisions/0001-x.md", "規則は `runbook.md` の「残った節」と [`b.md`](./b.md) の「呼び出し例」。\n")
    write(tmp_path, "docs/decisions/runbook.md", "### 残った節\n")
    write(tmp_path, "docs/decisions/b.md", "## 呼び出し例\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_prose_reference_to_a_missing_file(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "`消した.md` の「節」を見る。\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "消した.md" in proc.stderr


def test_a_prose_reference_inside_a_fence_is_not_read(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "```\n`消した.md` の「節」\n```\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_a_prose_reference_may_name_the_file_with_its_directory(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "`skill/SKILL.md` の「入口」\n")
    write(tmp_path, "plugins/p/skill/SKILL.md", "## 入口\n")
    assert run(tmp_path).returncode == 0


def test_research_records_may_quote_text_that_is_not_a_heading(tmp_path: Path) -> None:
    write(tmp_path, "docs/research/r.md", "`b.md` の「当時の文言」\n")
    write(tmp_path, "docs/b.md", "## 別\n")
    assert run(tmp_path).returncode == 0


URL = "https://github.com/hayato1980/claude-skills/blob/main"


def test_fails_on_a_prose_reference_through_a_repository_blob_url_to_a_missing_heading(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/a.md", f"[`runbook.md`]({URL}/plugins/p/runbook.md) の「消えた節」\n")
    write(tmp_path, "plugins/p/runbook.md", "## 残る節\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "消えた節" in proc.stderr


def test_passes_on_a_prose_reference_through_a_repository_blob_url_to_an_existing_heading(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/a.md", f"[`runbook.md`]({URL}/plugins/p/runbook.md) の「残る節」\n")
    write(tmp_path, "plugins/p/runbook.md", "## 残る節\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_a_prose_reference_through_another_external_url_is_not_read(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](https://example.com/runbook.md) の「何か」\n")
    assert run(tmp_path).returncode == 0


def test_fails_on_a_link_followed_by_a_heading_quote_without_no(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[runbook](./runbook.md)「1. 相手を引く」\n")
    write(tmp_path, "docs/runbook.md", "### 1. 相手を呼ぶ\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "1. 相手を引く" in proc.stderr


def test_passes_on_a_link_followed_by_an_existing_heading_quote(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[runbook](./runbook.md)「1. 相手を引く」\n")
    write(tmp_path, "docs/runbook.md", "### 1. 相手を引く\n")
    assert run(tmp_path).returncode == 0


def test_a_prose_reference_through_another_repositorys_blob_url_is_not_read(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[SKILL.md](https://github.com/mattpocock/skills/blob/main/docs/SKILL.md) の「見出し」\n")
    write(tmp_path, "docs/SKILL.md", "## 別の見出し\n")
    assert run(tmp_path).returncode == 0


def test_fails_on_a_plugin_link_that_resolves_outside_the_plugin_root(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "# 外の文書\n")
    write(tmp_path, "plugins/p/skills/s/SKILL.md", "[x](../../../../docs/a.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "plugins/p/skills/s/SKILL.md" in proc.stderr and "docs/a.md" in proc.stderr


def test_passes_on_plugin_links_that_stay_inside_the_plugin_root(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/skills/s/SKILL.md", "[x](../t/SKILL.md) [y](../../README.md)\n")
    write(tmp_path, "plugins/p/skills/t/SKILL.md", "# t\n")
    write(tmp_path, "plugins/p/README.md", "# p\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_link_through_a_repository_blob_url_to_a_missing_file(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/skills/s/runbook.md", f"[実測]({URL}/docs/research/無い記録.md)\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "plugins/p/skills/s/runbook.md" in proc.stderr and "無い記録.md" in proc.stderr


def test_fails_on_a_link_through_a_repository_blob_url_to_a_missing_heading(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/a.md", f"[x]({URL}/docs/b.md#無い見出し)\n")
    write(tmp_path, "docs/b.md", "## 有る見出し\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "plugins/p/a.md" in proc.stderr and "無い見出し" in proc.stderr


def test_passes_on_a_plugin_link_through_a_repository_blob_url_outside_the_plugin_root(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/a.md", f"[x]({URL}/docs/b.md#有る見出し) [y]({URL}/docs/b.md)\n")
    write(tmp_path, "docs/b.md", "## 有る見出し\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_a_link_through_another_repositorys_blob_url_is_not_read(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](https://github.com/mattpocock/skills/blob/main/docs/missing.md#x)\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_a_percent_encoded_relative_path_is_read_literally(tmp_path: Path) -> None:
    write(tmp_path, "docs/a.md", "[x](b%20c.md)\n")
    write(tmp_path, "docs/b c.md", "# b\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "b%20c.md" in proc.stderr


GATE_SCRIPT = "plugins/dev-workflow/scripts/ready_wait_merge.sh"


@pytest.mark.parametrize(
    "written",
    [
        pytest.param("docs/decisions/0004-renamed.md", id="missing-file"),
        pytest.param("docs/decisions/0004", id="number-only"),
    ],
)
def test_fails_on_a_decision_path_in_ready_wait_merge_that_points_at_no_file(tmp_path: Path, written: str) -> None:
    write(tmp_path, "docs/decisions/0004-gate.md", "# 0004\n")
    write(tmp_path, GATE_SCRIPT, f"# （マージゲートは API を直接叩く → {written}）。\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert GATE_SCRIPT in proc.stderr and written in proc.stderr


def test_passes_on_decision_paths_in_ready_wait_merge_that_point_at_files(tmp_path: Path) -> None:
    write(tmp_path, "docs/decisions/0004-gate.md", "# 0004\n")
    write(tmp_path, GATE_SCRIPT, "# → docs/decisions/0004-gate.md）。\n# see docs/decisions/0004-gate.md.\n")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_broken_decision_path_in_a_plugin_script_of_any_name(tmp_path: Path) -> None:
    write(tmp_path, "plugins/p/scripts/renamed.sh", "# → docs/decisions/0004-gone.md\n")
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "plugins/p/scripts/renamed.sh" in proc.stderr and "0004-gone.md" in proc.stderr
