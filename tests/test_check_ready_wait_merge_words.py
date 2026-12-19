"""check_ready_wait_merge_words.py: 結果の語彙の正本・スクリプト・runbook 7-2c の一致検査。

テストは一時ディレクトリに作った文書でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from conftest import REPO_ROOT

CHECK = REPO_ROOT / "scripts" / "ci" / "check_ready_wait_merge_words.py"
WORDS = "# 正本\nmerged 0 do 終える\nci-red 1 judge 指摘を読む\napi-error 1 do 人へ渡す\n"
SCRIPT = 'RESULT="merged"\ndie ci-red "x"\ndie api-error "y"\n'
RUNBOOK = """### 7-2c. 結果が merged 以外のとき —— 結果の対応表

語彙: `merged`（終了コード 0）、`ci-red` / `api-error`（終了コード 1）。時間は変えられる。

| `result:` の語 | 意味 | やること |
|---|---|---|
| `ci-red`（文言） | 赤 | 戻す |
| `result:` で始まる行が無い | 中継 | 渡す |

### 次の節
"""


def run(tmp_path: Path, *, words: str = WORDS, script: str = SCRIPT, runbook: str = RUNBOOK) -> subprocess.CompletedProcess[str]:
    (tmp_path / "w.words").write_text(words, encoding="utf-8")
    (tmp_path / "s.sh").write_text(script, encoding="utf-8")
    (tmp_path / "runbook.md").write_text(runbook, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(CHECK), "--words", str(tmp_path / "w.words"), "--script", str(tmp_path / "s.sh"), "--runbook", str(tmp_path / "runbook.md")],
        capture_output=True, text=True, check=False,
    )


def test_passes_when_all_three_agree(tmp_path: Path) -> None:
    assert run(tmp_path).returncode == 0


def test_fails_on_a_word_the_script_emits_that_the_list_lacks(tmp_path: Path) -> None:
    proc = run(tmp_path, script=SCRIPT + 'die brand-new "z"\n')
    assert proc.returncode == 1
    assert "brand-new" in proc.stderr


def test_fails_on_a_listed_word_the_script_never_emits(tmp_path: Path) -> None:
    proc = run(tmp_path, script='RESULT="merged"\ndie ci-red "x"\n')
    assert proc.returncode == 1
    assert "api-error" in proc.stderr


def test_fails_on_a_word_missing_from_the_vocabulary_line(tmp_path: Path) -> None:
    proc = run(tmp_path, runbook=RUNBOOK.replace(" / `api-error`", ""))
    assert proc.returncode == 1
    assert "api-error" in proc.stderr


def test_fails_on_a_vocabulary_word_the_list_lacks(tmp_path: Path) -> None:
    proc = run(tmp_path, runbook=RUNBOOK.replace("`api-error`（終了コード 1）", "`api-error` / `ghost`（終了コード 1）"))
    assert proc.returncode == 1
    assert "ghost" in proc.stderr


def test_fails_on_a_wrong_exit_code_in_the_vocabulary_line(tmp_path: Path) -> None:
    proc = run(tmp_path, runbook=RUNBOOK.replace("`merged`（終了コード 0）、`ci-red` / `api-error`（終了コード 1）", "`merged` / `ci-red`（終了コード 0）、`api-error`（終了コード 1）"))
    assert proc.returncode == 1
    assert "ci-red" in proc.stderr


def test_passes_when_the_table_lacks_a_row_for_a_word(tmp_path: Path) -> None:
    assert run(tmp_path, runbook=RUNBOOK.replace("| `ci-red`（文言） | 赤 | 戻す |\n", "")).returncode == 0


def test_fails_on_a_table_row_for_a_do_word(tmp_path: Path) -> None:
    proc = run(tmp_path, runbook=RUNBOOK.replace("| `ci-red`（文言） | 赤 | 戻す |", "| `ci-red`（文言） | 赤 | 戻す |\n| `api-error` | 失敗 | 渡す |"))
    assert proc.returncode == 1
    assert "api-error" in proc.stderr


def test_fails_on_a_table_word_the_list_lacks(tmp_path: Path) -> None:
    proc = run(tmp_path, runbook=RUNBOOK.replace("| `ci-red`（文言） | 赤 | 戻す |", "| `ci-red`（文言） | 赤 | 戻す |\n| `ghost-word` | ? | ? |"))
    assert proc.returncode == 1
    assert "ghost-word" in proc.stderr


def test_a_missing_vocabulary_line_is_unreadable(tmp_path: Path) -> None:
    assert run(tmp_path, runbook=RUNBOOK.replace("語彙:", "用語:")).returncode == 3


def test_fails_on_a_word_without_a_kind_or_text(tmp_path: Path) -> None:
    proc = run(tmp_path, words=WORDS.replace("api-error 1 do 人へ渡す", "api-error 1"))
    assert proc.returncode == 1
    assert "api-error" in proc.stderr


def test_fails_on_a_kind_that_is_neither_do_nor_judge(tmp_path: Path) -> None:
    proc = run(tmp_path, words=WORDS.replace("ci-red 1 judge", "ci-red 1 maybe"))
    assert proc.returncode == 1
    assert "ci-red" in proc.stderr
