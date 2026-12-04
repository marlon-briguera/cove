# T-006: Host QEMU Runner & Symbolizer

- **Status:** `done`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-002, T-005
- **Assigned Worker:** DeepSeek V4.1 Flash 1017
- **Worktree / Branch:** `.worktrees/wt-t006-runner-symbolizer` / `wt/t006-runner-symbolizer`

## Agent Brief
### Summary
Implement the safe ephemeral `qemu-system-x86_64` boot harness (`runner.py`), QNX SDP host symbolizer (`symbolizer.py`), and wire the live `--ifs` execution path into `cove plan` / `cove apply`.

### Key Interfaces & Constraints
- **Create:** `src/cove/runner.py`, `src/cove/symbolizer.py`, `tests/unit/test_runner.py`, `tests/unit/test_symbolizer.py`
- **Modify:** `src/cove/__main__.py`
- **Exports:** `RunnerError`, `run_qemu_harvest(...) -> FramePayload`, `symbolize_frame(...) -> Harvest`.
- **Hard Guardrails:** Explicit `argv` lists (`shell=False`), 15s default timeout with clean child termination, `ERR_QEMU_TIMEOUT` / `ERR_FRAME_CORRUPT` / `ERR_TCP_TRANSPORT` exit code `2` with last 15 serial lines (never silent fallback to `--demo`), `.scratch/` only, zero touches to Docker/KVM.

### Acceptance Criteria
- [ ] Failing unit tests written first for QEMU timeout, serial corruption, TCP transport failure, `ntox86_64-addr2line` / `ntox86_64-gcov` symbolization, and `shell=False`.
- [ ] `make check-fast` passes cleanly.

### Out of Scope
- 10-run live QEMU integration suite (T-007), HTML visual polish (T-008).
