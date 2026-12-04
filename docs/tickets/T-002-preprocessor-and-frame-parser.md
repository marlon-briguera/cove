# T-002: C Preprocessor Scanner & Framed Transport Parser

- **Status:** `ready-for-agent`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** None
- **Assigned Worker:** TBD
- **Worktree / Branch:** `.worktrees/wt-t002-scanner-framing` / `wt/t002-scanner-framing`

## Agent Brief
### Summary
Implement direct C preprocessor scanning for `#ifdef __QNX__` / `#ifdef __QNXNTO__` blocks and the `@@COVE_START@@ ... CRC32 ... @@COVE_END@@` transport frame parser with 15-line tail diagnostics.

### Key Interfaces & Constraints
- **Create:** `src/cove/scanner.py`, `src/cove/framing.py`, `tests/unit/test_scanner.py`, `tests/unit/test_framing.py`
- **Exports:** `scan_qnx_only_lines(source_text: str) -> set[int]`, `scan_executable_lines(source_text: str) -> set[int]`, `FramePayload`, `FrameError`, `extract_frame(raw_serial_text: str) -> FramePayload`.
- **Standards:** Python 3.11+ stdlib only (`zlib.crc32`, `base64`, `re`).

### Acceptance Criteria
- [ ] Failing unit tests written first covering nested `#ifdef __QNX__` / `#if defined(__QNXNTO__)` / `#else` / `#endif`, comment/blank/brace exclusion, interleaved kernel boot logs, valid CRC32 decode, corrupt CRC32 (`ERR_FRAME_CORRUPT`), and missing markers preserving last 15 lines.
- [ ] `make check-fast` passes cleanly.

### Out of Scope
- QEMU subprocess launching (T-006), `addr2line`/`gcov` execution (T-006).
