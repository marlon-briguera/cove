# Submission Kit — Chalkline: Locked Real-Time Coverage Plans (`SOL-04`)

**Positioning Wedge:** A team edits a `#ifdef __QNX__` block, runs Linux `gcov` (the GCC coverage tool), and sees a green build. That Linux run never executes the QNX-only branch, so dead target code ships silently. Existing tool `qshim` intercepts `/dev/*` device paths for fault replay, but it never proves which source lines ran. Chalkline boots your QNX 8.0 x86_64 IFS (boot image file system) inside QEMU (a machine emulator) and reads real line counts. It compares those observed lines against `coverage.lock` (a saved baseline file) and prints a Terraform-style drift plan. Solo and small RTOS (real-time operating system) teams on QNX SDP 8.0 get board-free checks on Linux workstations.

## 180-Second Video Beat Sheet
1. 0:00-0:20 | Visceral Pain Hook + Live Proof (No Slides): Open directly on a split terminal at 120% zoom with bold muted captions. On the left, a pull request edits a `#ifdef __QNX__` recovery branch while Linux `gcov` (a GCC tool counting executed C lines) prints a green pass. On the right, run `cove plan` against QNX 8.0 (a microkernel real-time operating system) inside QEMU (a software machine emulator). Within five seconds, Cove prints red diff lines flagging `never-hit QNX-only` and exits with code 1. Caption overlay: 'Linux CI stayed green. QNX recovery code ran 0 times. Cove caught it in 5 seconds.'
2. 0:20-0:40 | Name, Positioning Wedge & 1-Glance Architecture: Keep the terminal visible and slide a clean single-row diagram below it. State the name: 'Meet Cove — Terraform-style coverage plans for QNX 8.0 CI.' Show the four-box flow: a seeded C binary in a QNX 8.0 IFS (Image File System, a bootable disk image) sends hits to `/dev/coverage` (a native QNX user-space device server), exports data over `/dev/ser1` (virtual serial port) or `vtnet` (virtual Ethernet), and diffs against `coverage.lock` (a checked-in baseline file). Caption overlay: 'Desired state in coverage.lock. Observed state inside real QNX 8.0.'
3. 0:40-1:40 | Zero-Friction Golden Path Live Demo: Run the pre-seeded command with zero login or splash screen. Watch QEMU boot the minimal x86_64 QNX 8.0 IFS and execute the fixed C test suite twice to verify identical hits. Show `cove plan` classify four concrete drifts: `newly-uncovered`, `covered-but-expected-zero`, `stale`, and `never-hit QNX-only`. Trigger a simulated flaky run and show Cove print `UNSTABLE` and fail closed with exit code 1. Open the generated self-contained HTML report in the browser, highlighting the exact red C lines and the clearly labeled `?demo=1` fixture badge. Caption overlay: 'Two harvests agree, or CI fails closed.'
4. 1:40-2:15 | Technical Deep-Dive & QNX 8.0 Critical-Path Proof: Zoom into `resmgr_coverage.c` for 15 seconds. Highlight `ChannelCreate` and `MsgReceive` (native QNX synchronous message-passing calls) receiving live hits inside the `/dev/coverage` resource manager without touching kernel space. Explain the timeboxed `__gcov_dump` (GCC counter flush) harvest path and the automatic `-finstrument-functions` (compiler entry/exit hook) plus host `addr2line` (binary address-to-line mapper) fallback. Contrast Cove with `qshim` (a QNX `/dev/*` fault-injection and trace-replay tool): `qshim` breaks devices, while Cove proves which QNX source lines executed. Caption overlay: 'Native QNX message passing. Zero kernel hacks.'
5. 2:15-2:45 | Measured Validation, Ratio OMTM & Viability: Display a stark before-and-after scorecard measured on our deterministic C fixture suite. Before Cove: 0% of QNX-only `#ifdef __QNX__` regressions caught by Linux CI, and $0 hardware board access in standard cloud runners. After Cove: 100% of seeded QNX-only drops and unstable harvests caught in x86_64 QEMU before merge. Name our ratio OMTM (One Metric That Matters): verified QNX-only lines checked per CI run divided by total QNX-only lines changed. Note honestly that these numbers come from our reproducible C fixtures, not claimed customer deployments. Caption overlay: 'Built for solo and small RTOS teams on standard Linux CI.'
6. 2:45-3:00 | Vision, Next Milestone & Call to Action: Show the clean HTML report beside the CLI summary. State the next milestone: add Rust and LLVM `profraw` (compiler profile data) parsing plus physical target transports after x86_64 QEMU. End on a crisp screen with three actions: clone Cove, run the 10-second smoke check, or inspect the `?demo=1` static report. Caption overlay: 'Cove: stop shipping untested QNX branches. Try the 10-second check today.'

## `?demo=1` Deterministic Fallback
Concrete example first: if live QEMU boot stalls on a judge's laptop or a CI network drops, Cove never hides the failure behind fake green output. Cove runs two explicit paths that share identical JSON schemas, CLI plan categories, and HTML report templates. Path A (Live Real-QNX Execution): boots `build/cove-x86_64.ifs` inside `qemu-system-x86_64`, runs the seeded C fixture twice, collects hits through the native `/dev/coverage` resource manager via `ChannelCreate` and `MsgReceive`, exports bytes over `/dev/ser1` or `vtnet` TCP, reconciles both harvests against `coverage.lock`, and writes the CLI diff and HTML report. Path B (Disclosed `?demo=1` Deterministic Fixture Mode): reads checked-in QNX 8.0 harvest fixtures (`fixtures/harvest_run1.json`, `fixtures/harvest_run2.json`, `fixtures/coverage.lock`) through the exact same reconciler and renders `report.html?demo=1` with a permanent top banner reading `DEMO MODE: CACHED QNX 8.0 FIXTURE`. Graceful timeout and 429 handling: if QEMU exceeds its 15-second boot timeout, `/dev/ser1` drops bytes, `vtnet` refuses connection, or any external asset returns HTTP 429, Cove prints the exact error code, exits non-zero in live CI, and prints the explicit command to inspect the disclosed `?demo=1` fixture instead of mocking a live pass. Reproducible 10-second smoke checks: (1) cached check `python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html` finishes in under 2 seconds and asserts all four drift classes plus `UNSTABLE`; (2) live warm-IFS check `python3 -m cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --timeout 15` finishes in under 10 seconds and asserts Harvest 1 equals Harvest 2. Three-Tier Live Demo Fallback: Tier 1 (Cloud URL) opens the hosted static HTML report with `?demo=1` disclosed and links to a real CI build log; Tier 2 (Localhost Dev Server) runs `python3 -m cove serve --port 8080` alongside local `qemu-system-x86_64` on the Linux workstation; Tier 3 (Pre-Recorded 1080p Video) plays an offline MP4 captured at 110-125% zoom with Do Not Disturb active and captions on. Deadline-relative execution hygiene (72h remaining, 18.0h build cap, 6.0h 25% reserve): freeze features at Hour 18 of active work (no later than T-12h), freeze artifacts inside the 6.0h reserve, keep steady milestone commits instead of one final dump, scrub Git history for QNX license files or personal PII, test every submission URL in an incognito browser, add the root `LICENSE` file, and upload a complete Devpost draft at least 2 hours before the 2026-12-15T19:00:00+00:00 deadline.

## Top 3 Judge Q&A Defenses
- Q1 — 'Isn't this just like Linux gcov/lcov or qshim?' Concrete example first: a `#ifdef __QNX__` IPC error handler never compiles under Linux `gcov` (GCC's line counter), so Linux CI reports green while zero QNX lines execute. Likewise, `qshim` interposes `/dev/*` to inject errno faults and replay device traces, which tests resilience rather than source coverage. Cove targets solo and small embedded teams running QNX 8.0 inside x86_64 QEMU CI without physical boards. Our zero-setup wedge is declarative coverage reconciliation: Cove runs a native `/dev/coverage` QNX resource manager and diffs observed target hits against `coverage.lock` in one Terraform-style plan.
- Q2 — 'How does this scale to 100,000 concurrent users?' Name the exact synchronous bottleneck first: booting an x86_64 QEMU VM and draining `/dev/ser1` (virtual serial) on one host stalls immediately when thousands of pull requests arrive together. To scale, we decouple pull-request webhooks into an asynchronous job queue feeding stateless ephemeral QEMU worker pools across autoscaled CI nodes. Workers pull immutable QNX IFS (bootable disk image) layers from a regional edge cache and stream compact coverage payloads over `vtnet` (virtual Ethernet) TCP instead of serial I/O. Only small `coverage.lock` diffs and static HTML reports hit object storage, keeping the coordinator thin and horizontally scalable.
- Q3 — 'What did you actually build versus calling an off-the-shelf tool or API?' We built five custom deterministic components rather than wrapping a viewer. First, we wrote the native C `/dev/coverage` QNX 8.0 resource manager using `ChannelCreate` and `MsgReceive` (synchronous QNX message passing) inside a custom `mkifs` x86_64 boot image. Second, we built the timeboxed `__gcov_dump` collector and the `-finstrument-functions` plus host `addr2line` symbolization fallback. Third, we built the dual-harvest agreement check that fails closed with `UNSTABLE` when two runs diverge. Fourth, we engineered the `coverage.lock` schema and four-class drift engine (`newly-uncovered`, `covered-but-expected-zero`, `stale`, `never-hit QNX-only`). Fifth, we built the zero-dependency HTML report and disclosed `?demo=1` fixture harness.

## Conversion README Draft

# Cove

Coverage plans for QNX 8.0 CI.

![Cove CLI catching an untested QNX branch inside QEMU](./docs/assets/cove-hero.gif)
*(Replace placeholder with 1080p terminal + HTML report hero GIF during the 6.0h artifact reserve.)*

## Quick Links

| Resource | Link |
| --- | --- |
| Live Static Report (`?demo=1` disclosed fixture) | `[TBD: add static report URL before submission]` |
| 3-Minute Demo Video (1080p) | `[TBD: add video URL before submission]` |
| Source Repository | `[TBD: add public Git URL before submission]` |
| Optional QNX 8.0 Codelab / Tutorial | `[TBD: add codelab URL if targeting Best Codelab prize]` |

## Why Cove Exists

An engineer edits a `#ifdef __QNX__` error handler, Linux CI passes, and that QNX branch ships with zero test execution. Linux `gcov` (a GCC tool that counts executed C lines) cannot compile or run QNX microkernel paths. Cove solves this gap with declarative coverage reconciliation inside QNX 8.0 (a microkernel real-time operating system) under x86_64 QEMU (a software machine emulator).

| Workflow | Linux `gcov` Proxy | Cove on QNX 8.0 QEMU |
| --- | --- | --- |
| `#ifdef __QNX__` branches executed | 0% (skipped at compile time) | 100% of seeded fixture branches harvested on target |
| Expected-zero regression check | Manual log review | Automatic `covered-but-expected-zero` diff against `coverage.lock` |
| Flaky test detection | Silent overwrite | Dual-harvest check exits 1 with `UNSTABLE` on mismatch |
| Hardware board required in CI | None | None (runs on x86_64 QEMU on Linux runners) |
| Output format | Static HTML percentages | Terraform-style CLI plan, exit codes, and standalone HTML report |

*Measurement disclosure: values above reflect Cove's deterministic C test fixtures under QNX SDP 8.0 x86_64 QEMU, not external production telemetry.*

## How Cove Differs from `qshim`

`qshim` interposes `/dev/*` paths to inject errors, add delays, and replay traces. Cove does not inject faults or replay I/O traces. Cove hosts a native `/dev/coverage` resource manager (a user-space QNX device server) to harvest executed code lines and reconcile them against `coverage.lock` (a checked-in baseline file).

## Architecture

```mermaid
flowchart LR
    A["Seeded C Test Binary (QNX 8.0 x86_64 IFS)"] -->|"ChannelCreate / MsgReceive"| B["/dev/coverage Resource Manager"]
    B -->|"/dev/ser1 UART or vtnet TCP"| C["Host Dual-Harvest Collector"]
    D["coverage.lock (Desired State)"] --> E["Cove Plan Engine"]
    C -->|"Harvest 1 == Harvest 2"| E
    E -->|"Exit 0 / Exit 1 (UNSTABLE or Drift)"| F["Terraform-Style CLI Diff"]
    E --> G["Self-Contained HTML Report (+ ?demo=1 Fixture Mode)"]
```

## QNX 8.0 Technologies in the Critical Path

- **Native `/dev/coverage` Resource Manager**: Runs in QNX user space so coverage collection never modifies the microkernel (the tiny OS core isolating drivers and services).
- **`ChannelCreate` and `MsgReceive` IPC**: Moves coverage hits synchronously between test binaries and `/dev/coverage` using native QNX Inter-Process Communication.
- **Custom x86_64 IFS Boot Image**: Uses `mkifs` (the QNX image builder) from QNX SDP 8.0 (the official QNX compiler and runtime kit) to start `/dev/coverage` and run seeded fixtures headless in QEMU.
- **Deterministic Harvest Fallback**: Runs `__gcov_dump` (GCC's counter flush) first, with a pre-wired `-finstrument-functions` (compiler entry/exit hook) plus host `addr2line` (binary address-to-line mapper) fallback.

## Reproducible Setup

### Prerequisites

- Linux x86_64 host with `qemu-system-x86_64` and Python 3.11+.
- QNX SDP 8.0 installed locally (keep license files outside Git).

### Environment Configuration (`.env.example`)

```dotenv
# Copy to .env and fill local paths. Never commit .env or QNX license files.
QNX_HOST=/path/to/qnx800/host/linux/x86_64
QNX_TARGET=/path/to/qnx800/target/qnx
COVE_TRANSPORT=ser1
COVE_QEMU_BIN=qemu-system-x86_64
COVE_DEMO_MODE=0
```

### 10-Second Smoke Checks

1. **Disclosed Cached Demo Check (no QNX SDP required, <2s):**

```bash
python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html
```

Open `out/report.html?demo=1` to inspect the exact UI schema with a visible `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner.

2. **Live QNX 8.0 QEMU Check (<10s on pre-built IFS):**

```bash
source /path/to/qnx800/qnxsdp-env.sh
./scripts/build_ifs.sh
python3 -m cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html out/report.html
```

## Judging & Compliance Checklist

- **Runtime SDK in critical path**: QNX SDP 8.0 (`qcc`, `mkifs`, `ChannelCreate`, `MsgReceive`) executes on every live run.
- **App Check / Auth**: Not required; Cove runs locally with no cloud auth.
- **Platform preference**: Targets x86_64 QEMU with zero physical hardware required.
- **Open-source license**: Add root `LICENSE` (MIT or Apache-2.0) before submission freeze.
- **Video length**: Scripted for 180 seconds (3:00).

## Honest Limitations & Next Milestone

- **C fixtures on x86_64 QEMU only**: Version 1 supports deterministic C binaries inside x86_64 QEMU, not physical Raspberry Pi boards.
- **No Rust `profraw` yet**: Rust and LLVM profile parsing was cut to fit the 18.0-hour build cap.
- **Deterministic test order required**: Non-deterministic multi-threaded timings trigger fail-closed `UNSTABLE` exits by design.
- **Next milestone**: Add LLVM `profraw` parsing, ARM64 board transports, and incremental lockfile updates.
