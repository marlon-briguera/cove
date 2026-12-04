"""Dual-harvest determinism gate and four-class drift reconciler."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import TypeVar

from cove.models import (
    DivergenceItem,
    DriftItem,
    FileSummary,
    Harvest,
    Lockfile,
    PlanResult,
)
from cove.scanner import scan_executable_lines, scan_qnx_only_lines

# Target-tree infrastructure (and Cove's own QNX runtime agent) that never holds user fixtures.
_SKIP_DIRS = frozenset({".git", ".scratch", ".worktrees", "build", "out", "qnx_agent"})

# Spec order for the diff table. Precedence is enforced by branch order below,
# so a zero-hit QNX-only line is never also emitted as newly-uncovered.
_DRIFT_ORDER = (
    "newly-uncovered",
    "covered-but-expected-zero",
    "stale",
    "never-hit-qnx-only",
)


def _total(harvest: Harvest) -> int:
    return sum(sum(lines.values()) for lines in harvest.lines.values())


def _divergences(run1: Harvest, run2: Harvest) -> tuple[DivergenceItem, ...]:
    return tuple(
        DivergenceItem(
            file=file,
            line=line,
            run1=run1.lines.get(file, {}).get(line, 0),
            run2=run2.lines.get(file, {}).get(line, 0),
        )
        for file in sorted(run1.lines.keys() | run2.lines.keys())
        for line in sorted(run1.lines.get(file, {}).keys() | run2.lines.get(file, {}).keys())
        if run1.lines.get(file, {}).get(line, 0) != run2.lines.get(file, {}).get(line, 0)
    )


def _source(physical: list[str], line: int) -> str:
    return physical[line - 1] if 0 < line <= len(physical) else ""


def _relative(file: str) -> str:
    """Normalize a harvest/lock key, rejecting absolute paths and ``..`` segments."""
    path = Path(file)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"unsafe source path {file!r}: must be relative and free of '..'")
    return path.as_posix()


_Entry = TypeVar("_Entry")


def _normalize(declared: dict[str, _Entry]) -> dict[str, _Entry]:
    """Key ``declared`` by canonical relative path, rejecting colliding spellings."""
    normalized: dict[str, _Entry] = {}
    for file, value in declared.items():
        key = _relative(file)
        if key in normalized:
            raise ValueError(f"duplicate source path after normalization: {key!r}")
        normalized[key] = value
    return normalized


def _raise(error: OSError) -> None:
    raise error


def _resolve(source_root: Path, file: str) -> Path:
    """Resolve ``file`` inside ``source_root``; ValueError if it escapes."""
    root = source_root.resolve()
    resolved = (root / _relative(file)).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"source path {file!r} escapes source root {str(root)!r}")
    return resolved


def _discover(source_root: Path) -> list[str]:
    """Relative POSIX paths of every ``*.c`` file under ``source_root``, sorted."""
    root = source_root.resolve()
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, onerror=_raise):
        dirnames[:] = sorted(name for name in dirnames if name not in _SKIP_DIRS)
        found.extend(
            (Path(dirpath) / name).relative_to(root).as_posix()
            for name in filenames
            if name.endswith(".c")
        )
    return found


def _read(resolved: Path) -> str | None:
    """Source text, or None only when the file is gone from the target tree."""
    try:
        return resolved.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None


def reconcile(
    run1: Harvest,
    run2: Harvest,
    lock: Lockfile,
    source_root: Path,
    demo_mode: bool = False,
    repro_command: str = "",
    file_filter: str | None = None,
    source_files: Iterable[str] | None = None,
) -> PlanResult:
    """Gate on dual-harvest equality, then diff the stable harvest against ``lock``."""
    # ``./src/hal.c`` and ``src/hal.c`` must land on the same key before any
    # comparison, or an equivalent spelling reads as a divergence or a lost file.
    run1 = Harvest(run1.mode, run1.fixture_sha256, _normalize(run1.lines))
    run2 = Harvest(run2.mode, run2.fixture_sha256, _normalize(run2.lines))
    lock = Lockfile(lock.schema_version, lock.fixture_sha256, _normalize(lock.files))
    divergences = _divergences(run1, run2)
    if divergences:
        # UNSTABLE blocks the diff: no drift or per-file counts are computed.
        return PlanResult(
            verdict="UNSTABLE",
            exit_code=1,
            demo_mode=demo_mode,
            run1_total_hits=_total(run1),
            run2_total_hits=_total(run2),
            qnx_only_hit=0,
            qnx_only_total=0,
            qnx_only_lock_hit=0,
            divergences=divergences,
            drifts=(),
            files=(),
            repro_command=repro_command,
        )

    candidates = (
        _discover(source_root)
        if source_files is None
        else [_relative(file) for file in source_files]
    )
    # A file present in a harvest or the lock but absent on disk is stale, so it
    # must stay in the list; normalizing every declared path also rejects hostile
    # keys before any read.
    declared = {_relative(file) for file in (*run1.lines, *lock.files)}
    files = sorted({*candidates, *declared})
    drifts: list[DriftItem] = []
    summaries: list[FileSummary] = []
    qnx_hit = qnx_total = qnx_lock_hit = 0
    for file in files:
        text = _read(_resolve(source_root, file))
        executable = scan_executable_lines(text) if text is not None else set()
        qnx = scan_qnx_only_lines(text) if text is not None else set()
        physical = text.splitlines() if text is not None else []
        observed = run1.lines.get(file, {})
        expected = lock.files[file].expected if file in lock.files else {}

        # Harvest-wide counters ignore the filter; only the table narrows.
        qnx_hit += sum(1 for line in qnx if observed.get(line, 0) > 0)
        qnx_total += len(qnx)
        if file in lock.files:
            qnx_lock_hit += sum(1 for line in qnx if expected.get(line, 0) > 0)
        if file_filter is not None and file != file_filter:
            continue

        file_drifts: list[DriftItem] = []
        for line in executable:
            hits = observed.get(line, 0)
            # qnx_only is a property of the line, not of the drift class.
            is_qnx_only = line in qnx
            if hits == 0 and is_qnx_only:
                file_drifts.append(
                    DriftItem(
                        "never-hit-qnx-only", file, line, expected.get(line), 0,
                        is_qnx_only,
                        _source(physical, line),
                    )
                )
            elif hits == 0 and (expected.get(line, 0) > 0 or file not in lock.files):
                file_drifts.append(
                    DriftItem(
                        "newly-uncovered", file, line, expected.get(line), 0,
                        is_qnx_only,
                        _source(physical, line),
                    )
                )
            elif hits > 0 and expected.get(line) == 0:
                file_drifts.append(
                    DriftItem(
                        "covered-but-expected-zero", file, line, 0, hits,
                        is_qnx_only,
                        _source(physical, line),
                    )
                )
        for line, hits in expected.items():
            if line not in executable:
                file_drifts.append(
                    DriftItem(
                        "stale", file, line, hits, None,
                        file in lock.files and line in lock.files[file].qnx_only_lines,
                        "",
                    )
                )
        file_drifts.sort(key=lambda drift: (_DRIFT_ORDER.index(drift.drift_class), drift.line))
        drifts.extend(file_drifts)

        summaries.append(
            FileSummary(
                file=file,
                covered_lines=sum(
                    1 for line in executable if observed.get(line, 0) > 0
                ),
                total_lines=len(executable),
                qnx_only_hit=sum(1 for line in qnx if observed.get(line, 0) > 0),
                qnx_only_total=len(qnx),
                drift_count=len(file_drifts),
            )
        )

    return PlanResult(
        verdict="DRIFT" if drifts else "PASS",
        exit_code=1 if drifts else 0,
        demo_mode=demo_mode,
        run1_total_hits=_total(run1),
        run2_total_hits=_total(run2),
        qnx_only_hit=qnx_hit,
        qnx_only_total=qnx_total,
        qnx_only_lock_hit=qnx_lock_hit,
        divergences=(),
        drifts=tuple(drifts),
        files=tuple(summaries),
        repro_command=repro_command,
    )
