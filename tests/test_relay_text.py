"""中継の冒頭コメントが、実在するものと食い違わないこと（#432）。

生成器 `scripts/relays/gen.py` を `--root` へ実行し、出力の文面を実在するもの（`session_closeout/__main__.py` の
サブコマンド、`hooks/impl/` の本体）と突き合わせる。サブコマンドや hook を足して文面を直し忘れると、ここで落ちる。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import HOOKS, REPO_ROOT, SCRIPTS

GEN = REPO_ROOT / "scripts" / "relays" / "gen.py"
USAGE = re.compile(r"^# 使い方: .*?\[([a-z|-]+)\]", re.MULTILINE)
HOOK_COUNT = re.compile(r"^# (\d+) 本（([^）]+)）", re.MULTILINE)


def generate(out: Path) -> None:
    result = subprocess.run([sys.executable, "-I", str(GEN), "--root", str(out)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def real_subcommands() -> set[str]:
    """`session_closeout/__main__.py` が先頭の語で振り分ける、サブコマンドの実在の一覧。"""
    main = (SCRIPTS / "session_closeout" / "__main__.py").read_text()
    return set(re.findall(r'args_in\[:1\] == \["([a-z-]+)"\]', main))


def usage_words(text: str) -> set[str]:
    match = USAGE.search(text)
    assert match, "使い方の行に [サブコマンド|...] が無い"
    return set(match.group(1).split("|"))


def test_the_subcommand_list_is_read_from_the_real_dispatch() -> None:
    # 読み取りの前提。振り分けの書き方が変わって 0 件になると、下のテストが素通りする。
    assert len(real_subcommands()) >= 10


@pytest.mark.parametrize("rel", ["plugins/dev-workflow/templates/session_closeout.sh", "scripts/ci/session_closeout.sh"])
def test_relay_usage_line_names_every_subcommand(tmp_path: Path, rel: str) -> None:
    generate(tmp_path)
    assert usage_words((tmp_path / rel).read_text()) == real_subcommands()


def test_plugin_script_usage_line_names_every_subcommand() -> None:
    assert usage_words((SCRIPTS / "session_closeout.sh").read_text()) == real_subcommands()


@pytest.mark.parametrize("name", sorted(p.name for p in (HOOKS / "impl").glob("*.sh")))
def test_hook_relay_counts_and_names_every_hook(tmp_path: Path, name: str) -> None:
    generate(tmp_path)
    bodies = sorted(p.stem for p in (HOOKS / "impl").glob("*.sh"))
    match = HOOK_COUNT.search((tmp_path / "plugins" / "dev-workflow" / "hooks" / name).read_text())
    assert match, "hook の中継に「N 本（名前 / …）」の行が無い"
    assert int(match.group(1)) == len(bodies)
    assert sorted(match.group(2).split(" / ")) == bodies
