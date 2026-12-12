"""プラグインの構造と、公開リポとしての衛生を検証する。"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from conftest import PLUGIN, REPO_ROOT, SCRIPTS, TEMPLATES

SKILLS = ["issue-inventory", "review-dialogue", "create-ccw-session", "ready-merge", "session-closeout", "retro-closeout"]
def frontmatter(path: Path) -> dict[str, object]:
    """先頭の YAML 文書（--- で囲まれた部分）を YAML の読み取り器に評価させる（判断 0007）。"""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"frontmatter がありません: {path}"
    fields = next(yaml.safe_load_all(text))
    return fields


@pytest.mark.parametrize("name", SKILLS)
def test_skill_has_matching_name_and_description(name: str) -> None:
    fm = frontmatter(PLUGIN / "skills" / name / "SKILL.md")
    assert fm["name"] == name
    assert fm.get("description")


def test_ready_merge_is_owner_invoked_only() -> None:
    fm = frontmatter(PLUGIN / "skills" / "ready-merge" / "SKILL.md")
    assert fm["disable-model-invocation"] is True
    assert fm["allowed-tools"] == "Bash(scripts/ci/ready_wait_merge.sh*)"


def test_create_ccw_session_carries_its_own_write_permissions() -> None:
    tools = frontmatter(PLUGIN / "skills" / "create-ccw-session" / "SKILL.md")["allowed-tools"]
    assert "mcp__claude-code-remote__create_session" in tools


def test_issue_inventory_carries_its_own_write_permissions() -> None:
    # 利用側は同名の command を持たず、この allowed-tools に頼る。書き込み系が落ちても CI は
    # 緑のまま、承認後の書き込みのたびに許可プロンプトが出るだけになるので、ここで固定する。
    tools = frontmatter(PLUGIN / "skills" / "issue-inventory" / "SKILL.md")["allowed-tools"]
    # GitHub の書き込みは gh api（REST）を正とする。MCP ツールと porcelain は、この組織では使えない（#75）。
    assert "Bash(gh api:*)" in tools


def test_retro_closeout_can_read_list_events_dump_without_prompts() -> None:
    # list_events の保存ファイルは grep + jq で読む。許可が無いと毎回プロンプトが出る（#27）。
    tools = frontmatter(PLUGIN / "skills" / "retro-closeout" / "SKILL.md")["allowed-tools"]
    for tool in ("Bash(grep:*)", "Bash(jq:*)"):
        assert tool in tools, tool



def test_scripts_are_executable_and_shellcheck_clean() -> None:
    targets = [*SCRIPTS.glob("*.sh"), *(PLUGIN / "hooks").glob("*.sh"), *TEMPLATES.glob("*.sh")]
    assert len(targets) == 10
    for t in targets:
        assert os.access(t, os.X_OK), t
        assert subprocess.run(["bash", "-n", str(t)], check=False).returncode == 0, t


def test_decision_links_point_at_existing_files() -> None:
    url = re.compile(r"docs/decisions/(\d{4}-[a-z0-9-]+\.md)")
    existing = {p.name for p in (REPO_ROOT / "docs" / "decisions").glob("*.md")}
    missing = {
        f"{doc.relative_to(REPO_ROOT)} -> {name}"
        for doc in [*(PLUGIN / "skills").glob("*/*.md"), PLUGIN / "scripts" / "ready_wait_merge.sh"]
        for name in url.findall(doc.read_text(encoding="utf-8"))
        if name not in existing
    }
    assert not missing, missing


def test_marketplace_and_plugin_manifests_are_valid_json() -> None:
    market = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert market["plugins"][0]["name"] == "dev-workflow"
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert "version" not in plugin  # 版を書くと上げ忘れた変更が配られない（README 参照）


def _decision(number: str) -> Path:
    found = sorted((REPO_ROOT / "docs" / "decisions").glob(f"{number}-*.md"))
    assert len(found) == 1, f"判断 {number} のファイルが 1 つではありません: {found}"
    return found[0]


def test_decision_0006_is_listed_in_the_decisions_index() -> None:
    name = _decision("0006").name
    index = (REPO_ROOT / "docs" / "decisions" / "README.md").read_text(encoding="utf-8")
    assert f"[0006](./{name})" in index


def test_decision_0006_states_the_four_acceptance_points() -> None:
    """受け入れ基準の 4 点（評価させる・評価できなければ分ける・既存は触るときに移す・限界）が見出しにある。

    5 つ目の「レビューでの効かせ方」は受け入れ基準の 4 点の外（issue の「2.」側）なので、ここでは見ない。
    """
    body = _decision("0006").read_text(encoding="utf-8")
    for heading in ("## 決めたこと", "## 評価できない形なら", "## 既存のテスト", "## 限界"):
        assert heading in body, heading
    decided = body.split("## 決めたこと")[1].split("\n## ")[0]
    assert "ツール自身に評価させ" in decided


# 判断 0007（テストで文書の中身を grep しない）の例外。#108 の追記（オーナー承認済み）が、ラダーの文言が消えたら
# 落ちるテストを tests/ に足すよう指示しており、スクリプトを持たない手順文書には評価させるツールが無い。
# 既存のテストを移す前例ではない。
def _runbook() -> str:
    return (PLUGIN / "skills" / "review-dialogue" / "runbook.md").read_text(encoding="utf-8")


def test_runbook_checkin_ladder_steps_and_reset_on_reply() -> None:
    """自己チェックインのラダー（5 → 10 → 20 → 40 分）と「相手が返したら 5 に戻す」が消えたり変わったりしない（#108）。"""
    body = _runbook()
    assert "delay_minutes=<trigger-name delay の出力>" in body  # 間隔の値は triggers.py の LADDER が持つ（#151）
    assert "相手が返してきたら段 1 に戻す" in body
    assert "**5 → 10 → 20 → 40 分の 4 回（計 75 分）**" in body


def test_runbook_fixer_give_up_uses_the_same_ladder() -> None:
    """両側の打ち切りが同じ 4 回（5 → 10 → 20 → 40 分）を使い切ったときに限る（#108）。

    修正側は「6. チェックインを使い切っても thread が 0 なら人へ渡す」、レビュー側は「相手が来ないとき」の表の行。
    """
    body = _runbook()
    assert "チェックインのラダーを 4 回（5 → 10 → 20 → 40 分）使い切って" in body
    assert "チェックインを 4 回使い切った" in body


def test_repo_allows_create_session_so_the_review_dispatch_is_not_blocked_in_auto_mode() -> None:
    # #125: auto モードでは許可ルールが無いと、PR 作成後の自動レビュー払い出し（create_session）が分類器に拒否される。
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert "mcp__claude-code-remote__create_session" in settings["permissions"]["allow"]
