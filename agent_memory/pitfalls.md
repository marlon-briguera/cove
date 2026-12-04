# Pitfalls & Workarounds

Append-only log of non-obvious failures, environment gotchas, and verified workarounds. Workers scan relevant `[scope]` headings before coding.

<!-- Format:
## [<scope>] <Short title> (<YYYY-MM-DD>)
- **Symptom:** ...
- **Root Cause:** ...
- **Workaround:** ...
-->

## [tests] Fresh worktree lacks `.scratch/`, so pytest basetemp fails (2026-12-04)
- **Symptom:** every test errors at setup with
  `FileNotFoundError: .../.scratch/pytest` before collection of any assertion.
- **Root Cause:** `pyproject.toml` sets `--basetemp=.scratch/pytest`, but
  `.scratch/` is gitignored and a new worktree does not get it from checkout.
- **Workaround:** `mkdir -p .scratch` once per worktree before `make check-fast`.

## [fixtures] Hand-written gcov counts drift from real gcc output (2026-12-04)
- **Symptom:** reviewer flagged that `fixtures/harvest_run*.json` carried
  invented counts (every line 1, `57: 2` on the flaky run) instead of what gcc
  actually records.
- **Root Cause:** `gcov` does not instrument blank lines, declarations without
  initialisers, or structural braces the way a naive "executable line" list
  suggests. Library functions (`hal_post`) and `hal_trace` get call counts
  above 1, and the closing `}` of an instrumented function carries a count too.
- **Workaround:** verify any cached harvest with
  `gcc -D__QNX__ --coverage -O0 hal_qnx.c -o hal && ./hal && gcov -o hal-hal_qnx hal_qnx.c`
  inside `.scratch/`, then delete `.scratch/gcov/`. Line 13/49 are never
  instrumented, 24/32/37/39 are instrumented but 0, and line 45 (closing brace)
  carries a count that the scanner classifies as non-executable — so the harvest
  JSON should omit 13/49/45 while keeping the 0s.

## [planner] Source discovery must exclude the lockfile's own stale file (2026-12-04)
- **Symptom:** adding `*.c` discovery alone still returned `PASS` for a file
  that existed in the harvest but had been deleted from disk, because discovery
  only listed files present on disk.
- **Root Cause:** the scan list was `discovered ∪ harvest ∪ lock`, but only
  discovered paths were normalized; a stale key could slip in unvalidated.
- **Workaround:** normalize every declared path through `_relative()` (rejects
  absolute and `..` keys) and union it with the discovery list before reading.

## [make] `demo-smoke` cannot be a bare CLI call, because DRIFT exits 1 (2026-12-04)
- **Symptom:** `make demo-smoke` failed with `Error 1` even though the plan
  printed the correct 4 drift classes and `UNSTABLE`.
- **Root Cause:** the seeded demo harvest is *supposed* to drift, so
  `python3 -m cove plan --demo` legitimately exits `1`; make treats any
  non-zero recipe status as failure.
- **Workaround:** the `demo-smoke` recipe captures the status, asserts it is
  exactly `1`, greps the four class names, then re-runs `--demo-unstable` and
  asserts `UNSTABLE` + exit `1`. Never "fix" drift by making the demo exit 0.

## [cli] `apply` accepts DRIFT, refuses only UNSTABLE (2026-12-04)
- **Symptom:** an `apply --demo` that reconciles the fixture against the
  checked-in lock always sees DRIFT (line 57 is seeded), so a `verdict != PASS`
  guard made `apply` impossible.
- **Root Cause:** `apply` exists to promote the *stable observed harvest*; drift
  against the old lock is the normal reason to apply.
- **Workaround:** refuse only `verdict == "UNSTABLE"` (both runs must agree);
  any stable harvest may become the new baseline.

## [cli] `main()` must return, not raise, on bad argv (2026-12-04)
- **Symptom:** `main(["bogus"])` raised `SystemExit` instead of returning `2`,
  breaking the documented `main(argv) -> int` contract and any in-process caller.
- **Root Cause:** `argparse.ArgumentParser` calls `sys.exit()` on help/usage
  errors; storing `main` as a `[project.scripts]` entry point relies on the
  return value, not an exception (the console wrapper calls `sys.exit(main())`).
- **Workaround:** subclass `ArgumentParser` and raise a private `_UsageExit`,
  caught in `main()` and converted to the `status` int (`--help` -> 0,
  bad args -> 2). Never touch the process-wide `SystemExit` in library code.

## [render] HTML report temp file inherits `mkstemp` 0600 (2026-12-04)
- **Symptom:** a generated `out/report.html` was `-rw-------`, unreadable by a
  shared CI user or a static server running as another account.
- **Root Cause:** `tempfile.mkstemp` creates the file with mode `0600` by
  design; `os.replace` keeps that mode on the destination.
- **Workaround:** after writing, `chmod` the temp file to `0o666 & ~umask`
  before `os.replace`, so the report gets ordinary artifact permissions while
  staying atomically published and never written to `/tmp`.
