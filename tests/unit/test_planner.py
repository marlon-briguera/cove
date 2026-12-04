"""Behaviour tests for the dual-harvest determinism gate and drift reconciler."""

from pathlib import Path

from cove.models import DivergenceItem, FileLock, Harvest, Lockfile
from cove.planner import reconcile

FILE = "src/hal.c"

SOURCE = """\
#include <stdio.h>

int common(void)
{
    return 1;
}

#ifdef __QNX__
int qnx_hit(void)
{
    return 2;
}
int qnx_miss(void)
{
    return 3;
}
#else
int host_only(void)
{
    return 4;
}
#endif

int main(void)
{
    return common();
}
"""

NEW_SOURCE = """\
#include <stdio.h>

int added_common(void)
{
    return 1;
}

#ifdef __QNX__
int added_qnx(void)
{
    return 2;
}
#endif

int added_main(void)
{
    return added_common();
}
"""

PASS_HITS = {3: 1, 5: 1, 9: 1, 11: 1, 13: 1, 15: 1, 24: 1, 26: 1}


def _write_source(tmp_path: Path, name: str, text: str) -> Path:
    root = tmp_path / "root"
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return root


def _harvest(lines: dict[str, dict[int, int]]) -> Harvest:
    return Harvest(mode="demo", fixture_sha256="a" * 64, lines=lines)


def _lock(
    expected: dict[int, int],
    *,
    file: str = FILE,
    qnx_only: tuple[int, ...] = (9, 11, 13, 15),
) -> Lockfile:
    return Lockfile(
        schema_version=1,
        fixture_sha256="a" * 64,
        files={file: FileLock(qnx_only_lines=qnx_only, expected=expected)},
    )


def test_matching_harvests_pass(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: PASS_HITS})
    expected = {**PASS_HITS, 18: 0, 20: 0}

    result = reconcile(observed, observed, _lock(expected), root, demo_mode=True)

    assert result.verdict == "PASS"
    assert result.exit_code == 0
    assert result.demo_mode is True
    assert result.drifts == ()
    assert result.divergences == ()
    assert result.run1_total_hits == result.run2_total_hits == 8


def test_divergent_harvests_are_unstable_and_block_drift_diff(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    run1 = _harvest({FILE: PASS_HITS})
    run2 = _harvest({FILE: {**PASS_HITS, 13: 2}, "src/new.c": {7: 3}})

    result = reconcile(run1, run2, _lock({13: 1}), root)

    assert result.verdict == "UNSTABLE"
    assert result.exit_code == 1
    assert result.drifts == ()
    assert result.divergences == (
        DivergenceItem(file=FILE, line=13, run1=1, run2=2),
        DivergenceItem(file="src/new.c", line=7, run1=0, run2=3),
    )


def test_reconcile_detects_all_four_drift_classes(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: {3: 1, 9: 1, 13: 1, 15: 1, 20: 1, 24: 1, 26: 1}})
    expected = {
        3: 1,
        5: 1,
        9: 1,
        11: 0,
        13: 1,
        15: 1,
        18: 0,
        20: 0,
        24: 1,
        26: 1,
        999: 1,
    }

    result = reconcile(observed, observed, _lock(expected), root)

    assert result.verdict == "DRIFT"
    assert result.exit_code == 1
    assert [(drift.drift_class, drift.line) for drift in result.drifts] == [
        ("newly-uncovered", 5),
        ("covered-but-expected-zero", 20),
        ("stale", 999),
        ("never-hit-qnx-only", 11),
    ]

    by_line = {drift.line: drift for drift in result.drifts}
    assert by_line[5].expected == 1 and by_line[5].observed == 0
    assert by_line[5].source_text == "    return 1;"
    assert by_line[5].qnx_only is False
    assert by_line[11].qnx_only is True
    assert by_line[20].expected == 0 and by_line[20].observed == 1
    assert by_line[999].expected == 1 and by_line[999].observed is None
    assert by_line[999].source_text == ""


def test_zero_hit_qnx_only_line_has_precedence_over_newly_uncovered(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: {9: 1, 13: 1, 15: 1}})

    result = reconcile(observed, observed, _lock({9: 1, 11: 2, 13: 1, 15: 1}), root)

    assert [drift.drift_class for drift in result.drifts] == ["never-hit-qnx-only"]
    assert result.drifts[0].line == 11
    assert result.drifts[0].expected == 2
    assert result.drifts[0].observed == 0


def test_new_file_without_lock_entry_splits_zero_hit_lines(tmp_path: Path) -> None:
    root = _write_source(tmp_path, "src/new.c", NEW_SOURCE)
    observed = _harvest({"src/new.c": {3: 1, 9: 1, 15: 1, 17: 1}})
    lock = Lockfile(schema_version=1, fixture_sha256="a" * 64, files={})

    result = reconcile(observed, observed, lock, root)

    assert [(drift.drift_class, drift.line, drift.qnx_only) for drift in result.drifts] == [
        ("newly-uncovered", 5, False),
        ("never-hit-qnx-only", 11, True),
    ]
    assert all(drift.drift_class != "stale" for drift in result.drifts)


def test_file_summary_and_qnx_only_counts_are_exact(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: {3: 1, 9: 1, 13: 1, 15: 1, 20: 1, 24: 1, 26: 1}})
    expected = {3: 1, 5: 1, 9: 1, 11: 0, 13: 1, 15: 1, 18: 0, 20: 0, 24: 1, 26: 1, 999: 1}

    result = reconcile(observed, observed, _lock(expected), root)

    summary = result.files[0]
    assert summary.file == FILE
    assert summary.total_lines == 10
    assert summary.covered_lines == 7
    assert summary.qnx_only_hit == 3
    assert summary.qnx_only_total == 4
    assert summary.drift_count == 4
    assert result.qnx_only_hit == 3
    assert result.qnx_only_total == 4
    assert result.qnx_only_lock_hit == 3


def test_file_filter_limits_drifts_and_totals(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    root = _write_source(tmp_path, "src/other.c", SOURCE)
    observed = _harvest({FILE: {3: 1, 9: 1, 13: 1, 15: 1}, "src/other.c": {5: 9}})
    lock = _lock({3: 1, 9: 1, 11: 1, 13: 1, 15: 1})
    lock = Lockfile(
        schema_version=1,
        fixture_sha256="a" * 64,
        files={
            **lock.files,
            "src/other.c": FileLock(
                qnx_only_lines=(9, 11, 13, 15), expected={3: 1, 5: 0, 9: 1, 11: 1}
            ),
        },
    )

    result = reconcile(observed, observed, lock, root, file_filter="src/other.c")

    assert {drift.file for drift in result.drifts} == {"src/other.c"}
    assert [summary.file for summary in result.files] == ["src/other.c"]
    # Run/QNX totals describe the whole harvest; the filter narrows the plan view.
    assert result.run1_total_hits == 13
    assert result.qnx_only_total == 8
