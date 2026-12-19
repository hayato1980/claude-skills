"""check_test_file_reads.py: 追加・変更したテストが、リポのファイルの中身を読んで照合していないか（判断 0007）。

テストは一時 git リポに base と変更をコミットしてスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from fake_github import git

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_test_file_reads.py"
TEST = "tests/test_sample.py"

HEADER = "from pathlib import Path\n\nDOC = Path(__file__).parent / 'doc.md'\n\n"


def commit(reads_repo: Path, message: str) -> None:
    git(reads_repo, "add", "-A")
    git(reads_repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)


def write(reads_repo: Path, rel: str, text: str) -> None:
    path = reads_repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def reads_repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    write(path, "README.md", "x\n")
    commit(path, "base")
    git(path, "branch", "base")
    return path


def run(reads_repo: Path, base: str = "base") -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(reads_repo), "--base", base], capture_output=True, text=True, check=False)


def changed(reads_repo: Path, rel: str, text: str) -> subprocess.CompletedProcess[str]:
    write(reads_repo, rel, text)
    commit(reads_repo, "change")
    return run(reads_repo)


def test_fails_on_a_substring_check_against_a_file_read_from_a_path_built_from_file(reads_repo: Path) -> None:
    proc = changed(reads_repo, TEST, HEADER + "def test_doc() -> None:\n    assert 'x' in DOC.read_text()\n")
    assert proc.returncode == 1
    assert proc.stderr.count("\n") == 1
    assert f"{TEST}:6:" in proc.stderr and "判断 0007" in proc.stderr


def test_passes_on_a_test_that_runs_the_target(reads_repo: Path) -> None:
    body = "import subprocess\n\n\ndef test_run() -> None:\n    out = subprocess.run(['echo', 'x'], capture_output=True, text=True).stdout\n    assert 'x' in out\n"
    assert changed(reads_repo, TEST, body).returncode == 0


def test_exits_3_when_the_base_does_not_exist(reads_repo: Path) -> None:
    proc = run(reads_repo, base="無い")
    assert proc.returncode == 3
    assert "読めません" in proc.stderr


# --- 範囲: 追加行を含む関数・最上位の文だけ ---

OLD = HEADER + "def test_old() -> None:\n    assert 'x' in DOC.read_text()\n"


def test_ignores_an_existing_test_the_diff_does_not_touch(reads_repo: Path) -> None:
    write(reads_repo, TEST, OLD)
    commit(reads_repo, "old")
    git(reads_repo, "branch", "-f", "base")
    proc = changed(reads_repo, TEST, OLD + "\n\ndef test_new() -> None:\n    assert 1 + 1 == 2\n")
    assert proc.returncode == 0, proc.stderr


def test_fails_on_an_existing_check_once_the_same_function_is_touched(reads_repo: Path) -> None:
    write(reads_repo, TEST, OLD)
    commit(reads_repo, "old")
    git(reads_repo, "branch", "-f", "base")
    proc = changed(reads_repo, TEST, OLD.replace("assert 'x' in DOC.read_text()", "assert 'y' in DOC.read_text()"))
    assert proc.returncode == 1
    assert f"{TEST}:6:" in proc.stderr


def test_fails_on_a_top_level_statement_that_was_added(reads_repo: Path) -> None:
    proc = changed(reads_repo, TEST, HEADER + "assert 'x' in DOC.read_text()\n")
    assert proc.returncode == 1
    assert f"{TEST}:5:" in proc.stderr


def test_ignores_files_that_are_not_tests(reads_repo: Path) -> None:
    write(reads_repo, "scripts/helper.py", HEADER + "assert 'x' in DOC.read_text()\n")
    write(reads_repo, "tests/helper_data.py", HEADER + "assert 'x' in DOC.read_text()\n")
    commit(reads_repo, "files")
    assert run(reads_repo).returncode == 0


def test_checks_conftest(reads_repo: Path) -> None:
    proc = changed(reads_repo, "tests/conftest.py", HEADER + "def helper() -> bool:\n    return 'x' in DOC.read_text()\n")
    assert proc.returncode == 1


# --- path の出どころ: import 先まで ---

CONFTEST = "from pathlib import Path\n\nREPO_ROOT = Path(__file__).resolve().parents[1]\nPLUGIN = REPO_ROOT / 'plugins' / 'p'\n"


def test_follows_a_path_constant_imported_from_a_tests_module(reads_repo: Path) -> None:
    write(reads_repo, "tests/conftest.py", CONFTEST)
    commit(reads_repo, "conftest")
    git(reads_repo, "branch", "-f", "base")
    proc = changed(reads_repo, TEST, "from conftest import PLUGIN\n\n\ndef test_a() -> None:\n    assert 'x' in (PLUGIN / 'a.md').read_text()\n")
    assert proc.returncode == 1
    assert f"{TEST}:5:" in proc.stderr


def test_does_not_flag_a_path_that_is_not_built_from_file(reads_repo: Path) -> None:
    write(reads_repo, "tests/conftest.py", CONFTEST)
    commit(reads_repo, "conftest")
    git(reads_repo, "branch", "-f", "base")
    body = "from conftest import PLUGIN\n\n\ndef test_a(tmp_path) -> None:\n    path = tmp_path / 'a.md'\n    path.write_text('x')\n    assert 'x' in path.read_text()\n    assert PLUGIN is not None\n"
    assert changed(reads_repo, TEST, body).returncode == 0


# --- 読んだ文字列の受け渡し ---


@pytest.mark.parametrize(
    "body",
    [
        "def test_a() -> None:\n    text = DOC.read_text()\n    assert 'x' in text\n",
        "def test_a() -> None:\n    lines = DOC.read_text().splitlines()\n    assert any('x' in line for line in lines)\n",
        "def test_a() -> None:\n    for line in DOC.read_text().splitlines():\n        assert 'x' not in line\n",
        "def test_a() -> None:\n    with open(DOC, encoding='utf-8') as handle:\n        assert 'x' in handle.read()\n",
        "def test_a() -> None:\n    with DOC.open() as handle:\n        for line in handle:\n            assert 'x' in line\n",
        "def test_a() -> None:\n    assert DOC.read_text().find('x') >= 0\n",
        "def test_a() -> None:\n    assert DOC.read_text().count('x') == 1\n",
        "import re\n\n\ndef test_a() -> None:\n    assert re.search('x', DOC.read_text())\n",
        "import re\n\n\ndef test_a() -> None:\n    doc = DOC.read_text()\n    assert re.findall('x', doc)\n",
        "import re\n\nPATTERN = re.compile('x')\n\n\ndef test_a() -> None:\n    assert PATTERN.search(DOC.read_text())\n",
        "import re\n\n\ndef test_a() -> None:\n    assert re.compile('x').findall(DOC.read_text())\n",
        "TEXT = DOC.read_text()\n\n\ndef test_a() -> None:\n    assert 'x' in TEXT\n",
        "def doc_text() -> str:\n    return DOC.read_text()\n\n\ndef test_a() -> None:\n    assert 'x' in doc_text()\n",
        "def read(path: Path) -> str:\n    return path.read_text(encoding='utf-8')\n\n\ndef test_a() -> None:\n    assert 'x' in read(DOC)\n",
    ],
    ids=[
        "assigned-name", "lines-any", "loop", "open-read", "open-iterate", "find", "count", "re-function",
        "re-after-assign", "compiled-constant", "compiled-inline", "module-constant", "helper-return", "helper-with-argument",
    ],
)
def test_fails_on_a_check_against_content_handed_over_in_these_ways(reads_repo: Path, body: str) -> None:
    proc = changed(reads_repo, TEST, HEADER + body)
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr.count("\n") == 1


@pytest.mark.parametrize(
    "body",
    [
        "import json\n\n\ndef test_a() -> None:\n    data = json.loads(DOC.read_text())\n    assert 'x' in data\n",
        "import yaml\n\n\ndef test_a() -> None:\n    data = yaml.safe_load(DOC.read_text())\n    assert 'x' in data['keys']\n",
        "def test_a() -> None:\n    assert DOC.exists()\n    assert DOC.name in {'doc.md'}\n",
        "def test_a(tmp_path) -> None:\n    (tmp_path / 'a.md').write_text('x')\n    assert 'x' in (tmp_path / 'a.md').read_text()\n",
    ],
    ids=["json", "yaml", "path-only", "tmp-path"],
)
def test_passes_on_shapes_the_decision_allows(reads_repo: Path, body: str) -> None:
    proc = changed(reads_repo, TEST, HEADER + body)
    assert proc.returncode == 0, proc.stderr


# --- grep 相当の実行 ---


@pytest.mark.parametrize(
    "body",
    [
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.run(['grep', '-n', 'x', str(DOC)], check=False)\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.run(f'grep -n x {DOC}', shell=True, check=False)\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.run(['bash', '-c', f'cd /; awk 1 {DOC} | wc -l'], check=False)\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.check_output(['rg', 'x', DOC])\n",
    ],
    ids=["argv", "shell-string", "second-command", "rg"],
)
def test_fails_on_grep_like_commands_run_on_a_repo_file(reads_repo: Path, body: str) -> None:
    proc = changed(reads_repo, TEST, HEADER + body)
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr.count("\n") == 1


@pytest.mark.parametrize(
    "body",
    [
        "import subprocess\n\n\ndef test_a() -> None:\n    script = 'set -o | grep -E \"^pipefail\"'\n    subprocess.run(['bash', '-c', script, '_', str(DOC)], check=False)\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    out = subprocess.run(['echo', 'x'], capture_output=True, text=True).stdout\n    subprocess.run('grep x', input=out, shell=True, check=False)\n",
        "import subprocess\n\n\ndef test_a(tmp_path) -> None:\n    subprocess.run(['grep', 'x', str(tmp_path / 'a.txt')], check=False)\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.run(['bash', str(DOC)], check=False)\n",
    ],
    ids=["after-pipe", "stdin", "tmp-path", "other-command"],
)
def test_passes_on_grep_shapes_the_decision_allows(reads_repo: Path, body: str) -> None:
    proc = changed(reads_repo, TEST, HEADER + body)
    assert proc.returncode == 0, proc.stderr


# --- レビューの指摘: 取りこぼし・偽陽性 ---


@pytest.mark.parametrize(
    "body",
    [
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.run(f'echo hi | grep x {DOC}', shell=True, check=False)\n",
        "import os\n\n\ndef test_a() -> None:\n    os.system(f'grep -q x {DOC}')\n",
        "import os\n\n\ndef test_a() -> None:\n    os.popen(f'grep x {DOC}').read()\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.getoutput(f'grep x {DOC}')\n",
        "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.getstatusoutput(f'grep x {DOC}')\n",
    ],
    ids=["after-pipe-with-path", "os-system", "os-popen", "getoutput", "getstatusoutput"],
)
def test_fails_on_grep_shapes_that_take_the_repo_file_as_an_argument(reads_repo: Path, body: str) -> None:
    proc = changed(reads_repo, TEST, HEADER + body)
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr.count("\n") == 1


def test_passes_when_the_repo_path_is_only_the_working_directory_of_a_grep_on_standard_input(reads_repo: Path) -> None:
    body = "import subprocess\n\n\ndef test_a() -> None:\n    subprocess.run(['grep', '-q', 'x'], input='x', cwd=DOC.parent, check=True)\n"
    assert changed(reads_repo, TEST, HEADER + body).returncode == 0


@pytest.mark.parametrize(
    "body",
    [
        "from re import search\n\n\ndef test_a() -> None:\n    assert search('x', DOC.read_text())\n",
        "import re as rx\n\n\ndef test_a() -> None:\n    assert rx.search('x', DOC.read_text())\n",
        "from re import compile as build\n\nPATTERN = build('x')\n\n\ndef test_a() -> None:\n    assert PATTERN.search(DOC.read_text())\n",
        "from re import compile\n\n\ndef test_a() -> None:\n    assert compile('x').search(DOC.read_text())\n",
    ],
    ids=["from-import", "module-alias", "compile-alias", "compile-name"],
)
def test_fails_on_re_reached_through_an_import_alias(reads_repo: Path, body: str) -> None:
    proc = changed(reads_repo, TEST, HEADER + body)
    assert proc.returncode == 1, proc.stderr


@pytest.mark.parametrize(
    "line",
    [
        "import conftest\n\n\ndef test_a() -> None:\n    assert 'x' in (conftest.PLUGIN / 'a.md').read_text()\n",
        "from tests.conftest import PLUGIN\n\n\ndef test_a() -> None:\n    assert 'x' in (PLUGIN / 'a.md').read_text()\n",
        "import conftest as c\n\n\ndef test_a() -> None:\n    assert 'x' in c.read_doc()\n",
    ],
    ids=["module-attribute", "package-path", "module-function"],
)
def test_follows_imports_written_as_a_module_attribute_or_a_package_path(reads_repo: Path, line: str) -> None:
    write(reads_repo, "tests/conftest.py", CONFTEST + "\n\ndef read_doc() -> str:\n    return (PLUGIN / 'a.md').read_text()\n")
    commit(reads_repo, "conftest")
    git(reads_repo, "branch", "-f", "base")
    proc = changed(reads_repo, TEST, line)
    assert proc.returncode == 1, proc.stderr
