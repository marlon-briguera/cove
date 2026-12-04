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
