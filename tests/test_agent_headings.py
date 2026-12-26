"""check_agent_headings.py: 利用側リポの docs/agents/*.md に、共有スキルが読む見出しがあるか。

見出しは共有スキルとの契約で、変えるとスキルは何も言わずにその節を読まなくなる。
必須の見出しの一覧は plugins/dev-workflow/agent-headings.json の 1 か所だけが持つ。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import CLOSING_FENCES, NON_CLOSING_FENCES, PLUGIN, REPO_ROOT, SCRIPTS

SCRIPT = REPO_ROOT / ".github" / "actions" / "check-agent-headings" / "check_agent_headings.py"
SPEC = PLUGIN / "agent-headings.json"


def run(spec: Path, root: Path, *ignore: str) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), "--spec", str(spec), "--root", str(root)]
    for path in ignore:
        cmd += ["--ignore", path]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def make_spec(tmp_path: Path, files: list[dict[str, object]]) -> Path:
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"files": files}, ensure_ascii=False), encoding="utf-8")
    return spec


def make_doc(root: Path, name: str, body: str) -> None:
    path = root / "docs" / "agents" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


ONE = [{"path": "docs/agents/a.md", "headings": ["見出し甲", "見出し乙"]}]


def test_passes_when_every_heading_is_present(tmp_path: Path) -> None:
    make_doc(tmp_path, "a.md", "# t\n\n## 見出し甲\n\n## 見出し乙\n")
    assert run(make_spec(tmp_path, ONE), tmp_path).returncode == 0


def test_fails_and_names_the_missing_heading_and_file(tmp_path: Path) -> None:
    make_doc(tmp_path, "a.md", "# t\n\n## 見出し甲\n")
    proc = run(make_spec(tmp_path, ONE), tmp_path)
    assert proc.returncode == 1
    assert "docs/agents/a.md" in proc.stderr
    assert "## 見出し乙" in proc.stderr
    assert "## 見出し甲" not in proc.stderr


def test_heading_must_match_exactly_at_level_two(tmp_path: Path) -> None:
    """言い換え・段落違い・部分一致では契約を満たさない（スキルは行の完全一致で読む）。"""
    make_doc(tmp_path, "a.md", "## 見出し甲です\n### 見出し乙\n見出し乙\n")
    proc = run(make_spec(tmp_path, ONE), tmp_path)
    assert proc.returncode == 1
    assert "## 見出し甲" in proc.stderr and "## 見出し乙" in proc.stderr


def test_trailing_whitespace_and_cr_are_not_a_match(tmp_path: Path) -> None:
    """スキル側（agent_doc.sh 等）は行の完全一致で読む。検査だけが緩いと、緑なのにスキルが読めない。"""
    make_doc(tmp_path, "a.md", "## 見出し甲  \n## 見出し乙\r\n")
    proc = run(make_spec(tmp_path, ONE), tmp_path)
    assert proc.returncode == 1
    assert "## 見出し甲" in proc.stderr and "## 見出し乙" in proc.stderr


def test_the_rule_agrees_with_the_skill_side_reader(tmp_path: Path) -> None:
    """スキル側の実読者（agent_doc.sh）が読めない文書を、この検査も通さない。"""
    reader = SCRIPTS / "agent_doc.sh"
    spec = make_spec(tmp_path, [{"path": "docs/agents/a.md", "headings": ["CI で止めるジョブ"]}])
    fenced = "```\n## CI で止めるジョブ\n- `g`\n```\n"
    for body in (
        "## CI で止めるジョブ\n- `g`\n",
        "## CI で止めるジョブ \n- `g`\n",
        "## CI で止めるジョブ\r\n- `g`\r\n",
        fenced,
        f"{fenced}## CI で止めるジョブ\n- `g`\n",
        "~~~\n## CI で止めるジョブ\n- `g`\n",
    ):
        make_doc(tmp_path, "a.md", body)
        skill_reads = subprocess.run(
            ["bash", str(reader), str(tmp_path / "docs" / "agents" / "a.md"), "CI で止めるジョブ"], capture_output=True, check=False
        ).returncode == 0
        assert (run(spec, tmp_path).returncode == 0) == skill_reads, repr(body)


def test_missing_required_file_fails(tmp_path: Path) -> None:
    proc = run(make_spec(tmp_path, ONE), tmp_path)
    assert proc.returncode == 1
    assert "docs/agents/a.md" in proc.stderr


def test_missing_optional_file_passes_but_present_one_is_checked(tmp_path: Path) -> None:
    spec = make_spec(tmp_path, [{**ONE[0], "optional": True}])
    assert run(spec, tmp_path).returncode == 0
    make_doc(tmp_path, "a.md", "## 見出し甲\n")
    assert run(spec, tmp_path).returncode == 1


def test_optional_heading_may_be_absent_from_an_existing_file_but_required_ones_may_not(tmp_path: Path) -> None:
    """後から足した見出しを、足していない利用側リポの CI で落とさない（ファイルが無くてよい optional とは別）。"""
    spec = make_spec(tmp_path, [{**ONE[0], "optional_headings": ["任意の見出し"]}])
    make_doc(tmp_path, "a.md", "## 見出し甲\n## 見出し乙\n")
    assert run(spec, tmp_path).returncode == 0
    make_doc(tmp_path, "a.md", "## 見出し甲\n")
    proc = run(spec, tmp_path)
    assert proc.returncode == 1
    assert "## 見出し乙" in proc.stderr and "任意の見出し" not in proc.stderr


@pytest.mark.parametrize("bad", ["任意", [1], [""]], ids=["str", "non-str-item", "empty-item"])
def test_malformed_optional_headings_is_a_usage_error(tmp_path: Path, bad: object) -> None:
    make_doc(tmp_path, "a.md", "## 見出し甲\n## 見出し乙\n")
    proc = run(make_spec(tmp_path, [{**ONE[0], "optional_headings": bad}]), tmp_path)
    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr


def test_former_heading_satisfies_the_required_one_during_migration(tmp_path: Path) -> None:
    """改名した見出しは、旧い名前のままの利用側リポも通す（新旧どちらでもよい）。"""
    spec = make_spec(tmp_path, [{**ONE[0], "former_headings": {"見出し乙": ["旧い乙"]}}])
    for body in ("## 見出し甲\n## 見出し乙\n", "## 見出し甲\n## 旧い乙\n"):
        make_doc(tmp_path, "a.md", body)
        assert run(spec, tmp_path).returncode == 0, body
    make_doc(tmp_path, "a.md", "## 見出し甲\n")
    proc = run(spec, tmp_path)
    assert proc.returncode == 1
    assert "## 見出し乙" in proc.stderr


def test_former_heading_does_not_stand_in_for_another_heading(tmp_path: Path) -> None:
    spec = make_spec(tmp_path, [{**ONE[0], "former_headings": {"見出し乙": ["旧い乙"]}}])
    make_doc(tmp_path, "a.md", "## 旧い乙\n")
    proc = run(spec, tmp_path)
    assert proc.returncode == 1
    assert "## 見出し甲" in proc.stderr and "## 見出し乙" not in proc.stderr


@pytest.mark.parametrize(
    "bad",
    [["旧い乙"], {"見出し乙": "旧い乙"}, {"見出し乙": []}, {"見出し乙": [""]}, {"無い見出し": ["旧"]}],
    ids=["list", "str-value", "empty-list", "empty-item", "unknown-key"],
)
def test_malformed_former_headings_is_a_usage_error(tmp_path: Path, bad: object) -> None:
    make_doc(tmp_path, "a.md", "## 見出し甲\n## 見出し乙\n")
    proc = run(make_spec(tmp_path, [{**ONE[0], "former_headings": bad}]), tmp_path)
    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr


def test_ignored_file_is_skipped(tmp_path: Path) -> None:
    assert run(make_spec(tmp_path, ONE), tmp_path, "docs/agents/a.md").returncode == 0


def run_with_list(spec: Path, root: Path, ignore_list: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(SCRIPT), "--spec", str(spec), "--root", str(root), "--ignore-list", ignore_list]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=cwd)


def test_ignore_list_is_split_on_whitespace_and_never_globbed(tmp_path: Path) -> None:
    """glob はカレントに対して展開される。root を変えている呼び出し側で、外すファイルがずれる。"""
    files = [*ONE, {"path": "docs/agents/b.md", "headings": ["丙"]}]
    spec = make_spec(tmp_path, files)
    root = tmp_path / "root"
    root.mkdir()
    cwd = tmp_path / "cwd"
    # 2 件ともカレントに置く。glob を展開する実装なら `*.md` が 2 件になり、全部外れて通ってしまう。
    make_doc(cwd, "a.md", "")
    make_doc(cwd, "b.md", "")
    both = run_with_list(spec, root, "docs/agents/a.md  docs/agents/b.md", cwd)
    assert both.returncode == 0, both.stderr
    glob = run_with_list(spec, root, "docs/agents/*.md", cwd)
    assert glob.returncode == 1, "glob は展開せず、文字列としてしか照合しない"


def test_every_missing_heading_is_reported_in_one_run(tmp_path: Path) -> None:
    files = [*ONE, {"path": "docs/agents/b.md", "headings": ["丙"]}]
    make_doc(tmp_path, "a.md", "# t\n")
    make_doc(tmp_path, "b.md", "# t\n")
    proc = run(make_spec(tmp_path, files), tmp_path)
    assert proc.returncode == 1
    assert all(h in proc.stderr for h in ("## 見出し甲", "## 見出し乙", "## 丙"))


def test_broken_spec_is_a_usage_error_not_a_silent_pass(tmp_path: Path) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    assert run(spec, tmp_path).returncode == 3
    assert run(tmp_path / "nope.json", tmp_path).returncode == 3


@pytest.mark.parametrize(
    "entry",
    [
        {"headings": ["x"]},
        {"path": "docs/agents/a.md"},
        {"path": "docs/agents/a.md", "headings": "見出し甲"},
        {"path": "docs/agents/a.md", "headings": []},
        {"path": "docs/agents/a.md", "headings": [1]},
        {"path": 1, "headings": ["x"]},
        {"path": "docs/agents/a.md", "headings": ["x"], "optional": "yes"},
        "docs/agents/a.md",
    ],
    ids=["no-path", "no-headings", "str-headings", "empty-headings", "non-str-heading", "non-str-path", "bad-optional", "not-a-dict"],
)
def test_malformed_entry_is_a_usage_error_without_a_traceback(tmp_path: Path, entry: object) -> None:
    """終了コード 1（不足あり）と区別する。トレースバックも出さない。"""
    make_doc(tmp_path, "a.md", "## x\n")
    proc = run(make_spec(tmp_path, [entry]), tmp_path)  # type: ignore[list-item]
    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr


# --- 一覧の形 -------------------------------------------------------------------

# 一覧・README の表・スキル本文の見出し参照の突き合わせは scripts/ci/check_heading_references.py（CI のステップ）が持つ。


@pytest.mark.parametrize("entry", json.loads(SPEC.read_text(encoding="utf-8"))["files"], ids=lambda e: e["path"])
def test_spec_entries_are_well_formed(entry: dict[str, object]) -> None:
    assert str(entry["path"]).startswith("docs/agents/")
    assert entry["headings"] and len(set(entry["headings"])) == len(entry["headings"])  # type: ignore[arg-type]


@pytest.mark.parametrize(("opener", "closer"), CLOSING_FENCES)
def test_headings_only_inside_a_fence_do_not_satisfy_the_contract(tmp_path: Path, opener: str, closer: str) -> None:
    """フェンスの中の `## 見出し` は見出しではない（スキル側の読み手と同じ）。外にある見出しは数える。"""
    make_doc(tmp_path, "a.md", f"{opener}\n## 見出し甲\n## 見出し乙\n{closer}\n## 見出し甲\n")
    proc = run(make_spec(tmp_path, ONE), tmp_path)
    assert proc.returncode == 1
    assert "## 見出し乙" in proc.stderr and "## 見出し甲" not in proc.stderr


def test_a_fence_that_never_closes_hides_the_rest_of_the_file(tmp_path: Path) -> None:
    make_doc(tmp_path, "a.md", "## 見出し甲\n```\n## 見出し乙\n")
    proc = run(make_spec(tmp_path, ONE), tmp_path)
    assert proc.returncode == 1 and "## 見出し乙" in proc.stderr


@pytest.mark.parametrize(("opener", "closer", "hides_following"), NON_CLOSING_FENCES)
def test_a_fence_that_does_not_open_or_close_keeps_the_rule(tmp_path: Path, opener: str, closer: str, hides_following: bool) -> None:
    """閉じない組は後ろの見出しも「中」になり、開かない組（インデント 4）は普通の行として読む。"""
    make_doc(tmp_path, "a.md", f"## 見出し甲\n{opener}\n{closer}\n## 見出し乙\n")
    assert run(make_spec(tmp_path, ONE), tmp_path).returncode == (1 if hides_following else 0)


def test_a_former_heading_inside_a_fence_does_not_count_either(tmp_path: Path) -> None:
    spec = make_spec(tmp_path, [{**ONE[0], "former_headings": {"見出し乙": ["旧い乙"]}}])
    make_doc(tmp_path, "a.md", "## 見出し甲\n```\n## 旧い乙\n```\n")
    assert run(spec, tmp_path).returncode == 1


def test_a_document_with_invalid_utf8_gets_the_same_answer_as_the_skill_side_reader(tmp_path: Path) -> None:
    """不正な UTF-8 を含む文書でも、検査は traceback で落ちず、スキル側の読み手（agent_doc.sh）と同じに読む。"""
    spec = make_spec(tmp_path, [{"path": "docs/agents/a.md", "headings": ["CI で止めるジョブ"]}])
    doc = tmp_path / "docs" / "agents" / "a.md"
    doc.parent.mkdir(parents=True)
    doc.write_bytes("## CI で止めるジョブ\n- `g`".encode() + b"\xff\n")
    skill_reads = subprocess.run(["bash", str(SCRIPTS / "agent_doc.sh"), str(doc), "CI で止めるジョブ"], capture_output=True, check=False)
    proc = run(spec, tmp_path)
    assert "Traceback" not in proc.stderr
    assert skill_reads.returncode == 0 and skill_reads.stdout == b"g\n"
    assert proc.returncode == 0


# --- ccw-dispatch.md の表の行 -----------------------------------------------------

DISPATCH = [{"path": "docs/agents/ccw-dispatch.md", "headings": ["モデル表に足す行"]}]


def run_dispatch_doc(tmp_path: Path, model: str, effort: str | None = None, *ignore: str) -> subprocess.CompletedProcess[str]:
    body = f"## モデル表に足す行\n\n{model}\n"
    if effort is not None:
        body += f"\n## effort 表に足す行\n\n{effort}\n"
    make_doc(tmp_path, "ccw-dispatch.md", body)
    return run(make_spec(tmp_path, DISPATCH), tmp_path, *ignore)


def test_a_model_table_left_as_a_markdown_table_fails_and_names_the_heading(tmp_path: Path) -> None:
    proc = run_dispatch_doc(tmp_path, "| フロー語 | モデル |\n|---|---|\n| `run-experiment` | sonnet |")
    assert proc.returncode == 1
    assert "docs/agents/ccw-dispatch.md" in proc.stderr
    assert "## モデル表に足す行" in proc.stderr


@pytest.mark.parametrize(("model", "effort", "shown"), [
    ("- `run-experiment haiku`", None, "- `run-experiment haiku`"),
    ("`run-experiment` は opus のまま。", None, "`run-experiment` は opus のまま。"),
    ("なし", "- `tdd huge`", "- `tdd huge`"),
    ("なし", "- tdd: low", "- tdd: low"),
    ("なし", "`tdd` は common の値。\n\n- `tdd low`", "`tdd` は common の値。"),
], ids=["model-value", "model-paragraph", "effort-value", "effort-shape", "effort-paragraph"])
def test_a_row_dispatch_would_not_use_fails_and_is_shown(tmp_path: Path, model: str, effort: str | None, shown: str) -> None:
    proc = run_dispatch_doc(tmp_path, model, effort)
    assert proc.returncode == 1
    assert shown in proc.stderr


@pytest.mark.parametrize("effort", ["", "なし", "| フロー語 | effort |\n|---|---|\n| `tdd` | low |"], ids=["empty", "none", "table"])
def test_an_effort_heading_with_no_rows_fails_and_names_the_heading(tmp_path: Path, effort: str) -> None:
    proc = run_dispatch_doc(tmp_path, "なし", effort)
    assert proc.returncode == 1
    assert "## effort 表に足す行" in proc.stderr


@pytest.mark.parametrize(("model", "effort"), [
    ("- `run-experiment sonnet`", "- `run-experiment medium`\n- `tdd xhigh`"),
    ("なし", None),
    ("- なし", None),
    ("なし（このリポに `.claude/skills/` のリポ固有スキルは無い）。", None),
    ("- なし（このリポにリポ固有スキルは無い）", None),
    ("- なし。", None),
    ("`なし`", None),
    ("無し。共通表をそのまま使う。", None),
    ("- 無し（このリポにリポ固有スキルは無い）", None),
    ("無し", None),
    ("- `無し`", None),
    ("なし\n\n```markdown\n| フロー語 | モデル |\n|---|---|\n| `x` | sonnet |\n```", "- `tdd low`\n\n~~~\n| `tdd` | max |\n~~~"),
    ("なし\n\n## モデル表（旧い見出し）\n\n| フロー語 | モデル |\n|---|---|\n| `x` | sonnet |", None),
], ids=["bullets", "none", "none-bullet", "none-with-reason", "none-bullet-with-reason", "none-bullet-period", "none-backtick",
        "kanji-none-with-reason", "kanji-none-bullet-with-reason", "kanji-none", "kanji-none-backtick",
        "table-in-fence", "table-under-an-unread-heading"])
def test_readable_tables_pass(tmp_path: Path, model: str, effort: str | None) -> None:
    proc = run_dispatch_doc(tmp_path, model, effort)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("model", [
    "なしの場合は opus。\n\n| フロー語 | モデル |\n|---|---|\n| `x` | sonnet |",
    "なし\n\n| フロー語 | モデル |\n|---|---|\n| `x` | sonnet |",
    "なしの場合は opus。",
    "なし\n\n\u3000| `x` | sonnet |",
], ids=["prose-and-table", "none-and-table", "prose-only", "fullwidth-indented-row"])
def test_a_word_of_none_does_not_excuse_a_table_left_behind(tmp_path: Path, model: str) -> None:
    proc = run_dispatch_doc(tmp_path, model)
    assert proc.returncode == 1
    assert "## モデル表に足す行" in proc.stderr


MIXED_TABLE = "| フロー語 | モデル |\n|---|---|\n| `b` | sonnet |"


@pytest.mark.parametrize(("model", "effort", "heading"), [
    (f"- `a sonnet`\n\n{MIXED_TABLE}", None, "モデル表に足す行"),
    ("なし", f"- `tdd low`\n\n{MIXED_TABLE}", "effort 表に足す行"),
], ids=["model", "effort"])
def test_a_table_mixed_with_bullets_fails_and_shows_every_unused_line(tmp_path: Path, model: str, effort: str | None, heading: str) -> None:
    proc = run_dispatch_doc(tmp_path, model, effort)
    assert proc.returncode == 1
    for line in MIXED_TABLE.splitlines():
        assert f"## {heading}』の行は使わない（Markdown の表は読まない。箇条書きで書く）: {line}" in proc.stderr


def test_a_broken_plugin_spec_is_not_swallowed_by_the_row_check(tmp_path: Path) -> None:
    """表の行は、`--spec` ではなくプラグインの一覧で読む。そちらが壊れていたら 3 で止まる。"""
    tree = tmp_path / "tree"
    for part in (".github/actions/check-agent-headings", "plugins/dev-workflow/scripts"):
        shutil.copytree(REPO_ROOT / part, tree / part)
    (tree / "plugins" / "dev-workflow" / "agent-headings.json").write_text("{}", encoding="utf-8")
    make_doc(tmp_path, "ccw-dispatch.md", "## モデル表に足す行\n\nなし\n")
    copied = tree / SCRIPT.relative_to(REPO_ROOT)
    proc = subprocess.run(
        [sys.executable, str(copied), "--spec", str(make_spec(tmp_path, DISPATCH)), "--root", str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 3
    assert "agent-headings.json" in proc.stderr


def test_the_row_check_needs_nothing_else_from_session_closeout(tmp_path: Path) -> None:
    """利用側の古い python3（3.9）でも動くように、締めの処理のモジュールは読み込まない。"""
    tree = tmp_path / "tree"
    for part in (".github/actions/check-agent-headings", "plugins/dev-workflow/scripts"):
        shutil.copytree(REPO_ROOT / part, tree / part)
    shutil.copy(SPEC, tree / "plugins" / "dev-workflow" / "agent-headings.json")
    for module in (tree / "plugins" / "dev-workflow" / "scripts" / "session_closeout").glob("*.py"):
        if module.name not in ("__init__.py", "dispatch_args.py"):
            module.unlink()
    make_doc(tmp_path, "ccw-dispatch.md", "## モデル表に足す行\n\nなし\n")
    copied = tree / SCRIPT.relative_to(REPO_ROOT)
    proc = subprocess.run(
        [sys.executable, str(copied), "--spec", str(make_spec(tmp_path, DISPATCH)), "--root", str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_the_rows_of_an_ignored_dispatch_doc_are_not_checked(tmp_path: Path) -> None:
    assert run_dispatch_doc(tmp_path, "- `run-experiment haiku`", None, "docs/agents/ccw-dispatch.md").returncode == 0
