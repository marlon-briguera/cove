# Cove

Declarative real-time coverage reconciliation for QNX 8.0 targets, comparing observed target execution against a checked-in desired baseline.

## Language

**Coverage Lockfile**:
The checked-in baseline declaring the expected execution state for each tracked source line in a fixture or target binary.
_Avoid_: Baseline config, expected map, snapshot

**Harvest**:
A single complete observation of executed source lines captured from one target run under a fixed test sequence.
_Avoid_: Trace, dump, coverage run

**Dual-Harvest Check**:
The requirement that two consecutive harvests under the same fixed test sequence produce identical line-hit counts before any drift comparison is trusted.
_Avoid_: Double run, retry check

**Unstable Verdict**:
A fail-closed outcome emitted when the two harvests in a dual-harvest check disagree on any line count, blocking drift evaluation.
_Avoid_: Flaky warning, mismatch error

**Coverage Plan**:
A Terraform-style comparison between a stable observed harvest and the coverage lockfile, classifying every discrepancy into drift classes and an exit verdict.
_Avoid_: Coverage report, diff summary

**Newly-Uncovered Line**:
A drift class for a source line expected to be hit in the coverage lockfile that recorded zero hits in the observed harvest.
_Avoid_: Regression line, dropped line

**Covered-But-Expected-Zero Line**:
A drift class for a source line expected to have zero hits in the coverage lockfile that unexpectedly executed in the observed harvest.
_Avoid_: Unexpected hit, surprise coverage

**Stale Lock Entry**:
A drift class for an entry present in the coverage lockfile whose corresponding source file or line no longer exists in the target source.
_Avoid_: Orphan entry, dead lock line

**Never-Hit QNX-Only Line**:
A drift class for an executable line gated to QNX builds (`#ifdef __QNX__`) that recorded zero hits in the observed target harvest.
_Avoid_: Dead QNX code, uncovered macro branch

**Disclosed Demo Mode**:
An explicit offline execution path that replays checked-in target harvests through the same reconciliation engine while visibly labeling outputs as cached fixture data.
_Avoid_: Mock mode, fake run, fallback pass
