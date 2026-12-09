"""list_sessions を引く手順は runbook 手順 1 が正本。言い直しの 6 か所は参照の 1 行に留め、実測表 10 番は今の値を載せる。

#131（調査 #122 の切り出し）。見る面は文書の公開面: 6 か所の本文と runbook の表 10 番。
"""

from __future__ import annotations

import re

from conftest import REPO_ROOT

PLUGIN = REPO_ROOT / "plugins" / "dev-workflow"
RUNBOOK = PLUGIN / "skills" / "review-dialogue" / "runbook.md"
RESTATING_SITES = [
    PLUGIN / "skills" / "create-ccw-session" / "SKILL.md",
    PLUGIN / "skills" / "create-ccw-session" / "child-review-dispatch.md",
    PLUGIN / "skills" / "create-ccw-session" / "after-dispatch.md",
    PLUGIN / "skills" / "retro-closeout" / "SKILL.md",
    PLUGIN / "skills" / "session-closeout" / "SKILL.md",
    PLUGIN / "hooks" / "impl" / "pr-review-dispatch.sh",
]
# runbook にだけ置く、予備の手順と pull の呼び方の言い回し。
RESTATED_PHRASES = ["pull --tool list_sessions", "予備", "抜いてよい", "書き写せない"]


def _row_10() -> str:
    rows = [ln for ln in RUNBOOK.read_text(encoding="utf-8").splitlines() if re.match(r"\|\s*10\s*\|", ln)]
    assert len(rows) == 1
    return rows[0]


def test_restating_sites_do_not_copy_the_pull_procedure_or_fallbacks() -> None:
    offenders = [
        f"{path.relative_to(REPO_ROOT)}: {phrase}"
        for path in RESTATING_SITES
        for phrase in RESTATED_PHRASES
        if phrase in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_every_restating_site_still_points_at_runbook_step_1() -> None:
    missing = [
        str(path.relative_to(REPO_ROOT))
        for path in RESTATING_SITES
        if "runbook" not in path.read_text(encoding="utf-8")
    ]
    assert missing == []


def test_measurement_row_10_reports_todays_list_sessions_shape() -> None:
    row = _row_10()
    assert "2.7KB" not in row
    assert "76 行" in row  # limit=100 でも 100 行は返らない
    assert "has_more" in row
    assert "session_context" in row and "無い" in row
