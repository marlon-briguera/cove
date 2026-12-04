# Lead Orchestrator Handoff — 2026-12-04T1615PHT

## 1. Timestamp (PHT) & Branch/Commit
- **Time:** 2026-12-04 16:15 PHT (UTC+8)
- **Branch:** `main` (zero open worktrees; all 5 Wave 1–3 tickets merged cleanly)

## 2. Completed Since Last Handoff
- **T-001..T-004** (previously merged) + **T-005 (QNX 8.0 `/dev/coverage` Resmgr, 90-Min `__gcov_dump` Spike & `mkifs`):**
  - **Spike Outcome: PASS.** Native C11 `/dev/coverage` (`resmgr_attach` + `ChannelCreate`/`MsgReceive`/`MsgReply`) receives real `.gcda` bytes flushed via `__gcov_dump()` into `/dev/shmem` (no guest disk writes) and emits a strict CRC32-verified `@@COVE_START@@ ... @@COVE_END@@` frame over `/dev/ser1` in **0.37–0.64s** on ephemeral `qemu-system-x86_64 -cpu max -m 256 -nographic -no-reboot`.
  - ADR recorded at `docs/decisions/0001-target-coverage-collector.md`; fail-closed `--transport tcp` exporter compiled in via `dlopen("libsocket.so.4")`.
  - Independently reviewed by **Sol 6.2** (`--sandbox read-only`) -> `APPROVED`.
  - Merged to `main` (`5b708a9`), worktree `.worktrees/wt-t005-qnx-agent-ifs` removed.
  - Cross-ticket integration fix: added `"qnx_agent"` to `_SKIP_DIRS` in `src/cove/planner.py` so Cove never scans its own target agent C files as user fixtures.
  - **Verification on `main`:** `make check-fast` -> **153 passed**; `make demo-smoke` -> `OK — 4 drift classes + UNSTABLE, exit 1`; `HOME=/home/pancho pytest -q tests/integration/test_ifs_build.py` -> verifying live `fixtures/hal_qnx.c` IFS build & boot.

## 3. Current State & Active Worktrees
- **Open worktrees:** None (`git worktree list` shows only `main`).
- **Worker / Reviewer CLI Commands (user-approved):**
  - Coding Workers (DeepSeek): `HOME=/home/pancho opencode run --model "featherless/deepseek-ai/DeepSeek-V4.1-Flash-1017#high" "<prompt>"`
  - Independent Read-Only Reviewer (Sol 6.2): `HOME=/home/pancho bili codex --profile sol exec --skip-git-repo-check --sandbox read-only -c 'model_reasoning_effort="high"' "<prompt>"`
  - UX/UI Panel (Gate 3 / T-008): Claude Opus 5.5 (`agy-as mbriguera --model claude-opus-5-5-high`), Sol 6.2 (`bili codex --profile sol exec --sandbox workspace-write`), Gemini 4 Neon High (`agy-as mbriguera --model gemini-4-neon-high`).
- **Important Env Note:** Always pass `HOME=/home/pancho` when running `qcc`/`mkifs`/`make check-full` from `agy` shells so QNX SDP 8.0 finds `/home/pancho/.qnx/`.

## 4. Open Decisions / Blockers / Next Exact Step
1. **Execute T-006 (`docs/tickets/T-006-qemu-runner-and-symbolizer.md`):**
   - Create `.worktrees/wt-t006-runner-symbolizer` (`wt/t006-runner-symbolizer`), dispatch DeepSeek (`opencode`), review with Sol 6.2 (`--sandbox read-only`), merge to `main`.
   - **Important T-005 + T-003 Integration Hook:** Now that `fixtures/hal_qnx.c` exists on `main`, `scripts/build_ifs.sh` compiles `fixtures/hal_qnx.c` instead of `qnx_agent/spike_fixture.c`. Because `fixtures/hal_qnx.c` is pure C (and its line numbers/SHA-256 are pinned by `fixtures/coverage.lock`), add an `__attribute__((destructor))` auto-flush hook in `qnx_agent/collector_hooks.c` (guarded against double-flush if `spike_fixture.c` called `cove_collect_gcov` explicitly) so any linked fixture automatically calls `cove_selftest_pathname()` + `cove_collect_gcov()` on exit without modifying `fixtures/hal_qnx.c`! Verify `HOME=/home/pancho pytest -q tests/integration/test_ifs_build.py` passes 3/3.
   - Builds `src/cove/runner.py` (ephemeral `qemu-system-x86_64 -cpu max -m 256 -nographic -no-reboot -kernel <ifs>`, 15s hard timeout, `/dev/ser1` default + `--transport=tcp`, `ERR_QEMU_TIMEOUT`/`ERR_FRAME_CORRUPT`/`ERR_TCP_TRANSPORT` exit `2`), `src/cove/symbolizer.py` (`ntox86_64-gcov` + `.scratch/` decoder matching `build/hal_qnx.gcno`, plus `ntox86_64-addr2line` fallback), and wires `--ifs` into `src/cove/__main__.py`.
2. **Execute T-007 (`docs/tickets/T-007-live-qemu-integration-and-omtm.md`):**
   - Live QNX 8.0 QEMU integration suite proving 100% 4-class drift detection, 0 false `UNSTABLE` across 10 consecutive runs, and 100% catch rate on flaky seed (`HOME=/home/pancho make check-full`).
3. **Finalize Gate 3 & Execute T-008 (`docs/tickets/T-008-final-html-report-polish.md`):**
   - Once user's Claude Opus 5.5 credit refreshes, run Opus 5.5 Dark Mode + `logo-design` pass on `docs/design/mockup-opus-5-5.html`, let user pick/combine final `docs/design/mockup.html`, and have the UX/UI panel integrate it into `src/cove/render.py`.

## 5. New Pitfalls Logged
- Added 8 QNX 8.0 / QEMU / `qcc` pitfalls from T-005 + `HOME=/home/pancho` QNX license path pitfall to `agent_memory/pitfalls.md`.
