# Handoff: T-007 Live QNX 8.0 QEMU Integration & OMTM Proof (Round 2)

- **Worker:** Coding Worker (DeepSeek V4.1 Flash 1017)
- **Worktree:** `.worktrees/wt-t007-live-qemu-omtm`
- **Branch:** `wt/t007-live-qemu-omtm`
- **Timestamp:** 2026-12-04T2324PHT
- **Status:** REVIEW-READY — all 6 Sol 6.2 findings fixed with tests
- **Supersedes:** `wt/t007-live-qemu-omtm-2026-12-04T2300PHT.md` (its "criterion 5 is
  unreachable" defect is resolved, not waived)
- **Base:** `3100f9f` (T-006 merge)

## What Changed Since the Round-1 Handoff

### 1. `[PASS]` is now real (finding 1)
Root cause was in production code, not the fixture: `ntox86_64-gcov` emits a
count for an instrumented function's closing `}`, the scanner excludes braces, so
a live `apply` promoted line 45 into the lock and the next `plan` called it stale.

`src/cove/symbolizer.py`
- New `_executable_lines(source_texts)` filters gcov's annotated body through
  `scanner.scan_executable_lines` *before* the `Harvest` is built, so a harvest
  can only ever contain lines the planner calls executable.
- `_parse_gcov` now keeps each row's source text (`raw.split(":", 2)[2]`) and
  counts separately: the body gcov annotated is the exact text the counts were
  compiled from, so the filter can never follow a same-named file in the tree
  (or crash when the source was deleted).

The roundtrip test now uses a `.scratch/` variant IFS with `COVE_FLAKY_SEED=1`
baked into the guest startup script, so **both** boots hit line 57: every
executable QNX-only line is covered, the image is deterministic per boot, and the
real `apply` -> `plan` -> `undo` subprocess chain reaches `[PASS]` (0 drift
items). `fixtures/hal_qnx.c` and `fixtures/coverage.lock` are untouched; the
4-class drift test still runs on the unmodified `build/cove-x86_64.ifs`.

### 2. UNSTABLE through unmodified CLI (finding 2)
`test_live_cli_plan_reports_unstable_and_blocks_the_drift_diff` and
`test_live_cli_apply_refuses_unstable_and_leaves_the_lock_untouched` each run a
genuine `python3 -m cove` process. A per-run `qemu-system-x86_64` script in
`<run>/bin/`, prepended to the child's `PATH`, asserts the CLI passed
`-kernel <stable>`, logs every boot, and swaps only the kernel on even boots to
the seeded image. Both processes exit `1`; plan shows `[UNSTABLE]`,
`! fixtures/hal_qnx.c:57  run1=0, run2=1`, "drift diff blocked", and an HTML
report with no drift table; apply leaves the lock byte-identical and writes no
`.bak`. No Python seam remains in this path.

### 3. Exact drift assertions (finding 3)
CLI diff entries are parsed per line (`^  ([-+~!]) (\S+:\d+)(  |$)`) and compared
as an exact set, so `:570` or a duplicated row fails. The tally is one exact
sentence. HTML rows come from an `html.parser` subclass that only collects
`<tr>` inside `<tbody>`, so the caption/legend cannot make a class appear.

### 4/5. Makefile gate + scratch TMPDIR (findings 4 & 5)
- `ensure-scratch` (prerequisite of both gates) refuses a symlinked `.scratch` or
  `.scratch/tmp` and creates the real dir.
- Both pytest runs export `TMPDIR`/`TEMP`/`TMP` to `.scratch/tmp`.
- `check-full` fails non-zero with a named-prerequisite diagnostic when the QNX
  SDP env script or `qemu-system-x86_64` is absent, so it can never report green
  with 0 live tests. Verified both negative paths (`make` rc=2).
- Removed the Makefile's own `-q`: `pyproject.toml` already passes `-q`, and a
  second one made pytest print no pass/fail summary at all.

### 6. Per-run validated scratch (finding 6)
Every generated file is under
`tempfile.mkdtemp(dir=_scratch_dir(ROOT), prefix="live-qemu-…")`. A module-scoped
autouse fixture deletes exactly the dirs the run created. `.scratch/live.html` is
resolved through `_scratch_dir` and an existing symlink there is unlinked, never
followed (tested by planting `.scratch/live.html -> .scratch/tmp/victim.txt`: the
victim stayed untouched and the report landed as a regular file).

## Files Touched
- `src/cove/symbolizer.py` — gcov-body executable-line filter.
- `tests/unit/test_symbolizer.py` — 3 new tests (brace drop, body-not-tree
  filter, deleted source still symbols).
- `tests/integration/test_live_qemu.py` — rewritten: exact CLI/HTML parsing,
  seeded IFS, PATH shim, per-run mkdtemp, `[PASS]` roundtrip.
- `Makefile` — `ensure-scratch`, prerequisite gate, scratch TMPDIR, no `-q`.
- `docs/tickets/T-007-live-qemu-integration-and-omtm.md`, `agent_memory/pitfalls.md`.

## Verification (fresh, this worktree)
```
$ make check-fast
277 passed in 15.13s

$ HOME=/home/pancho make check-full
277 passed in 15.18s
8 passed in 31.04s          # 3 test_ifs_build + 5 test_live_qemu, ~31s

$ make check-full QNX_ENV=  ; # rc=2, "missing prerequisite(s): QNX SDP …"
$ ls /tmp                   # identical before/after the live suite
```

## New Pitfalls Logged
1. gcov counts a closing brace the scanner calls non-executable — filter the
   gcov body before building a `Harvest` (this was the real criterion-5 bug).
2. A live `apply` needs a seeded IFS to reach `[PASS]` on this fixture (both
   boots must hit every executable QNX-only line).
3. `mkifs` leaves no `.gcno` beside a variant IFS — copy `build/hal_qnx.gcno`.
4. A second `-q` hides pytest's summary (pyproject already sets one).

## Known Limits
1. The PATH shim is the only seam left in the UNSTABLE CLI proof: it chooses
   *which* real image each boot gets, because one `--ifs` cannot express two.
   Every boot is genuine, the CLI is unmodified, and the shim fails loudly if the
   CLI ever passes a different `-kernel`.
2. The latency assertion measures a warm image (module fixture built it first),
   matching the spec's "warm-IFS single dual-harvest check".
3. `make clean` still only removes `build/ out/ .pytest_cache`; `.scratch/` is
   left to the per-run cleanup fixture (by design: it holds the isolated tmp).

Next exact step: independent read-only review of
`git diff main...wt/t007-live-qemu-omtm` against the six findings.
