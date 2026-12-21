"""`session_closeout.launch`: サブコマンド共通の起動（自分は誰か・どのリポか・handoff の出し方）。

公開関数（`declare_common` / `launch`）を実行して、標準出力・標準エラー・終了コードで固定する。
"""

from __future__ import annotations

import argparse

import pytest

from session_closeout.launch import Env, declare_common, launch
from session_closeout.loop import Handoff, Need, Verdict


class _Results:
    def get(self, need: Need) -> None:
        return None

    def rerun(self, needs: list[Need]) -> str:
        return "rerun"


def _parser(*, repo: bool = True) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    declare_common(ap, repo=repo)
    return ap


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_REMOTE_SESSION_ID", "cse_me")


def test_declares_self_id_repo_and_cursor() -> None:
    args = _parser().parse_args(["--self-id", "session_x", "--repo", "acme/widgets", "--cursor", "u1"])
    assert (args.self_id, args.repo, args.cursor) == ("session_x", "acme/widgets", "u1")


def test_repo_is_not_declared_when_the_subcommand_has_none() -> None:
    with pytest.raises(SystemExit):
        _parser(repo=False).parse_args(["--repo", "acme/widgets"])


def test_self_id_defaults_to_the_environment_variable_with_its_prefix_swapped(capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[Env] = []

    def setup(env: Env):
        seen.append(env)
        return _Results(), lambda r: Verdict("none")

    assert launch(_parser().parse_args(["--repo", "acme/widgets"]), setup) == 0
    assert (seen[0].self_id, seen[0].repo) == ("session_me", "acme/widgets")
    assert capsys.readouterr().out.strip() == "none"


def test_a_missing_self_id_is_handed_to_a_human_only_when_read(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE_SESSION_ID")

    def optional(env: Env):
        assert env.self_id is None
        return _Results(), lambda r: Verdict("none")

    def required(env: Env):
        env.required_self_id
        return _Results(), lambda r: Verdict("none")

    assert launch(_parser().parse_args(["--repo", "acme/widgets"]), optional) == 0
    capsys.readouterr()
    assert launch(_parser().parse_args(["--repo", "acme/widgets"]), required) == 1
    assert "session id" in capsys.readouterr().err


def test_the_self_id_help_can_say_what_it_is_used_for() -> None:
    ap = argparse.ArgumentParser()
    declare_common(ap, self_id_help="除外する自分の session id")
    assert "除外する自分の session id" in ap.format_help()


def test_repo_is_resolved_only_when_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SESSION_CLOSEOUT_REPO_ROOT", "/nonexistent")
    seen: list[Env] = []

    def setup(env: Env):
        seen.append(env)
        return _Results(), lambda r: Verdict("none")

    assert launch(_parser(repo=False).parse_args([]), setup) == 0
    with pytest.raises(ValueError, match="--repo"):
        seen[0].repo


@pytest.mark.parametrize("error", [ValueError("bad input"), Handoff("bad input"), OSError("bad input")])
def test_a_setup_failure_is_printed_to_stderr_with_exit_code_1(error: Exception, capsys: pytest.CaptureFixture[str]) -> None:
    def setup(env: Env):
        raise error

    assert launch(_parser().parse_args(["--repo", "acme/widgets"]), setup, note="。続けない") == 1
    cap = capsys.readouterr()
    assert cap.err.strip() == "bad input。続けない"
    assert cap.out == ""


@pytest.mark.parametrize("error", [ValueError("bad input"), Handoff("bad input"), OSError("bad input"), KeyError("bad input")])
@pytest.mark.parametrize("stage", ["setup", "solve"])
def test_a_failure_in_any_stage_is_handed_over_with_the_same_note(stage: str, error: Exception, capsys: pytest.CaptureFixture[str]) -> None:
    def raise_error() -> None:
        raise error

    def setup(env: Env):
        if stage == "setup":
            raise_error()
        return _Results(), lambda r: raise_error()

    assert launch(_parser().parse_args(["--repo", "acme/widgets"]), setup, note="。続けない") == 1
    assert capsys.readouterr().err.splitlines()[0].endswith("。続けない")
