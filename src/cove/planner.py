"""Dual-harvest determinism gate and four-class drift reconciler."""

from __future__ import annotations

from pathlib import Path

from cove.models import (
    DivergenceItem,
    DriftItem,
    FileSummary,
    Harvest,
    Lockfile,
    PlanResult,
)
from cove.scanner import scan_executable_lines, scan_qnx_only_lines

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


def reconcile(
    run1: Harvest,
    run2: Harvest,
    lock: Lockfile,
    source_root: Path,
    demo_mode: bool = False,
    repro_command: str = "",
    file_filter: str | None = None,
) -> PlanResult:
    """Gate on dual-harvest equality, then diff the stable harvest against ``lock``."""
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

    files = sorted(run1.lines.keys() | lock.files.keys())
    drifts: list[DriftItem] = []
    summaries: list[FileSummary] = []
    qnx_hit = qnx_total = qnx_lock_hit = 0
    for file in files:
        try:
            text: str | None = (source_root / file).read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            text = None  # gone from the target tree: every lock entry is stale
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
            if hits == 0 and line in qnx:
                file_drifts.append(
                    DriftItem(
                        "never-hit-qnx-only", file, line, expected.get(line), 0, True,
                        _source(physical, line),
                    )
                )
            elif hits == 0 and (expected.get(line, 0) > 0 or file not in lock.files):
                file_drifts.append(
                    DriftItem(
                        "newly-uncovered", file, line, expected.get(line), 0, False,
                        _source(physical, line),
                    )
                )
            elif hits > 0 and expected.get(line) == 0:
                file_drifts.append(
                    DriftItem(
                        "covered-but-expected-zero", file, line, 0, hits, False,
                        _source(physical, line),
                    )
                )
        for line, hits in expected.items():
            if line not in executable:
                file_drifts.append(DriftItem("stale", file, line, hits, None, False, ""))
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
