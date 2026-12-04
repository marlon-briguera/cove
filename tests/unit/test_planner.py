"""Behaviour tests for the dual-harvest determinism gate and drift reconciler."""

import errno
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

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
    assert by_line[20].qnx_only is False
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


def test_covered_but_expected_zero_keeps_qnx_only_flag(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: {3: 1, 5: 1, 9: 1, 11: 1, 13: 1, 15: 1, 24: 1, 26: 1}})

    result = reconcile(observed, observed, _lock({**PASS_HITS, 13: 0}), root)

    (drift,) = [d for d in result.drifts if d.drift_class == "covered-but-expected-zero"]
    assert drift.line == 13
    assert drift.qnx_only is True


def test_every_drift_row_reports_qnx_only_from_scan(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: {9: 1, 13: 1, 20: 1}})
    expected = {9: 1, 11: 0, 13: 0, 15: 1, 20: 0, 999: 1}

    result = reconcile(observed, observed, _lock(expected), root)

    for drift in result.drifts:
        assert drift.qnx_only is (drift.line in {9, 11, 13, 15})


@pytest.mark.parametrize("hostile", ["../outside.c", "/etc/passwd", "src/../../outside.c"])
def test_hostile_harvest_and_lock_paths_are_rejected(tmp_path: Path, hostile: str) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    (tmp_path / "outside.c").write_text(SOURCE)
    observed = _harvest({hostile: {3: 1}})
    lock = Lockfile(
        schema_version=1,
        fixture_sha256="a" * 64,
        files={hostile: FileLock(qnx_only_lines=(), expected={3: 1})},
    )

    with pytest.raises(ValueError):
        reconcile(observed, observed, lock, root)


def test_source_symlink_escaping_root_is_rejected(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    outside = tmp_path / "outside.c"
    outside.write_text(SOURCE)
    (root / "escape.c").symlink_to(outside)
    observed = _harvest({"escape.c": {3: 1}})

    with pytest.raises(ValueError):
        reconcile(observed, observed, _lock({3: 1}, file="escape.c"), root)


def test_new_source_file_absent_from_harvests_and_lock_is_still_scanned(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    _write_source(tmp_path, "src/added.c", NEW_SOURCE)
    observed = _harvest({FILE: PASS_HITS})

    result = reconcile(observed, observed, _lock({**PASS_HITS, 18: 0, 20: 0}), root)

    added = [drift for drift in result.drifts if drift.file == "src/added.c"]
    assert [(drift.drift_class, drift.line) for drift in added] == [
        ("newly-uncovered", 3),
        ("newly-uncovered", 5),
        ("newly-uncovered", 15),
        ("newly-uncovered", 17),
        ("never-hit-qnx-only", 9),
        ("never-hit-qnx-only", 11),
    ]
    assert all(drift.qnx_only is (drift.line in {9, 11}) for drift in added)


def test_source_file_discovery_skips_infrastructure_dirs(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    for skipped in (".git", ".scratch", ".worktrees", "build", "out"):
        _write_source(tmp_path, f"{skipped}/junk.c", NEW_SOURCE)
    observed = _harvest({FILE: PASS_HITS})

    result = reconcile(observed, observed, _lock({**PASS_HITS, 18: 0, 20: 0}), root)

    assert {summary.file for summary in result.files} == {FILE}


def test_explicit_source_files_replace_discovery(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    _write_source(tmp_path, "src/ignored.c", NEW_SOURCE)
    observed = _harvest({FILE: PASS_HITS})

    result = reconcile(
        observed,
        observed,
        _lock({**PASS_HITS, 18: 0, 20: 0}),
        root,
        source_files=["src/hal.c"],
    )

    assert [summary.file for summary in result.files] == [FILE]


def test_permission_error_while_reading_source_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: PASS_HITS})

    def deny(self: Path, *args: object, **kwargs: object) -> str:
        raise PermissionError(errno.EACCES, "denied", str(self))

    monkeypatch.setattr(Path, "read_text", deny)

    with pytest.raises(PermissionError):
        reconcile(observed, observed, _lock(PASS_HITS), root)


def test_io_error_while_reading_source_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: PASS_HITS})

    def fail(self: Path, *args: object, **kwargs: object) -> str:
        raise OSError(errno.EIO, "I/O error", str(self))

    monkeypatch.setattr(Path, "read_text", fail)

    with pytest.raises(OSError) as raised:
        reconcile(observed, observed, _lock(PASS_HITS), root)
    assert raised.value.errno == errno.EIO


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


def test_equivalent_path_spellings_reconcile_on_one_canonical_key(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    run1 = _harvest({FILE: PASS_HITS})
    run2 = _harvest({f"./{FILE}": PASS_HITS})
    lock = _lock({**PASS_HITS, 18: 0, 20: 0}, file=f"./{FILE}")

    result = reconcile(run1, run2, lock, root)

    assert result.verdict == "PASS"
    assert result.drifts == ()
    assert [summary.file for summary in result.files] == [FILE]


def test_duplicate_normalized_keys_in_one_map_are_rejected(tmp_path: Path) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: PASS_HITS, f"./{FILE}": PASS_HITS})

    with pytest.raises(ValueError):
        reconcile(observed, observed, _lock(PASS_HITS), root)


def test_directory_scan_error_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _write_source(tmp_path, FILE, SOURCE)
    observed = _harvest({FILE: PASS_HITS})

    def deny_walk(
        top: str, onerror: Callable[[OSError], object] | None = None, **kwargs: object
    ) -> Iterator[tuple[str, list[str], list[str]]]:
        if onerror is not None:
            onerror(PermissionError(errno.EACCES, "denied", top))
        return iter(())

    walk: Callable[..., Iterator[tuple[str, list[str], list[str]]]] = deny_walk
    monkeypatch.setattr(os, "walk", walk)

    with pytest.raises(PermissionError):
        reconcile(observed, observed, _lock(PASS_HITS), root)


def test_deleted_qnx_only_line_stays_flagged_stale(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    gone = "src/gone.c"
    observed = _harvest({gone: {9: 1}})
    lock = _lock({9: 1}, file=gone, qnx_only=(9,))

    result = reconcile(observed, observed, lock, root)

    (drift,) = result.drifts
    assert drift.drift_class == "stale"
    assert drift.line == 9
    assert drift.qnx_only is True
