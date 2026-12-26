"""check_decision_numbers.py: docs/decisions/ の番号の重複と、README.md の索引との過不足を検査する。

テストは一時ディレクトリに作った fixture でスクリプトを実行し、終了コードと出力だけを見る（判断 0007）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from conftest import REPO_ROOT
from fake_github import serve_handler

SCRIPT = REPO_ROOT / "scripts" / "ci" / "check_decision_numbers.py"


def run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)], capture_output=True, text=True, check=False)


def make_decisions(root: Path, files: list[str], indexed: list[str] | None = None) -> None:
    """files の判断ファイルを作り、indexed（省略時は files 全部）を索引に載せる。"""
    d = root / "docs" / "decisions"
    d.mkdir(parents=True)
    for name in files:
        (d / name).write_text(f"# {name}\n", encoding="utf-8")
    rows = "".join(f"| [{n[:4]}](./{n}) | 題 |\n" for n in (files if indexed is None else indexed))
    (d / "README.md").write_text(f"# 判断の記録\n\n| 番号 | 判断 |\n|---|---|\n{rows}", encoding="utf-8")


def test_passes_when_numbers_are_unique_and_index_matches(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0002-b.md"])
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_naming_the_duplicated_number_and_both_files(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0017-relays-x.md", "0017-reasks-y.md", "0018-z.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0017" in proc.stderr
    assert "0017-relays-x.md" in proc.stderr and "0017-reasks-y.md" in proc.stderr
    assert "0018-z.md" not in proc.stderr


def test_fails_on_a_decision_file_missing_from_the_index(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0002-b.md"], indexed=["0001-a.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0002-b.md" in proc.stderr


def test_fails_on_an_index_row_without_a_file(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"], indexed=["0001-a.md", "0002-gone.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0002-gone.md" in proc.stderr


def test_ignores_files_that_are_not_numbered_decisions(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    (tmp_path / "docs" / "decisions" / "TEMPLATE.md").write_text("# t\n", encoding="utf-8")
    proc = run(tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_fails_on_a_file_listed_twice_in_the_index(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0002-b.md"], indexed=["0001-a.md", "0002-b.md", "0002-b.md"])
    proc = run(tmp_path)
    assert proc.returncode == 1
    assert "0002-b.md" in proc.stderr and "重複" in proc.stderr


def test_exits_3_when_the_decisions_directory_is_missing(tmp_path: Path) -> None:
    proc = run(tmp_path)
    assert proc.returncode == 3


def test_exits_3_when_the_index_is_missing(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    (tmp_path / "docs" / "decisions" / "README.md").unlink()
    proc = run(tmp_path)
    assert proc.returncode == 3


# --- 開いている PR との番号の取り合い（偽の GitHub API を loopback で立てる） ---

Pulls = dict[int, list[tuple[str, str]]]  # PR 番号 -> [(status, filename)]


def api_handler(pulls: Pulls, fail: bool) -> type[BaseHTTPRequestHandler]:
    """GET /repos/o/r/pulls と /pulls/N/files だけ答える。"""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if fail:
                self.send_response(500)
                self.end_headers()
                return
            if path == "/repos/o/r/pulls":
                body: object = [{"number": n} for n in pulls] if "page=1" in self.path else []
            elif path.startswith("/repos/o/r/pulls/") and path.endswith("/files"):
                body = [{"status": s, "filename": f} for s, f in pulls[int(path.split("/")[-2])]]
            else:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: object) -> None:
            pass

    return Handler


@pytest.fixture
def api() -> Iterator[Callable[..., str]]:
    """api(pulls, fail=False) で偽 API を起動し、その URL を返す。テストの終わりに止める。"""
    with ExitStack() as stack:

        def start(pulls: Pulls, fail: bool = False) -> str:
            return f"http://127.0.0.1:{stack.enter_context(serve_handler(api_handler(pulls, fail)))}"

        yield start


def run_with_prs(root: Path, api_url: str, pr: int = 1) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GITHUB_API_URL": api_url, "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t"}
    cmd = [sys.executable, str(SCRIPT), "--root", str(root), "--pr", str(pr)]
    return subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)


def added(name: str) -> tuple[str, str]:
    return ("added", f"docs/decisions/{name}")


def test_fails_when_another_open_pr_adds_the_same_number(tmp_path: Path, api: Callable[..., str]) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0019-mine.md"])
    proc = run_with_prs(tmp_path, api({1: [added("0019-mine.md")], 2: [added("0019-theirs.md")]}))
    assert proc.returncode == 1
    assert "0019" in proc.stderr and "#2" in proc.stderr and "0019-theirs.md" in proc.stderr


def test_ignores_the_own_pr_in_the_open_pr_list(tmp_path: Path, api: Callable[..., str]) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0019-mine.md"])
    proc = run_with_prs(tmp_path, api({1: [added("0019-mine.md")]}))
    assert proc.returncode == 0, proc.stderr


def test_does_not_fail_a_pr_that_adds_no_decision_when_others_clash_with_main(tmp_path: Path, api: Callable[..., str]) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0021-a.md"])  # 0021-a.md は main 由来（この PR は足していない）
    proc = run_with_prs(tmp_path, api({1: [("modified", "README.md")], 2: [added("0021-b.md")]}))
    assert proc.returncode == 0, proc.stderr


def test_passes_when_other_prs_use_other_numbers_or_only_modify(tmp_path: Path, api: Callable[..., str]) -> None:
    make_decisions(tmp_path, ["0001-a.md", "0019-mine.md"])
    pulls = {1: [added("0019-mine.md")], 2: [added("0020-x.md")], 3: [("modified", "docs/decisions/0019-mine.md")]}
    proc = run_with_prs(tmp_path, api(pulls))
    assert proc.returncode == 0, proc.stderr


def test_falls_back_to_main_only_when_open_prs_cannot_be_read(tmp_path: Path, api: Callable[..., str]) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    proc = run_with_prs(tmp_path, api({}, fail=True))
    assert proc.returncode == 0, proc.stderr
    assert "main だけ" in proc.stdout


def test_falls_back_to_main_only_without_a_token(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
    cmd = [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--pr", "1"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, env={**env, "GITHUB_REPOSITORY": "o/r"})
    assert proc.returncode == 0, proc.stderr
    assert "main だけ" in proc.stdout


def test_still_fails_on_main_problems_when_open_prs_cannot_be_read(tmp_path: Path, api: Callable[..., str]) -> None:
    make_decisions(tmp_path, ["0017-x.md", "0017-y.md"])
    proc = run_with_prs(tmp_path, api({}, fail=True))
    assert proc.returncode == 1


def test_sends_nothing_to_a_refused_endpoint_and_judges_main_only(tmp_path: Path) -> None:
    make_decisions(tmp_path, ["0001-a.md"])
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with serve_handler(Handler, host="127.0.0.2") as port:  # loopback 帯だが、許すのは 127.0.0.1 と localhost だけ
        proc = run_with_prs(tmp_path, f"http://127.0.0.2:{port}")

    assert seen == []
    assert proc.returncode == 0, proc.stderr
    assert "main だけ" in proc.stdout
