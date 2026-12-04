"""Behaviour tests for the disclosed ``?demo=1`` cached fixture bundle."""

from pathlib import Path

from cove.demo import load_demo_harvests
from cove.models import DivergenceItem, load_lockfile, sha256_file
from cove.planner import reconcile

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def test_demo_harvests_are_identical_and_match_the_fixture_source() -> None:
    run1, run2 = load_demo_harvests(FIXTURES)

    assert run1.mode == run2.mode == "demo"
    assert run1.lines == run2.lines
    assert run1.fixture_sha256 == run2.fixture_sha256
    assert run1.fixture_sha256 == sha256_file(FIXTURES / "hal_qnx.c")
    assert run1.fixture_sha256 == load_lockfile(FIXTURES / "coverage.lock").fixture_sha256


def test_demo_bundle_triggers_all_four_drift_classes() -> None:
    run1, run2 = load_demo_harvests(FIXTURES)
    lock = load_lockfile(FIXTURES / "coverage.lock")

    result = reconcile(run1, run2, lock, FIXTURES.parent, demo_mode=True)

    assert result.verdict == "DRIFT"
    assert result.exit_code == 1
    assert result.demo_mode is True
    assert result.run1_total_hits == result.run2_total_hits == 23
    assert [(drift.drift_class, drift.line) for drift in result.drifts] == [
        ("newly-uncovered", 39),
        ("covered-but-expected-zero", 55),
        ("stale", 999),
        ("never-hit-qnx-only", 57),
    ]
    assert result.drifts[-1].qnx_only is True
    assert (result.qnx_only_hit, result.qnx_only_total, result.qnx_only_lock_hit) == (2, 3, 1)
    assert result.files[0].covered_lines == 23
    assert result.files[0].total_lines == 25
    assert result.files[0].drift_count == 4


def test_demo_unstable_bundle_blocks_the_drift_diff() -> None:
    run1, run2 = load_demo_harvests(FIXTURES, unstable=True)
    lock = load_lockfile(FIXTURES / "coverage.lock")

    result = reconcile(run1, run2, lock, FIXTURES.parent, demo_mode=True)

    assert run1.lines != run2.lines
    assert result.verdict == "UNSTABLE"
    assert result.exit_code == 1
    assert result.divergences == (
        DivergenceItem(file="fixtures/hal_qnx.c", line=57, run1=0, run2=2),
    )
    assert result.drifts == ()
    assert result.files == ()
