"""Behaviour tests for the disclosed ``?demo=1`` cached fixture bundle."""

from pathlib import Path

from cove.demo import load_demo_harvests
from cove.models import DivergenceItem, load_lockfile, sha256_file
from cove.planner import reconcile

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"

# Verified with `gcc -D__QNX__ --coverage` and `gcov` in `.scratch/`: the real
# census for one stable run. 13 and 49 are declared but never instrumented by
# gcc, so they carry no count; 24 and 32 are instrumented and skipped by the
# fixed inputs; 37 and 39 belong to the never-called hal_spare(). The closing
# brace at 45 is instrumented by gcc but is not executable per the scanner.
STABLE_CENSUS = {
    15: 2, 17: 2, 18: 2, 21: 1, 23: 1, 24: 0, 26: 1, 29: 1, 31: 1, 32: 0,
    34: 1, 37: 0, 39: 0, 42: 1, 44: 1, 47: 1, 51: 1, 52: 1, 55: 1, 56: 1,
    57: 0, 61: 1, 62: 1,
}  # fmt: skip
FLAKY_CENSUS = {**STABLE_CENSUS, 42: 2, 44: 2, 57: 1}


def test_demo_harvests_are_identical_and_match_the_fixture_source() -> None:
    run1, run2 = load_demo_harvests(FIXTURES)

    assert run1.mode == run2.mode == "demo"
    assert run1.lines == run2.lines
    assert run1.fixture_sha256 == run2.fixture_sha256
    assert run1.fixture_sha256 == sha256_file(FIXTURES / "hal_qnx.c")
    assert run1.fixture_sha256 == load_lockfile(FIXTURES / "coverage.lock").fixture_sha256


def test_cached_harvests_equal_real_gcov_counts() -> None:
    run1, run2 = load_demo_harvests(FIXTURES)
    flaky = load_demo_harvests(FIXTURES, unstable=True)[1]

    assert run1.lines == {"fixtures/hal_qnx.c": STABLE_CENSUS}
    assert run2.lines == {"fixtures/hal_qnx.c": STABLE_CENSUS}
    assert flaky.lines == {"fixtures/hal_qnx.c": FLAKY_CENSUS}


def test_demo_bundle_triggers_all_four_drift_classes() -> None:
    run1, run2 = load_demo_harvests(FIXTURES)
    lock = load_lockfile(FIXTURES / "coverage.lock")

    result = reconcile(run1, run2, lock, FIXTURES.parent, demo_mode=True)

    assert result.verdict == "DRIFT"
    assert result.exit_code == 1
    assert result.demo_mode is True
    assert result.run1_total_hits == result.run2_total_hits == 21
    assert [(drift.drift_class, drift.line) for drift in result.drifts] == [
        ("newly-uncovered", 39),
        ("covered-but-expected-zero", 55),
        ("stale", 999),
        ("never-hit-qnx-only", 57),
    ]
    assert result.drifts[-1].qnx_only is True
    assert (result.qnx_only_hit, result.qnx_only_total, result.qnx_only_lock_hit) == (2, 3, 1)
    assert {drift.line: drift.qnx_only for drift in result.drifts} == {
        39: False,
        55: True,
        999: False,
        57: True,
    }
    assert result.files[0].covered_lines == 18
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
        DivergenceItem(file="fixtures/hal_qnx.c", line=42, run1=1, run2=2),
        DivergenceItem(file="fixtures/hal_qnx.c", line=44, run1=1, run2=2),
        DivergenceItem(file="fixtures/hal_qnx.c", line=57, run1=0, run2=1),
    )
    assert result.drifts == ()
    assert result.files == ()
