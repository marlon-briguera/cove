# Cove

Locked real-time coverage plans for QNX 8.0 x86_64 CI.

Cove boots a QNX 8.0 x86_64 IFS (Image File System, a bootable disk image) inside ephemeral QEMU (a software machine emulator) and harvests executed line counts over a native `/dev/coverage` resource manager. It then reconciles two runs against `coverage.lock` (a checked-in baseline file) and outputs a Terraform-style drift plan plus a self-contained Light/Dark HTML report.

## Quick links

| Resource | Status |
| --- | --- |
| Live HTML report (`?demo=1` disclosed fixture) | Run `PYTHONPATH=src python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html` and open `out/report.html?demo=1` |
| 3-minute demo video (1080p) | `[TBD: add video URL after Step 3 recording]` |
| Hero GIF (`docs/assets/cove-hero.gif`) | `[TBD: add in Step 3]` |
| Architecture specification | [2026-12-04-cove-design.md](docs/superpowers/specs/2026-12-04-cove-design.md) |
| Judging & demo kit | [submission_kit.md](docs/handoff/submission_kit.md) |
| License | [MIT](LICENSE) |

## Why Cove exists

When an engineer edits a `#ifdef __QNX__` error handler, Linux `gcov` (GCC's line coverage tool) skips that branch at compile time. Linux CI reports a green build while zero QNX-only lines execute.

Existing QNX tool `qshim` intercepts `/dev/*` device paths to inject errors and replay I/O traces. Cove does not inject faults or replay I/O traces. Cove runs a native QNX user-space `/dev/coverage` server inside QEMU to measure which target lines executed and fail CI when coverage drifts from `coverage.lock`.

| Workflow | Linux `gcov` proxy | Cove on QNX 8.0 QEMU |
| --- | --- | --- |
| `#ifdef __QNX__` branches executed | 0% (skipped at compile time) | 100% of seeded fixture branches harvested on target |
| Expected-zero regression check | Manual log review | Automatic `covered-but-expected-zero` (`+`) diff against `coverage.lock` |
| Flaky test detection | Silent overwrite | Dual-harvest check exits `1` with `UNSTABLE` on mismatch |
| Hardware board required in CI | None | None (`qemu-system-x86_64` on Linux runners) |
| Output format | Static percentages | Terraform-style CLI diff, exit codes (`0`/`1`/`2`), and offline HTML report |

*Measurement disclosure: results above come from Cove's deterministic C fixtures (`fixtures/hal_qnx.c` and `fixtures/coverage.lock`) running under QNX SDP 8.0 x86_64 QEMU, not external production telemetry.*

## Architecture

```mermaid
flowchart LR
    A["Seeded C Binary (QNX 8.0 x86_64 IFS)"] -->|"ChannelCreate / MsgReceive"| B["/dev/coverage Resource Manager"]
    B -->|"/dev/ser1 UART or vtnet TCP"| C["Host Dual-Harvest Runner and Symbolizer"]
    D["coverage.lock (Baseline)"] --> E["Cove Reconciler"]
    C -->|"Harvest 1 equals Harvest 2"| E
    E -->|"Exit 0 or 1 (PASS, DRIFT, UNSTABLE)"| F["Terraform-Style CLI Plan"]
    E --> G["Self-Contained Light and Dark HTML Report"]
```

## QNX 8.0 components in the critical path

- **Native `/dev/coverage` resource manager (`qnx_agent/coverage_resmgr.c`):** Runs in QNX user space using `resmgr_attach`, `ChannelCreate`, `MsgReceive`, and `MsgReply` (synchronous QNX IPC) without modifying the microkernel.
- **Zero-guest-disk `__gcov_dump` collector (`qnx_agent/collector_hooks.c`):** Flushes `.gcda` counters into `/dev/shmem` (flat RAM filesystem) and streams CRC32-verified frames over `/dev/ser1` (or fail-closed `vtnet` TCP through `dlopen("libsocket.so.4")`). Also includes a `-finstrument-functions` plus `ntox86_64-addr2line` PC fallback (`src/cove/symbolizer.py`).
- **Ephemeral QEMU runner (`src/cove/runner.py`):** Boots `qemu-system-x86_64 -cpu max -m 256 -nographic -no-reboot` with `shell=False`, a 15-second hard deadline, and clean child reaping.
- **Dual-harvest reconciler (`src/cove/planner.py`):** Runs two boots per plan (`Run 1` and `Run 2`). If the two harvests differ, Cove prints `UNSTABLE` and exits `1` without printing a drift diff. If they agree, Cove checks four drift classes: `newly-uncovered` (`-`), `covered-but-expected-zero` (`+`), `stale` (`~`), and `never-hit-qnx-only` (`!`).
- **Offline Light/Dark HTML report (`src/cove/render.py`):** Renders a zero-dependency HTML5 file with inline Cove SVG branding, a theme toggle, and 4 KPI cards. It includes a zero-baseline horizontal bar chart, a keyboard-accessible Source Drift Inspector, copyable `cove` commands, and an unmistakable `?demo=1` disclosure banner.

## Reproducible setup

### Prerequisites

- Linux x86_64 host with Python 3.11+, `qemu-system-x86_64`, and GNU Make.
- **Optional for live QNX runs:** QNX SDP 8.0 installed locally (for example `/path/to/qnx800`). Keep `.env` and QNX SDP license files outside Git (see [.env.example](.env.example)).

### 10-second cached demo check (no QNX SDP required)

```bash
make demo-smoke
```

This runs `cove plan --demo` against `fixtures/coverage.lock`, checks all four drift classes plus `UNSTABLE` (Exit `1`), and writes `out/report.html`. Open `out/report.html?demo=1` (or serve `out/` with `PYTHONPATH=src python3 -m cove serve --dir out --port 8765`) to inspect the disclosed `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner.

### Live QNX 8.0 QEMU check

1. Build the x86_64 QNX boot image (keeping compiler intermediates under `.scratch/`):

   ```bash
   QNX_SDP=/path/to/qnx800 ./scripts/build_ifs.sh
   ```

2. Run a live dual-harvest coverage plan against `fixtures/coverage.lock`:

   ```bash
   PYTHONPATH=src python3 -m cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html out/live-report.html
   ```

   Seeded fixture drifts exit with code `1`. Run `PYTHONPATH=src python3 -m cove serve --dir out --port 8765` to view `out/live-report.html` in Light or Dark mode.

3. Promote a stable harvest or roll back using atomic `.scratch/` staging:

   ```bash
   cp fixtures/coverage.lock .scratch/local.lock
   PYTHONPATH=src python3 -m cove apply --ifs build/cove-x86_64.ifs --lock .scratch/local.lock
   PYTHONPATH=src python3 -m cove undo --lock .scratch/local.lock
   ```

## Verification status

Verified on `main`:

- `make check-fast`: **347 unit tests passed, 1 skipped** (high-FD limit guard). Includes Playwright Firefox Light/Dark, 320px reflow, and keyboard checks when `HOME` points to the user profile containing the browser cache.
- `make demo-smoke`: **OK** (4 drift classes + `UNSTABLE`, Exit `1`).
- `make check-full`: **347 unit tests passed, 1 skipped** and **9/9 live QNX 8.0 QEMU integration tests passed** (`<10s` live 4-class drift detection, 10 consecutive dual-harvests with `0` false `UNSTABLE` verdicts, `100%` flaky-seed catch rate, and live `apply` -> `PASS` -> `undo` roundtrip).

## Honest limitations and next milestone

- **C fixtures on x86_64 QEMU only:** Version 1 targets deterministic C binaries inside x86_64 QEMU, not physical ARM64 boards.
- **No Rust `profraw` yet:** LLVM `profraw` parsing was left out of the hackathon MVP scope.
- **Deterministic runs required:** Multi-threaded timing jitter triggers a fail-closed `UNSTABLE` exit by design.
- **Next milestone:** Add LLVM `profraw` parsing, ARM64 board transports, and incremental lockfile updates.
