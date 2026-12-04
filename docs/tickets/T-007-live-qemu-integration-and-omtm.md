# T-007: Live QNX 8.0 QEMU Integration & OMTM Verification

- **Status:** `in-review`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** T-004, T-006
- **Assigned Worker:** DeepSeek V4.1 Flash 1017
- **Worktree / Branch:** `.worktrees/wt-t007-live-qemu-omtm` / `wt/t007-live-qemu-omtm`

## Agent Brief
### Summary
Add end-to-end live QNX 8.0 x86_64 QEMU integration tests proving all hackathon OMTM acceptance criteria under `make check-full`.

### Key Interfaces & Constraints
- **Create:** `tests/integration/test_live_qemu.py`
- **Hard Guardrails:** Ephemeral `qemu-system-x86_64 -nographic -no-reboot` only; zero touches to Docker/KVM; all temp outputs under `.scratch/`.

### Acceptance Criteria
- [x] Live `cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html .scratch/live.html` completes in `<10s` and detects 100% of all 4 seeded drift classes (exit `1`).
- [x] 10 consecutive live QEMU dual-harvest runs produce `0` false `UNSTABLE` verdicts.
- [x] Injected flaky seed triggers `UNSTABLE` with exit `1` (100% catch rate).
- [x] `make check-full` passes cleanly (275 unit + 9 integration).
- [ ] Live apply->`[PASS]`->undo roundtrip (blocked: see `agent_memory/pitfalls.md`)

### Out of Scope
- Visual HTML mockup polish (T-008), demo video recording.
