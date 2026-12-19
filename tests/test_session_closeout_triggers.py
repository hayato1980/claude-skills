"""`session_closeout.triggers`: 往復の予約の名前の規則（生成 → 解析の往復、旧形式の受理）。"""

from __future__ import annotations

import sys

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

import pytest

from session_closeout import triggers


def test_ladder_is_5_10_20_40_minutes() -> None:
    assert triggers.LADDER == (5, 10, 20, 40)


def test_poke_name_literal() -> None:
    assert triggers.poke_name(95, "レビュー側") == "[往復] PR #95 → レビュー側"


def test_checkin_name_carries_the_step() -> None:
    assert triggers.checkin_name(95, 2) == "[往復] PR #95 チェックイン 2/4"


def test_generated_names_parse_back() -> None:
    assert triggers.parse_name(triggers.poke_name(95, "修正側")) == triggers.Name(95, "poke", partner_role="修正側")
    assert triggers.parse_name(triggers.checkin_name(95, 3)) == triggers.Name(95, "checkin", step=3)


def test_legacy_checkin_without_step_parses() -> None:
    assert triggers.parse_name("[往復] PR #95 チェックイン") == triggers.Name(95, "checkin", step=None)


@pytest.mark.parametrize("name", ["来週の dispatch", "[往復] PR #x チェックイン", "", "往復 PR #95 チェックイン"])
def test_other_names_do_not_parse(name: str) -> None:
    assert triggers.parse_name(name) is None


def test_is_roundtrip_matches_only_the_same_pr() -> None:
    assert triggers.is_roundtrip(triggers.checkin_name(95, 1), 95)
    assert triggers.is_roundtrip(triggers.poke_name(95, "レビュー側"), 95)
    assert triggers.is_roundtrip("[往復] PR #95 チェックイン", 95)  # 旧形式
    assert not triggers.is_roundtrip(triggers.checkin_name(950, 1), 95)
    assert not triggers.is_roundtrip(triggers.checkin_name(9, 1), 95)
    assert not triggers.is_roundtrip("来週の dispatch", 95)


from session_closeout.__main__ import main


def _cli(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    rc = main(["trigger-name", *argv])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def test_cli_prints_poke_name_only(capsys: pytest.CaptureFixture[str]) -> None:
    assert _cli(capsys, "poke", "--pr", "95", "--partner", "レビュー側")[:2] == (0, "[往復] PR #95 → レビュー側\n")


def test_cli_prints_checkin_name_only(capsys: pytest.CaptureFixture[str]) -> None:
    assert _cli(capsys, "checkin", "--pr", "95", "--step", "2")[:2] == (0, "[往復] PR #95 チェックイン 2/4\n")


@pytest.mark.parametrize("argv", [("checkin", "--pr", "95"), ("checkin", "--pr", "95", "--step", "5"), ("poke", "--pr", "95")])
def test_cli_rejects_missing_or_out_of_range_arguments(capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]) -> None:
    rc, out, err = _cli(capsys, *argv)
    assert (rc, out) == (1, "")
    assert err.strip()


@pytest.mark.parametrize("prev,replied,expected", [
    (None, False, 1),
    ("[往復] PR #95 チェックイン 1/4", False, 2),
    ("[往復] PR #95 チェックイン 3/4", False, 4),
    ("[往復] PR #95 チェックイン 3/4", True, 1),
    ("[往復] PR #95 チェックイン", False, 1),  # 旧形式は位置が分からないので 1 から
])
def test_next_step_follows_the_previous_check_in(prev: str | None, replied: bool, expected: int) -> None:
    assert triggers.next_step(prev, replied=replied) == expected


def test_next_step_after_the_last_step_is_exhausted() -> None:
    with pytest.raises(ValueError):
        triggers.next_step("[往復] PR #95 チェックイン 4/4", replied=False)


def test_cli_checkin_decides_the_step_from_the_previous_name(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, _ = _cli(capsys, "checkin", "--pr", "95", "--prev", "[往復] PR #95 チェックイン 2/4")
    assert (rc, out) == (0, "[往復] PR #95 チェックイン 3/4\n")
    rc, out, _ = _cli(capsys, "checkin", "--pr", "95", "--prev", "[往復] PR #95 チェックイン 2/4", "--replied")
    assert (rc, out) == (0, "[往復] PR #95 チェックイン 1/4\n")


def test_cli_checkin_without_step_or_prev_starts_at_step_1(capsys: pytest.CaptureFixture[str]) -> None:
    assert _cli(capsys, "checkin", "--pr", "95", "--first")[:2] == (0, "[往復] PR #95 チェックイン 1/4\n")


def test_cli_checkin_past_the_last_step_stops_with_exit_1(capsys: pytest.CaptureFixture[str]) -> None:
    rc, out, err = _cli(capsys, "checkin", "--pr", "95", "--prev", "[往復] PR #95 チェックイン 4/4")
    assert (rc, out) == (1, "")
    assert err.strip()


def test_cli_delay_prints_minutes_for_the_step(capsys: pytest.CaptureFixture[str]) -> None:
    assert [_cli(capsys, "delay", "--step", str(k))[:2] for k in (1, 2, 3, 4)] == [(0, "5\n"), (0, "10\n"), (0, "20\n"), (0, "40\n")]


def test_cli_match_tells_whether_a_name_is_this_prs_roundtrip(capsys: pytest.CaptureFixture[str]) -> None:
    assert _cli(capsys, "match", "--pr", "95", "[往復] PR #95 チェックイン 2/4")[:2] == (0, "roundtrip\n")
    assert _cli(capsys, "match", "--pr", "95", "[往復] PR #950 チェックイン 2/4")[:2] == (0, "other\n")
    assert _cli(capsys, "match", "--pr", "95", "[往復] PR #95 チェックイン")[:2] == (0, "roundtrip\n")
