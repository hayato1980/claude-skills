"""check_decision_notes.py: 判断を変えた差分に、冒頭の引用ブロックと索引の追記があるか（#373）。

テストは一時 git リポに base と変更をコミットしてスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from gitrepo import commit, git, write

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_decision_notes.py"
INDEX = "docs/decisions/README.md"
ONE = "docs/decisions/0001-one.md"
TWO = "docs/decisions/0002-two.md"

NOTE = "> 決めたこと 1 は後から変えた。\n"
INDEX_TEXT = "# 判断の記録\n\n| 番号 | 判断 |\n|---|---|\n| [0001](./0001-one.md) | 一 |\n| [0002](./0002-two.md) | 二 |\n"
NOTED_INDEX = INDEX_TEXT.replace("| 一 |", "| 一（後から変更） |")


def decision(number: str, body: str, quote: str = "") -> str:
    head = f"# {number}: 題\n\n"
    if quote:
        head += quote + "\n"
    return head + "## 決めたこと\n\n" + body


@pytest.fixture
def decisions_repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    write(path, INDEX, INDEX_TEXT)
    write(path, ONE, decision("0001", "1. 甲にする。\n"))
    write(path, TWO, decision("0002", "1. 乙にする。\n"))
    commit(path, "base")
    git(path, "branch", "base")
    return path


def run(repo: Path, base: str = "base") -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo), "--base", base], capture_output=True, text=True, check=False)


def changed(repo: Path, files: dict[str, str], message: str = "change") -> subprocess.CompletedProcess[str]:
    for rel, text in files.items():
        write(repo, rel, text)
    commit(repo, message)
    return run(repo)


BODY_CHANGED = decision("0001", "1. 丙にする。\n")
NOTED = decision("0001", "1. 丙にする。\n", NOTE)


def test_fails_when_the_body_changes_without_a_quote_block_and_an_index_note(decisions_repo: Path) -> None:
    proc = changed(decisions_repo, {ONE: BODY_CHANGED})
    assert proc.returncode == 1
    assert "0001" in proc.stderr and "引用ブロック" in proc.stderr and "索引" in proc.stderr
    assert "0002" not in proc.stderr


def test_passes_when_both_the_quote_block_and_the_index_row_change(decisions_repo: Path) -> None:
    proc = changed(decisions_repo, {ONE: NOTED, INDEX: NOTED_INDEX})
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    ("files", "missing", "present"),
    [
        pytest.param({ONE: NOTED}, "索引の行", "引用ブロック", id="index-row-missing"),
        pytest.param({ONE: BODY_CHANGED, INDEX: NOTED_INDEX}, "引用ブロック", "索引の行", id="quote-block-missing"),
    ],
)
def test_fails_when_only_one_of_the_two_notes_is_there_and_names_the_missing_one(decisions_repo: Path, files: dict[str, str], missing: str, present: str) -> None:
    proc = changed(decisions_repo, files)
    assert proc.returncode == 1
    assert missing in proc.stderr and present not in proc.stderr


def test_passes_when_only_link_urls_and_blank_lines_change(decisions_repo: Path) -> None:
    write(decisions_repo, ONE, decision("0001", "1. [手順](./old.md#節) に従う。\n2. 甲にする。\n"))
    commit(decisions_repo, "link")
    git(decisions_repo, "branch", "-f", "base")
    proc = changed(decisions_repo, {ONE: decision("0001", "\n1. [手順](../new.md) に従う。\n\n2. 甲にする。\n\n")})
    assert proc.returncode == 0, proc.stderr


def test_fails_when_the_text_of_a_link_changes(decisions_repo: Path) -> None:
    write(decisions_repo, ONE, decision("0001", "1. [手順](./a.md) に従う。\n"))
    commit(decisions_repo, "link")
    git(decisions_repo, "branch", "-f", "base")
    proc = changed(decisions_repo, {ONE: decision("0001", "1. [別の手順](./a.md) に従う。\n")})
    assert proc.returncode == 1


def test_a_link_url_change_in_the_quote_block_or_the_index_row_is_not_a_note(decisions_repo: Path) -> None:
    write(decisions_repo, ONE, decision("0001", "1. 甲にする。\n", "> [手順](./a.md) を見る。\n"))
    write(decisions_repo, INDEX, INDEX_TEXT.replace("| 一 |", "| [手順](./a.md) 一 |"))
    commit(decisions_repo, "link")
    git(decisions_repo, "branch", "-f", "base")
    moved = decision("0001", "1. 丙にする。\n", "> [手順](./b.md) を見る。\n")
    proc = changed(decisions_repo, {ONE: moved, INDEX: INDEX_TEXT.replace("| 一 |", "| [手順](./b.md) 一 |")})
    assert proc.returncode == 1
    assert "引用ブロック" in proc.stderr and "索引の行" in proc.stderr


def test_the_failure_tells_how_to_declare_that_no_note_is_needed(decisions_repo: Path) -> None:
    proc = changed(decisions_repo, {ONE: BODY_CHANGED})
    assert "Decision-Note-Not-Needed: 0001 <理由>" in proc.stderr


def test_passes_when_a_commit_message_declares_that_no_note_is_needed(decisions_repo: Path) -> None:
    write(decisions_repo, ONE, BODY_CHANGED)
    commit(decisions_repo, "rename a term\n\nDecision-Note-Not-Needed: 0001 語の書き換え\nCo-Authored-By: t <t@example.com>")
    proc = changed(decisions_repo, {"README.md": "後のコミット\n"})
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("Decision-Note-Not-Needed: 0001", id="no-reason"),
        pytest.param("Decision-Note-Not-Needed: 0001   ", id="blank-reason"),
        pytest.param("Decision-Note-Not-Needed: 0001\n次の行は理由ではない", id="reason-on-the-next-line"),
        pytest.param("Decision-Note-Not-Needed: 0002 語の書き換え", id="other-number"),
        pytest.param("例: Decision-Note-Not-Needed: 0001 語の書き換え", id="not-a-line-of-its-own"),
    ],
)
def test_a_declaration_without_a_reason_or_for_another_decision_does_not_pass(decisions_repo: Path, line: str) -> None:
    proc = changed(decisions_repo, {ONE: BODY_CHANGED}, f"change\n\n{line}\n")
    assert proc.returncode == 1


def test_a_declaration_in_a_commit_that_is_already_in_the_base_does_not_pass(decisions_repo: Path) -> None:
    write(decisions_repo, "README.md", "x\n")
    commit(decisions_repo, "old\n\nDecision-Note-Not-Needed: 0001 前の変更の理由")
    git(decisions_repo, "branch", "-f", "base")
    proc = changed(decisions_repo, {ONE: BODY_CHANGED})
    assert proc.returncode == 1


THREE = "docs/decisions/0003-three.md"
LINK_TO_ONE = "> [判断 0001](./0001-one.md) の一部を変えた。\n"
LINK_TO_THREE = "> 決めたこと 1 は [判断 0003](./0003-three.md) で変えた。\n"


def add_third(quote: str, old_quote: str = LINK_TO_THREE) -> dict[str, str]:
    """0003 を足して 0001 を変える差分。0001 の側の追記は揃っている。"""
    return {
        ONE: decision("0001", "1. 甲にする。\n", old_quote),
        THREE: decision("0003", "1. 丙にする。\n", quote),
        INDEX: NOTED_INDEX + "| [0003](./0003-three.md) | 三 |\n",
    }


def test_fails_when_the_newly_linked_decision_has_no_link_back(decisions_repo: Path) -> None:
    proc = changed(decisions_repo, add_third(""))
    assert proc.returncode == 1
    assert proc.stderr.count("\n") == 1
    assert THREE in proc.stderr and "0001" in proc.stderr and "引用ブロック" in proc.stderr


@pytest.mark.parametrize(
    "quote",
    [
        pytest.param(LINK_TO_ONE, id="relative"),
        pytest.param("> [判断 0001](0001-one.md#決めたこと) の一部を変えた。\n", id="no-dot-and-anchor"),
        pytest.param("> [判断 0001](https://github.com/hayato1980/claude-skills/blob/main/docs/decisions/0001-one.md) の一部を変えた。\n", id="blob-url"),
    ],
)
def test_passes_when_both_quote_blocks_link_to_each_other(decisions_repo: Path, quote: str) -> None:
    proc = changed(decisions_repo, add_third(quote))
    assert proc.returncode == 0, proc.stderr


def test_a_link_back_in_the_body_is_not_a_link_back_in_the_quote_block(decisions_repo: Path) -> None:
    files = add_third("")
    files[THREE] = decision("0003", "1. [判断 0001](./0001-one.md) を変える。\n")
    assert changed(decisions_repo, files).returncode == 1


def test_a_declaration_does_not_pass_a_one_sided_link(decisions_repo: Path) -> None:
    write(decisions_repo, "README.md", "x\n")
    commit(decisions_repo, "d\n\nDecision-Note-Not-Needed: 0001 理由\nDecision-Note-Not-Needed: 0003 理由")
    assert changed(decisions_repo, add_third("")).returncode == 1


def test_ignores_a_one_sided_link_that_is_already_in_the_base(decisions_repo: Path) -> None:
    for rel, text in add_third("").items():
        write(decisions_repo, rel, text)
    commit(decisions_repo, "one-sided")
    git(decisions_repo, "branch", "-f", "base")
    quote = LINK_TO_THREE + ">\n> 言い足し。\n"
    proc = changed(decisions_repo, {ONE: decision("0001", "1. 甲にする。\n", quote)})
    assert proc.returncode == 0, proc.stderr


def test_links_to_itself_and_to_documents_that_are_not_decisions_need_no_link_back(decisions_repo: Path) -> None:
    quote = "> [上](./0001-one.md#決めたこと)・[索引](./README.md)・[手順](../agents/x.md)・[外](https://example.com/0002-two.md)\n"
    proc = changed(decisions_repo, {ONE: decision("0001", "1. 甲にする。\n", quote)})
    assert proc.returncode == 0, proc.stderr


def test_exits_3_when_the_base_cannot_be_resolved(decisions_repo: Path) -> None:
    proc = run(decisions_repo, base="nope")
    assert proc.returncode == 3
    assert proc.stderr.startswith("読めません")
