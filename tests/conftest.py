"""共有テストの定数と補助。ネットワークにも GitHub にも触れない。"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

# hook を `os.environ` を引き継いで走らせるテストが、本物の `claude plugin update` を起動しないようにする（#556）。
# 外の環境の値は使わず上書きする。更新の動きを確かめるテストは、env を一から組んで偽の claude を置く。
os.environ["DEV_WORKFLOW_SKIP_PLUGIN_UPDATE"] = "1"

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "lib"
PLUGIN = REPO_ROOT / "plugins" / "dev-workflow"
SCRIPTS = PLUGIN / "scripts"
HOOKS = PLUGIN / "hooks"
TEMPLATES = PLUGIN / "templates"


def registered_command(name: str) -> str:
    """hooks.json に書く、hook の中継を起動する command。パスは空白で分割されないように引用符で囲む。"""
    return f'"${{CLAUDE_PLUGIN_ROOT}}/hooks/{name}.sh"'


# origin（remote の URL）から owner/repo を読む規則の入力表。規則は 2 か所にある:
# bash の `ready_wait_merge.sh`（sed）と Python の `session_closeout.bundles.repo_from_remote_url`。
# 両側のテストがこの表を使うので、片方だけ形を足す・ずれる、ができない。
REMOTE_URL_FORMS = (
    "https://github.com/acme/widgets",
    "https://github.com/acme/widgets.git",
    "https://github.com/acme/widgets/",
    "https://github.com/acme//widgets",
    "https://x-access-token:abc@github.com/acme/widgets.git",
    "ssh://git@github.com/acme/widgets.git",
    "git@github.com:acme/widgets.git",
    "http://local_proxy@127.0.0.1:34567/git/acme/widgets",
)
# owner/repo の 2 要素が取れない形。Python は ValueError、bash は config-error で止まる。
UNREADABLE_REMOTE_URLS = ("widgets-only", "/widgets-only/")


# コマンドを包む形（`{}` に呼び出しが入る）。`shell_calls` で読む検出のテストが、この表を共有する。
# どの検出でも読む包み方はここへ足す。push に固有の形は、test_guard_ready_push_hook.py の表へ足す。
SHELL_WRAPPINGS = (
    pytest.param("{}", id="bare"),
    pytest.param("cd . && {}", id="cd"),
    pytest.param("if true; then {}; fi", id="if"),
    pytest.param("for i in 1; do {}; done", id="for"),
    pytest.param("{{ {}; }}", id="brace-group"),
    pytest.param("! {}", id="bang"),
    pytest.param("timeout 30 {}", id="timeout"),
    pytest.param("env A=1 {}", id="env"),
    pytest.param("# don't\n{}", id="after-comment-with-quote"),
    pytest.param("echo $((1<<N))\n{}", id="after-shift"),
    pytest.param('echo "a\nb"\n{}', id="after-multiline-quote"),
    pytest.param('url="$({})"', id="quoted-substitution"),
)


# `\n` のほかに `str.splitlines()` が割る文字のうち、JSON の文字列がエスケープせずに含められるもの（#525）。
UNESCAPED_BREAKS = ["\u2028", "\u2029", "\u0085"]


# 利用側（`agent_doc.sh`・`agent_doc.py`・`check_agent_headings.py`）が `runbook_section.lines` の規則でフェンスを読むことを確かめる代表。
# 開き・閉じの組の細部は test_runbook_section.py が持つ。
# 閉じる組: 開きと閉じの後ろの行はフェンスの外に戻る。
CLOSING_FENCES = (pytest.param("   ~~~", "   ~~~~~", id="tilde-indent-3-close-longer"),)
# 閉じない・開かない組: (開き, 閉じのつもりの行, その後ろの行がフェンスの中に隠れるか)。
NON_CLOSING_FENCES = (
    pytest.param("```", "~~~", True, id="other-char-does-not-close"),
    pytest.param("````", "```", True, id="shorter-does-not-close"),
    pytest.param("    ```", "    ```", False, id="indent-4-is-not-a-fence"),
)


# check_all.sh が読む環境変数。ここに足せば、check_all.sh を流すテストの env から全部外れる。
CHECK_ALL_ENV_VARS = ("CHECK_HISTORY_BASE", "CHECK_DIFF_BASE", "CHECK_PR_NUMBER", "CHECK_GITHUB_TOKEN", "GITHUB_TOKEN")


def check_all_env(bin_dir: Path) -> dict[str, str]:
    """偽ツールの置き場を PATH の先頭に置き、check_all.sh が読む変数を外した環境。"""
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    for name in CHECK_ALL_ENV_VARS:
        env.pop(name, None)
    return env


# 再実行の打ち方を誤ったときの `次:` 行（文言の正本の写し。テストはこの 1 か所だけに持つ）
REDO = "次: 呼び方の誤り（人へは渡さない）。`rerun` の語と `--cursor` を外し、最初の実行と同じ引数をすべて付けて実行し直す"


# 初回の実行で対象の指定が足りないときの `次:` 行（REDO と同じく、文言の正本の写し）
ADD_TARGET = "次: 人へは渡さない。issue のある PR なら `--issue <番号>`（`counterpart` では `--pr` と置き換える。head が `claude/issue-<番号>` でなければ `--head <PR の head ブランチ>` も足す）、issue の無い PR なら `--head <PR の head ブランチ>` を足して、同じコマンドを実行し直す"


def next_steps(err: str) -> list[str]:
    """`session_closeout` が標準エラーに出す `次:` 行。"""
    return [line for line in err.splitlines() if line.startswith("次:")]


def unmarked(lines: list[str]) -> list[str]:
    """`rerun` 行の値から、初回の引数の指紋を落とした出力。起点と `call` 行だけを固定するテストが使う。"""
    return [re.sub(r"^(rerun --cursor [^:]+):[0-9a-f]+$", r"\1", line) for line in lines]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    # jq が無い環境で黙って緑にしない: 全件 skip ではなく明示的に失敗させる。
    if shutil.which("jq") is None:
        raise pytest.UsageError("jq が必要です（スクリプトも hook も jq に依存する）")


@pytest.fixture
def record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """起点になる 1 行だけを持つ、このセッションの記録（`session_closeout` が MCP の結果を読む先）。"""
    from transcript_fixture import write_transcript

    write_transcript(tmp_path, monkeypatch, [{"type": "user", "uuid": "start", "message": {"content": "begin"}}])


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """CI で止めるジョブだけを設定に持つ、コミット済みの偽の利用側リポジトリ（ready_wait_merge.sh のテスト用）。"""
    from fake_github import GATE_DOC
    from gitrepo import commit, git

    path = tmp_path / "repo"
    (path / "docs" / "agents").mkdir(parents=True)
    git(tmp_path, "init", "-q", str(path))
    git(path, "remote", "add", "origin", "https://github.com/acme/widgets.git")
    (path / "docs" / "agents" / "pr-merge-gate.md").write_text(GATE_DOC, encoding="utf-8")
    commit(path, "gate doc")
    return path


def make_doc(root: Path, name: str, body: str) -> None:
    """利用側リポ `root` の `docs/agents/<name>` を書く。"""
    path = root / "docs" / "agents" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def settings_allow_rules() -> list[str]:
    """リポの `.claude/settings.json` の `permissions.allow`。"""
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return settings["permissions"]["allow"]
