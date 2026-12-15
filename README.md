# Cove

Locked real-time coverage plans for QNX 8.0 x86_64 CI.

![Cove catching a QNX-only coverage drift in live QEMU and opening the Dark Mode HTML report](docs/assets/cove-hero.gif)

Cove boots a 2.3 MB QNX 8.0 x86_64 IFS (Image File System, a bootable disk image) inside ephemeral QEMU (a software machine emulator). It reads real line counts through a native `/dev/coverage` user-space server. Cove checks that two runs match, compares lines to `coverage.lock` (a checked-in baseline file), and prints a Terraform-style drift plan. It also writes an offline Light/Dark HTML report in under two seconds.

## Quick links

| Resource | Status |
| --- | --- |
| Live HTML report (`?demo=1` disclosed fixture) | Run `PYTHONPATH=src python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html` and open `out/report.html?demo=1` |
| 3-minute demo video (1080p) | `[TBD: add video URL after Step 3 recording]` |
| Hero GIF (`docs/assets/cove-hero.gif`) | [cove-hero.gif](docs/assets/cove-hero.gif) |
| Architecture specification | [2026-12-04-cove-design.md](docs/superpowers/specs/2026-12-04-cove-design.md) |
| Judging and demo kit | [submission_kit.md](docs/handoff/submission_kit.md) |
| License | [MIT](LICENSE) |

## Problem and solution

When you edit a `#ifdef __QNX__` error handler, Linux `gcov` (the GCC line coverage tool) skips that branch at compile time. Linux CI stays green while zero QNX lines run.

Existing tool `qshim` intercepts `/dev/*` paths to inject errors and replay I/O traces. Cove doesn't inject faults or replay traces. Cove runs a native QNX `/dev/coverage` server inside QEMU. It checks which target lines ran and fails CI when coverage drifts from `coverage.lock`.

| Workflow | Linux `gcov` proxy | Cove on QNX 8.0 QEMU |
| --- | --- | --- |
| `#ifdef __QNX__` branches run | 0% (skipped at compile time) | 100% of seeded fixture branches checked on target |
| Expected-zero drift check | Manual log review | Automatic `covered-but-expected-zero` (`+`) diff to `coverage.lock` |
| Flaky test catch | Silent overwrite | Dual-harvest check exits `1` with `UNSTABLE` on mismatch |
| Hardware board needed in CI | None | None (`qemu-system-x86_64` on Linux runners) |
| Output format | Static HTML percentages | Terraform-style CLI diff, exit codes (`0`/`1`/`2`), and offline HTML report |

*Scope note: values in this table come from Cove's fixed C fixtures (`fixtures/hal_qnx.c` and `fixtures/coverage.lock`) on QNX SDP 8.0 x86_64 QEMU, not live user data.*

## Architecture

```mermaid
flowchart LR
    A["Seeded C Binary (QNX 8.0 x86_64 IFS)"] -->|"MsgSend / MsgReply"| B["/dev/coverage Resource Manager"]
    B -->|"/dev/ser1 UART or vtnet TCP"| C["Host Dual-Harvest Runner and Symbolizer"]
    D["coverage.lock (Baseline)"] --> E["Cove Reconciler"]
    C -->|"Harvest 1 equals Harvest 2"| E
    E -->|"Exit 0 or 1 (PASS, DRIFT, UNSTABLE)"| F["Terraform-Style CLI Plan"]
    E --> G["Self-Contained Light and Dark HTML Report"]
```

## Critical-path target parts

- **Native `/dev/coverage` server (`qnx_agent/coverage_resmgr.c`):** Runs in QNX user space with `ChannelCreate`, `dispatch_create_channel`, `resmgr_attach`, `message_attach`, `dispatch_block`, and `MsgReply`. It needs zero kernel changes.
- **Zero-disk `__gcov_dump` hooks (`qnx_agent/collector_hooks.c`):** Dumps `.gcda` bytes into `/dev/shmem` (flat RAM store) and sends CRC32 frames over `/dev/ser1` (or fail-closed `vtnet` TCP through `dlopen("libsocket.so.4")`). It also keeps a `-finstrument-functions` plus `ntox86_64-addr2line` path (`src/cove/symbolizer.py`).
- **Ephemeral QEMU runner (`src/cove/runner.py`):** Boots `qemu-system-x86_64 -cpu max -m 256 -nographic -no-reboot` with `shell=False`, a 15-second limit, and clean child reaping.
- **Dual-run drift engine (`src/cove/planner.py`):** Runs two boots per plan (`Run 1` and `Run 2`). If both runs differ, Cove prints `UNSTABLE` and exits `1` with no diff table. If both runs match, Cove checks four drift classes: `newly-uncovered` (`-`), `covered-but-expected-zero` (`+`), `stale` (`~`), and `never-hit-qnx-only` (`!`).
- **Offline Light/Dark report (`src/cove/render.py`):** Writes one HTML5 file with zero network calls, an inline Cove SVG logo, a theme toggle, and 4 KPI cards. It includes a zero-baseline bar chart, a keyboard-navigable Source Drift Inspector, copyable `cove` commands, and a clear `?demo=1` fixture banner.

## Reproducible setup

### Prerequisites

- Linux x86_64 host with Python 3.11+, `qemu-system-x86_64`, and GNU Make.
- **Optional for live target runs:** QNX SDP 8.0 on your host (for example `/path/to/qnx800`). Keep `.env` and QNX license files outside Git (see [.env.example](.env.example)).

### Cached demo check

Run this check in under two seconds with no QNX SDP needed:

```bash
make demo-smoke
```

This runs `cove plan --demo` on `fixtures/coverage.lock`, checks all four drift classes plus `UNSTABLE` (Exit `1`), and writes `out/report.html`. Open `out/report.html?demo=1` or run `PYTHONPATH=src python3 -m cove serve --dir out --port 8765` to view the `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner.

### Live emulator check

1. Build the x86_64 QNX boot image (keeping temp files under `.scratch/`):

   ```bash
   QNX_SDP=/path/to/qnx800 ./scripts/build_ifs.sh
   ```

2. Run a live dual-run coverage plan on `fixtures/coverage.lock`:

   ```bash
   PYTHONPATH=src python3 -m cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html out/live-report.html
   ```

   Seeded fixture drifts exit with code `1`. Run `PYTHONPATH=src python3 -m cove serve --dir out --port 8765` to view `out/live-report.html` in Light or Dark mode.

3. Update a stable lockfile or roll back through atomic `.scratch/` staging:

   ```bash
   cp fixtures/coverage.lock .scratch/local.lock
   PYTHONPATH=src python3 -m cove apply --ifs build/cove-x86_64.ifs --lock .scratch/local.lock
   PYTHONPATH=src python3 -m cove undo --lock .scratch/local.lock
   ```

## Test status

Checked on `main`:

- `make check-fast`: **347 unit tests passed, 1 skipped** (high-FD limit guard). It also runs Playwright Firefox Light/Dark, 320px reflow, and keyboard checks when `HOME` points to the profile holding the browser cache.
- `make demo-smoke`: **OK** (4 drift classes plus `UNSTABLE`, Exit `1`).
- `make check-full`: **347 unit tests passed, 1 skipped** and **9/9 live QNX 8.0 QEMU tests passed** (under 10s live 4-class drift check, 10 straight dual-runs with `0` false `UNSTABLE` verdicts, `100%` flaky-seed catch rate, and live `apply` -> `PASS` -> `undo` roundtrip).

## Honest limits and next milestone

- **C fixtures on x86_64 QEMU:** Version 1 tests fixed C binaries inside x86_64 QEMU, not physical ARM64 boards.
- **No Rust `profraw` yet:** LLVM `profraw` support stayed outside the hackathon scope.
- **Fixed test order needed:** Multi-threaded timing jitter causes a fail-closed `UNSTABLE` exit by design.
- **Next milestone:** Add LLVM `profraw` support, ARM64 board transports, and partial lockfile updates.
