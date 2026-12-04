# T-005: QNX 8.0 `/dev/coverage` Resmgr, 90-Min `__gcov_dump` Spike & `mkifs`

- **Status:** `ready-for-agent`
- **Category:** `enhancement`
- **Type:** `task`
- **Blocked by:** None
- **Assigned Worker:** TBD
- **Worktree / Branch:** `.worktrees/wt-t005-qnx-agent-ifs` / `wt/t005-qnx-agent-ifs`

## Agent Brief
### Summary
Execute the timeboxed 90-minute `__gcov_dump` spike on QNX SDP 8.0 x86_64 QEMU, build the native `/dev/coverage` resource manager (`ChannelCreate`/`MsgReceive`/`MsgReply`) emitting `@@COVE_START@@ ... CRC32 ... @@COVE_END@@` frames over `/dev/ser1` (with `vtnet` TCP support), and automate `build/cove-x86_64.ifs` via `scripts/build_ifs.sh`.

### Key Interfaces & Constraints
- **Create:** `qnx_agent/coverage_resmgr.c`, `qnx_agent/collector_hooks.c`, `qnx_agent/Makefile`, `qnx_agent/cove.build`, `scripts/build_ifs.sh`, `docs/decisions/0001-target-coverage-collector.md`, `tests/integration/test_ifs_build.py`
- **Hard Guardrails:** C11 (`qcc -Vgcc_ntox86_64 -Wall -Wextra -Werror`), bounded RAM buffer (no guest disk writes), ephemeral `qemu-system-x86_64 -nographic -no-reboot` only, **zero touches to Docker containers or KVM VMs**, scratch strictly under `.scratch/`, never commit QNX license files.

### Acceptance Criteria
- [ ] ADR `docs/decisions/0001-target-coverage-collector.md` records the 90-min `__gcov_dump` spike outcome and chosen collector (`gcov` or `-finstrument-functions`).
- [ ] `scripts/build_ifs.sh` builds `build/cove-x86_64.ifs` cleanly using `/home/pancho/qnx800`.
- [ ] `tests/integration/test_ifs_build.py` boots the ephemeral QEMU IFS and verifies a valid CRC32-checked `@@COVE_START@@ ... @@COVE_END@@` frame over `/dev/ser1`.
- [ ] `make check-fast` passes cleanly.

### Out of Scope
- Python host runner & symbolizer (T-006), 10-run OMTM suite (T-007).
