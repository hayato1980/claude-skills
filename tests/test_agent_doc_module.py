"""agent_doc.py: docs/agents/*.md を agent-headings.json の契約に沿って読む module（CLI を subprocess で実行して確かめる）。

interface は 2 つ。`read`（文書と見出しから値の列）と `missing`（spec と根から足りない見出し）。
別の spec を `--spec` で渡して試す。終了コード: 0 = 読めた・不足なし / 1 = 読めない・不足あり / 3 = 用法・spec の誤り。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import CLOSING_FENCES, SCRIPTS

MODULE = SCRIPTS / "agent_doc.py"


def spec_of(tmp_path: Path, files: list[dict[str, object]]) -> Path:
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"files": files}, ensure_ascii=False), encoding="utf-8")
    return spec


def call(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(MODULE), *map(str, args)], capture_output=True, text=True, check=False)


def doc_of(tmp_path: Path, body: str, name: str = "a.md") -> Path:
    path = tmp_path / "docs" / "agents" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


FILE = {"path": "docs/agents/a.md", "headings": ["甲"], "optional_headings": ["乙"]}


def read(tmp_path: Path, body: str, heading: str, files: list[dict[str, object]] | None = None) -> subprocess.CompletedProcess[str]:
    return call("read", "--spec", spec_of(tmp_path, files or [FILE]), doc_of(tmp_path, body), heading)


def test_reads_bullets_from_a_spec_other_than_the_default(tmp_path: Path) -> None:
    proc = read(tmp_path, "## 甲\n- `a`\n- `b c` — 注記\n\n## 次\n- `x`\n", "甲")
    assert (proc.returncode, proc.stdout) == (0, "a\nb c\n")


def test_a_heading_the_spec_does_not_declare_is_a_usage_error(tmp_path: Path) -> None:
    assert read(tmp_path, "## 丙\n- `a`\n", "丙").returncode == 3


def test_a_broken_spec_is_a_usage_error(tmp_path: Path) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text("{not json", encoding="utf-8")
    assert call("read", "--spec", spec, doc_of(tmp_path, "## 甲\n- `a`\n"), "甲").returncode == 3


FORMER = [{**FILE, "former_headings": {"甲": ["旧甲"], "乙": ["旧乙"]}}]


def test_a_section_under_a_former_name_is_read_as_the_current_heading(tmp_path: Path) -> None:
    proc = read(tmp_path, "## 旧甲\n- `old`\n", "甲", FORMER)
    assert (proc.returncode, proc.stdout) == (0, "old\n")


def test_sections_under_the_current_and_the_former_name_are_concatenated_in_document_order(tmp_path: Path) -> None:
    proc = read(tmp_path, "## 旧甲\n- `old`\n## 甲\n- `new`\n", "甲", FORMER)
    assert proc.stdout.splitlines() == ["old", "new"]


def test_a_former_name_only_in_a_fence_is_not_read(tmp_path: Path) -> None:
    proc = read(tmp_path, "```\n## 旧甲\n- `x`\n```\n", "甲", FORMER)
    assert (proc.returncode, proc.stdout) == (1, "")


@pytest.mark.parametrize(("opener", "closer"), CLOSING_FENCES)
def test_a_bullet_or_heading_in_a_fence_is_example_code_not_config(tmp_path: Path, opener: str, closer: str) -> None:
    body = f"## 甲\n- `real`\n{opener}\n- `fake`\n## 乙\n{closer}\n- `real2`\n"
    assert read(tmp_path, body, "甲").stdout.splitlines() == ["real", "real2"]


KEYED = [{"path": "docs/agents/k.md", "headings": ["/implement"], "value_keys": {"/implement": "止める"}}]


def test_a_heading_with_a_declared_key_reads_the_value_of_key_value_lines(tmp_path: Path) -> None:
    proc = read(tmp_path, "## /implement\n\n- `bullet は読まない`\n止める: はい  \n", "/implement", KEYED)
    assert (proc.returncode, proc.stdout) == (0, "はい\n")


def test_a_key_value_line_in_a_fence_is_not_read(tmp_path: Path) -> None:
    proc = read(tmp_path, "## /implement\n```\n止める: はい\n```\n止める: いいえ\n", "/implement", KEYED)
    assert proc.stdout == "いいえ\n"


def test_a_key_value_heading_without_the_key_line_cannot_be_read(tmp_path: Path) -> None:
    assert read(tmp_path, "## /implement\n\n文章だけ\n", "/implement", KEYED).returncode == 1


def test_a_value_key_for_a_heading_the_spec_does_not_declare_is_a_spec_error(tmp_path: Path) -> None:
    broken = [{**KEYED[0], "value_keys": {"別の見出し": "止める"}}]
    assert read(tmp_path, "## /implement\n止める: はい\n", "/implement", broken).returncode == 3


# `missing`: spec と根から、足りない見出しを数える。
def missing(tmp_path: Path, files: list[dict[str, object]], *extra: str) -> subprocess.CompletedProcess[str]:
    return call("missing", "--spec", spec_of(tmp_path, files), "--root", tmp_path, *extra)


def test_missing_names_the_file_and_the_absent_heading(tmp_path: Path) -> None:
    doc_of(tmp_path, "## 甲\n")
    proc = missing(tmp_path, [{**FILE, "headings": ["甲", "丙"]}])
    assert proc.returncode == 1
    assert "docs/agents/a.md" in proc.stderr and "## 丙" in proc.stderr and "## 甲" not in proc.stderr


def test_missing_passes_when_every_required_heading_is_present(tmp_path: Path) -> None:
    doc_of(tmp_path, "## 甲\n")
    assert missing(tmp_path, [FILE]).returncode == 0


def test_missing_ignores_a_listed_path_and_an_absent_optional_file(tmp_path: Path) -> None:
    assert missing(tmp_path, [FILE], "--ignore", "docs/agents/a.md").returncode == 0
    assert missing(tmp_path, [{**FILE, "optional": True}]).returncode == 0
    assert missing(tmp_path, [FILE]).returncode == 1


def test_missing_with_a_broken_spec_is_exit_3(tmp_path: Path) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    assert call("missing", "--spec", spec, "--root", tmp_path).returncode == 3


DOCS = {
    "current": "## 甲\n- `x`\n",
    "former-only": "## 旧甲\n- `x`\n",
    "both": "## 旧甲\n- `x`\n## 甲\n- `y`\n",
    "neither": "## 別\n- `x`\n",
    "fenced-current": "```\n## 甲\n- `x`\n```\n",
    "fenced-former": "~~~\n## 旧甲\n- `x`\n~~~\n",
    "cr-former": "## 旧甲\r\n- `x`\r\n",
    "empty-former": "## 旧甲\n\n文章だけ\n",
}


@pytest.mark.parametrize("body", DOCS.values(), ids=DOCS.keys())
def test_the_reader_and_the_checker_treat_a_document_the_same_way(tmp_path: Path, body: str) -> None:
    """見出しがあるか（missing）と、読めるか（read）は、同じ文書で同じ向きに答える。値が空の節はあるだけで、`missing` は見出しの有無だけを見る。"""
    files = [{"path": "docs/agents/a.md", "headings": ["甲"], "former_headings": {"甲": ["旧甲"]}}]
    doc_of(tmp_path, body)
    has_heading = missing(tmp_path, files).returncode == 0
    reads = call("read", "--spec", spec_of(tmp_path, files), tmp_path / "docs" / "agents" / "a.md", "甲").returncode == 0
    if body == DOCS["empty-former"]:
        assert has_heading and not reads  # 見出しはあるが値が空 = 読めない（見出しの有無と値の有無は別の問い）
    else:
        assert has_heading == reads


def test_a_missing_file_is_fine_when_the_spec_says_the_file_is_optional(tmp_path: Path) -> None:
    """ファイル単位の任意（optional）は、ファイルが無ければ何も出さず成功する。必須のファイルが無ければ読めない。"""
    spec = spec_of(tmp_path, [{**FILE, "optional": True}])
    proc = call("read", "--spec", spec, tmp_path / "docs" / "agents" / "a.md", "甲")
    assert (proc.returncode, proc.stdout) == (0, "")
    assert call("read", "--spec", spec_of(tmp_path, [FILE]), tmp_path / "docs" / "agents" / "a.md", "甲").returncode == 1


def test_a_key_value_line_needs_a_space_after_the_colon(tmp_path: Path) -> None:
    """`キー:値`（空白なし）は値の形ではない（旧い hook の読み方と同じ）。"""
    assert read(tmp_path, "## /implement\n止める:はい\n", "/implement", KEYED).returncode == 1
    assert read(tmp_path, "## /implement\n止める:  はい\n", "/implement", KEYED).stdout == "はい\n"


def test_a_value_with_invalid_utf8_is_written_back_as_the_same_bytes_even_with_strict_stdout(tmp_path: Path) -> None:
    doc = tmp_path / "d.md"
    doc.write_bytes("## 甲\n- `bad".encode() + b"\xff`\n")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8:strict", "PYTHONUTF8": "0"}
    spec = spec_of(tmp_path, [FILE])
    proc = subprocess.run([sys.executable, str(MODULE), "read", "--spec", str(spec), str(doc), "甲"], capture_output=True, env=env, check=False)
    assert (proc.returncode, proc.stdout) == (0, "bad".encode() + b"\xff\n")


def test_the_missing_message_quotes_the_heading_in_backticks(tmp_path: Path) -> None:
    """利用側リポの CI ログに出る文言は、旧い checker と同じ形（見出しをバッククォートで囲む）。"""
    doc_of(tmp_path, "## 別\n")
    proc = missing(tmp_path, [FILE])
    assert "見出し `## 甲` がありません" in proc.stderr
