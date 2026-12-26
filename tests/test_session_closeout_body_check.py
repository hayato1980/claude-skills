"""`session_closeout body-check`: PR 本文の識別子・数値が差分と合っているか、head の issue を閉じるキーワードがあるか。偽の GitHub port（PR の本文と head）と一時 git リポ（差分）に向けて CLI を呼び、終了コードと警告行だけを見る。"""

from __future__ import annotations

from pathlib import Path

import pytest
from gitrepo import commit, git, write
from stub_github import StubGitHub, pull_of

from session_closeout.__main__ import main
from session_closeout.judge import PullRequest

REPO = "acme/widgets"
PR = 7


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """main に 1 コミットあり、`feature` ブランチを checkout した一時リポ。差分は各テストが足す。"""
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "README.md").write_text("# base\n", encoding="utf-8")
    commit(repo, "base")
    git(repo, "switch", "-q", "-c", "feature")
    return repo


def _change(repo: Path, files: dict[str, str | bytes]) -> None:
    for rel, content in files.items():
        if isinstance(content, bytes):
            (repo / rel).write_bytes(content)
        else:
            write(repo, rel, content)
    commit(repo, "change")


def _check(repo: Path, body: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], base: str = "main", head: str = "feature") -> tuple[int, str]:
    """(終了コード, 標準出力)。差分の基準は既定で `main`。"""
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(repo))
    code = main(["body-check", "--pr", str(PR), "--repo", REPO, "--base", base], github=StubGitHub(pull=lambda number: pull_of(number, head=head, body=body)))
    return code, capsys.readouterr().out


def _missing(name: str) -> str:
    return f"本文の `{name}` が差分に無い\n"


def test_warns_about_an_identifier_in_the_body_that_the_diff_does_not_contain(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n"})

    code, out = _check(work, "`count_open_threads` を足した。`other_module.py` も触った。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("other_module.py"))


def test_warns_about_a_bare_name_that_survives_only_inside_a_longer_name(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n"})

    code, out = _check(work, "`count_open_threads`（`count`）を足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("count"))


def test_qualified_name_is_found_when_the_diff_holds_its_parts_separately(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"env.py": "class Env:\n    def required_self_id(self):\n        return 1\n"})

    code, out = _check(work, "`Env.required_self_id()` を足した。`Env.gone_method` は消した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("Env.gone_method"))


def _seed_main(repo: Path, files: dict[str, str | bytes]) -> None:
    """main（差分の基準）に files を足して、`feature` をそこへ進める。"""
    git(repo, "switch", "-q", "main")
    _change(repo, files)
    git(repo, "switch", "-q", "feature")
    git(repo, "merge", "-q", "--ff-only", "main")


def test_passes_when_the_body_names_things_the_pull_request_left_untouched(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"scripts/check_all.sh": "#!/bin/sh\n", "tests/test_old.py": "class Env:\n    def test_stays_green(self):\n        pass\n"})
    _change(work, {"app.py": "x = 1\n"})
    body = "`scripts/check_all.sh` を流し、`tests/test_old.py` の `Env.test_stays_green()` は未変更で通る。`check_all.sh` も `tests/` も触っていない。"

    assert _check(work, body, monkeypatch, capsys) == (0, "")


def test_directory_name_with_a_trailing_slash_matches_the_files_under_it_in_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"gone/old.md": "old\n"})
    git(work, "rm", "-q", "-r", "gone")
    _change(work, {"foo/bar/x.md": "x\n"})

    code, out = _check(work, "`foo/bar/` を足し、`gone/` を消した。`bar/baz/` も足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("bar/baz/"))


def test_warns_about_a_name_the_pull_request_added_and_then_renamed_even_though_head_has_it_elsewhere(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"util.py": "count = 0\n"})  # 旧名と同じ語が、PR が触らないファイルに在る
    _change(work, {"app.py": "def count():\n    return 0\n"})
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n"})

    code, out = _check(work, "`count` を足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("count"))


def test_warns_about_a_renamed_method_written_with_its_unchanged_class(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    head = "class Env:\n" + "".join(f"    a{i} = {i}\n" for i in range(10))  # 追加の位置から `class Env` の行を離す
    _seed_main(work, {"environment.py": head, "util.py": "def count():\n    return 0\n"})
    _change(work, {"environment.py": head + "\n    def count(self):\n        return 0\n"})
    _change(work, {"environment.py": head + "\n    def count_open(self):\n        return 0\n"})

    code, out = _check(work, "`Env.count` を足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("Env.count"))


def test_warns_about_a_renamed_test_written_as_class_and_test_name(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_env.py": "class TestEnv:\n    def test_reads_id(self):\n        pass\n"})
    _change(work, {"tests/test_env.py": "class TestEnv:\n    def test_reads_self_id(self):\n        pass\n"})

    code, out = _check(work, "`TestEnv::test_reads_id` を足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("TestEnv::test_reads_id"))


def test_passes_when_the_body_writes_current_tests_as_class_and_test_name(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"tests/test_old.py": "class TestOld:\n    def test_stays_green(self):\n        pass\n"})
    _change(work, {"tests/test_env.py": "class TestEnv:\n    def test_reads_self_id(self):\n        pass\n"})
    body = "`TestEnv::test_reads_self_id` を足した。`TestOld::test_stays_green()` と `tests/test_old.py::TestOld::test_stays_green` は未変更で通る。"

    assert _check(work, body, monkeypatch, capsys) == (0, "")


def test_passes_when_an_untouched_name_was_only_mentioned_in_a_line_a_later_commit_removed(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"gate.py": "def gate():\n    return 0\n", "scripts/check_all.sh": "#!/bin/sh\n"})
    _change(work, {"app.py": "# gate を参照。check_all.sh で確かめる\nx = 1\n"})
    _change(work, {"app.py": "x = 1\n"})

    assert _check(work, "`gate` は無変更。`check_all.sh` を流した。", monkeypatch, capsys) == (0, "")


@pytest.mark.parametrize(
    ("path", "definition"),
    [("conf.py", "LIMIT = 3"), ("conf.py", "LIMIT: int = 3"), ("run.sh", "LIMIT=3"), ("run.sh", "LIMIT() {"), ("run.sh", "function LIMIT {"), ("app.py", "class LIMIT:"), ("app.js", "export const LIMIT = 3")],
)
def test_warns_about_a_definition_the_pull_request_added_and_then_removed(path: str, definition: str, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"notes.md": "LIMIT の話\n"})
    _change(work, {path: f"{definition}\n"})
    _change(work, {path: "\n"})

    code, out = _check(work, "`LIMIT` を足した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("LIMIT"))


def test_warns_about_a_file_whose_change_was_reverted_within_the_pull_request(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"docs/a.md": "before\n"})
    _change(work, {"docs/a.md": "after\n", "app.py": "x = 1\n"})
    _change(work, {"docs/a.md": "before\n"})

    code, out = _check(work, "`docs/a.md` を直した。", monkeypatch, capsys)

    assert (code, out) == (1, _missing("docs/a.md"))


def test_an_untouched_file_that_is_not_utf8_does_not_stop_the_check(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"legacy.txt": "legacy_name は古い\n".encode("cp932")})
    _change(work, {"app.py": "x = 1\n"})

    assert _check(work, "`legacy_name` は未変更。", monkeypatch, capsys) == (0, "")


def test_passes_when_every_identifier_and_number_matches_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"app.py": "def count_open_threads():\n    return 0\n", "tests/test_app.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"})
    body = "`count_open_threads` を `app.py` に足した。2 ファイル。テストを 2 件追加。`app.py` は 39 文字。\n\n```\n`ghost_name` はコードブロックの中\n```\n"

    assert _check(work, body, monkeypatch, capsys) == (0, "")


def test_base_name_given_by_base_option_is_not_an_identifier_to_check(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git(work, "branch", "origin/develop", "main")
    _change(work, {"a.py": "x = 1\n"})

    assert _check(work, "`origin/develop` との差分を見た。", monkeypatch, capsys, base="origin/develop") == (0, "")


def test_warns_when_the_file_count_in_the_body_differs_from_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n", "b.py": "y = 2\n"})

    code, out = _check(work, "54 ファイルを変えた。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「54 ファイル」が実測（変更 2 ファイル）と違う\n")


def test_a_renamed_file_counts_as_one_file(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    git(work, "switch", "-q", "main")
    (work / "old.txt").write_text("同じ中身の長めのテキスト\n" * 5, encoding="utf-8")
    commit(work, "add old")
    git(work, "switch", "-q", "feature")
    git(work, "merge", "-q", "--ff-only", "main")
    git(work, "mv", "old.txt", "new.txt")
    commit(work, "rename")

    assert _check(work, "1 ファイルを改名した。", monkeypatch, capsys) == (0, "")


def test_character_count_with_thousands_separator_is_read_as_one_number(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"docs/a.md": "あ" * 1233 + "\n"})

    assert _check(work, "`docs/a.md` は 1,234 文字。", monkeypatch, capsys) == (0, "")


def test_warns_when_the_character_count_of_a_file_in_the_body_is_stale(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"doc.md": "あいうえお\n"})  # 6 文字（改行を含む）

    code, out = _check(work, "`doc.md` は 120 文字。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「120 文字」が実測（doc.md は 6 文字）と違う\n")


def test_character_count_is_checked_for_a_file_named_by_its_base_name(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"docs/deep/doc.md": "あいうえお\n"})

    code, out = _check(work, "`doc.md` は 120 文字。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「120 文字」が実測（docs/deep/doc.md は 6 文字）と違う\n")


def test_character_count_before_kara_is_the_old_value_and_is_skipped(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"doc.md": "あいうえお\n"})

    assert _check(work, "`doc.md` を 1500 文字から 6 文字に減らした。", monkeypatch, capsys) == (0, "")


def test_warns_when_the_added_test_count_in_the_body_differs(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_a.py": "def test_a():\n    pass\n"})

    code, out = _check(work, "テストを 5 件追加した。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「テストを 5 件追加」が実測（足したテスト 1 件）と違う\n")


def test_an_untouched_test_right_after_an_added_blank_line_is_not_counted_as_added(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"tests/test_a.py": "x = 1\ndef test_old():\n    pass\n"})
    _change(work, {"tests/test_a.py": "x = 1\n\ndef test_old():\n    pass\n", "tests/test_b.py": "def test_new():\n    pass\n"})

    assert _check(work, "テストを 1 件追加。", monkeypatch, capsys) == (0, "")


def test_added_indented_and_async_tests_are_counted(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_a.py": "class TestA:\n    def test_a(self):\n        pass\n\n    async def test_b(self):\n        pass\n\n\nasync def test_c():\n    pass\n"})

    assert _check(work, "テストを 3 件追加。", monkeypatch, capsys) == (0, "")


def test_test_count_without_the_word_tsuika_next_to_it_is_left_alone(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"tests/test_a.py": "def test_a():\n    pass\n"})

    assert _check(work, "既存のテスト 1047 件が通る。テストを 1 件追加。", monkeypatch, capsys) == (0, "")


def test_warns_when_a_file_the_body_calls_unchanged_is_in_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"tests/test_a.py": "def test_a():\n    pass\n"})
    _change(work, {"tests/test_a.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"})

    code, out = _check(work, "`tests/test_a.py` は無変更。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「無変更」の行が名指す `tests/test_a.py` が差分にある\n")


def test_passes_when_the_files_the_body_calls_unchanged_are_not_in_the_diff(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_main(work, {"tests/test_a.py": "def test_a():\n    pass\n"})
    _change(work, {"app.py": "x = 1\n"})
    body = "`app.py` を足した。\n`tests/test_a.py`（`test_a.py`）は無変更で通る。"

    assert _check(work, body, monkeypatch, capsys) == (0, "")


def test_warns_when_a_file_the_body_calls_unchanged_by_its_old_path_was_moved(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    lines = "".join(f"x{i} = {i}\n" for i in range(10))  # 改名と判定される量の、同じ中身
    _seed_main(work, {"a/x.py": lines})
    git(work, "rm", "-q", "a/x.py")
    _change(work, {"b/x.py": lines + "y = 1\n"})

    code, out = _check(work, "`a/x.py` は無変更。", monkeypatch, capsys)

    assert (code, out) == (1, "本文の「無変更」の行が名指す `a/x.py` が差分にある\n")


def test_exit_code_is_3_when_the_diff_cannot_be_read(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _check(work, "本文", monkeypatch, capsys, base="no-such-ref")

    assert (code, out) == (3, "")


def test_exit_code_is_3_when_the_pull_request_body_cannot_be_read(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def failing(number: int) -> PullRequest:
        raise ValueError(f"PR #{number} を取れない: boom")

    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(work))
    code = main(["body-check", "--pr", str(PR), "--repo", REPO, "--base", "main"], github=StubGitHub(pull=failing))

    assert code == 3
    assert f"PR #{PR} を取れない" in capsys.readouterr().err


def test_reads_the_pull_request_once(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _change(work, {"a.py": "x = 1\n"})
    seen: list[int] = []

    def pull(number: int) -> PullRequest:
        seen.append(number)
        return pull_of(number, body="本文", head="feature")

    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", str(work))
    main(["body-check", "--pr", str(PR), "--repo", REPO, "--base", "main"], github=StubGitHub(pull=pull))

    assert seen == [PR]


NOT_CLOSING = "本文に #511 を閉じるキーワードが無い（head が claude/issue-511。閉じるなら `Closes #511` を書く）\n"


def test_warns_when_the_body_of_an_issue_branch_pr_does_not_close_the_issue(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n"})

    code, out = _check(work, "シームは #511 のコメント。", monkeypatch, capsys, head="claude/issue-511")

    assert (code, out) == (1, NOT_CLOSING)


@pytest.mark.parametrize(
    "keyword",
    ["close", "Closes", "closed", "FIX", "Fixes", "fixed", "resolve", "Resolves", "RESOLVED", "Closes:"],
)
def test_passes_when_the_body_closes_the_issue_with_any_form_of_the_keyword(keyword: str, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n"})

    assert _check(work, f"本文。\n\n{keyword} #511\n", monkeypatch, capsys, head="claude/issue-511") == (0, "")


@pytest.mark.parametrize(
    "body",
    [
        "Closes #5110",
        "Closes #51",
        "discloses #511",
        "`Closes #511` はこれから書く。",
        "```\nCloses #511\n```",
        "Closes other/repo#511",
        "fix `a.py` #511",
    ],
)
def test_warns_when_what_looks_like_a_closing_keyword_does_not_close_the_issue(body: str, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n"})

    code, out = _check(work, body, monkeypatch, capsys, head="claude/issue-511")

    assert code == 1
    assert NOT_CLOSING in out


def test_passes_when_the_keyword_names_the_issue_with_its_own_repository(work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _change(work, {"a.py": "x = 1\n"})

    assert _check(work, f"Fixes {REPO}#511", monkeypatch, capsys, head="claude/issue-511") == (0, "")
