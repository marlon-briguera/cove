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
