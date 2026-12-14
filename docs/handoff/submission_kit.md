# Submission kit: Cove (locked real-time coverage plans)

Solution ID: `SOL-04`.

## Product wedge

When you edit a `#ifdef __QNX__` block, Linux `gcov` (the GCC line coverage tool) skips that branch at compile time. Linux CI stays green while zero QNX lines run. Untested target code then ships without warning.

Existing tool `qshim` intercepts `/dev/*` paths to inject errors and replay I/O traces. It never proves which source lines ran.

Cove boots a 2.3 MB QNX 8.0 x86_64 IFS (Image File System, a bootable disk image) twice inside ephemeral QEMU (a software machine emulator). It reads real line counts through `/dev/coverage` (a native QNX user-space resource manager). Cove checks that both runs match, compares observed lines to `coverage.lock` (a checked-in baseline file), and prints a Terraform-style plan. It also writes an offline Light/Dark HTML report in under two seconds. Solo and small RTOS (real-time operating system) teams on QNX SDP 8.0 get board-free coverage checks on Linux.

## 180-second video beat sheet

Record at `1920x1080` with `110%` to `125%` zoom and notifications muted. Open directly on the live payoff with zero sign-in screens or slide decks. Stay in Dark Mode for the live run and cut dead air to `0.5s` to `1.2s`. Keep subtitle overlays under 60 characters so judges at `1.5x` to `2.0x` speed read every label fast.

### Beat 1 (`0:00` to `0:20`): Pain hook and live proof

Open on a split 1080p terminal at 120% zoom. On the left, Linux `gcov` passes green on `fixtures/hal_qnx.c` while `#ifdef __QNX__` lines 55 to 57 run 0 times.

On the right, run `PYTHONPATH=src python3 -m cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html out/live-report.html`. In under two seconds (about `0.9s` locally), Cove boots QNX 8.0 twice in QEMU. It flags `! fixtures/hal_qnx.c:57` (`never-hit-qnx-only`) and exits with code `1`.

- **Caption overlay:** `Linux CI passed. QNX line 57 ran 0 times. Cove caught it.`

### Beat 2 (`0:20` to `0:40`): Name, thesis, and architecture

Keep the CLI verdict on screen and slide in a four-box diagram. State the core line: "Meet Cove: Terraform-style coverage plans for QNX 8.0 CI."

Trace the flow left to right. The untouched C fixture (`fixtures/hal_qnx.c`) flushes counters to `/dev/coverage`. The server sends one CRC32-checked frame over `/dev/ser1` UART, and the host compares two runs to `coverage.lock`. Mention that opt-in fail-closed `vtnet` TCP ships pre-wired for `io-sock` images.

- **Caption overlay:** `Lock state in coverage.lock. Real hits from QNX 8.0.`

### Beat 3 (`0:40` to `1:40`): Zero-friction live demo

Show the live CLI plan from `build/cove-x86_64.ifs`: `[run 1/2] 21 hits`, `[run 2/2] 21 hits`, and all four drift symbols (`-` `:39`, `+` `:55`, `~` `:999`, `!` `:57`). Serve `out/live-report.html` in Dark Mode with `PYTHONPATH=src python3 -m cove serve --dir out --port 8765`. Note that live runs hide the `?demo=1` banner.

Highlight the Cove SVG logo, 4 KPI cards with the lockfile SHA-256 hash, zero-baseline bar chart, and 5 filter chips. Select a drift row to open the Source Drift Inspector on `fixtures/hal_qnx.c:57` with its copyable `cove` command.

Next, run `PYTHONPATH=src python3 -m cove plan --demo --demo-unstable --lock fixtures/coverage.lock --html out/unstable-report.html`. Note that `tests/integration/test_live_qemu.py` proves this same catch live on a `COVE_FLAKY_SEED=1` QNX IFS. Show `[UNSTABLE]`, Exit `1`, the 3 divergent lines (`:42`, `:44`, `:57`), the dimmed chart, and the permanent `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner. Close with atomic `cove apply` and `cove undo` for safe lockfile updates.

- **Caption overlay:** `Two QNX runs must match, or CI fails closed.`

### Beat 4 (`1:40` to `2:15`): Native target code proof

Zoom into `qnx_agent/coverage_resmgr.c` and `qnx_agent/collector_hooks.c` for 20 seconds. Highlight `ChannelCreate(0)`, `dispatch_create_channel`, `resmgr_attach("/dev/coverage")`, `message_attach`, `dispatch_block`, and `MsgReply` on the server. Pair them with `ConnectAttach`, `MsgSend`, and an `__attribute__((destructor))` autoflush on the client.

Explain why `__gcov_dump` writes `.gcda` bytes into `/dev/shmem` (flat RAM filesystem) with `GCOV_PREFIX_STRIP=99`. That avoids guest disk writes and keeps `fixtures/hal_qnx.c` free of Cove boilerplate.

Host `ntox86_64-gcov` decodes counts, while `-finstrument-functions` plus `ntox86_64-addr2line` stays wired behind the same frame format. Contrast Cove with `qshim`: `qshim` injects `/dev/*` faults for resilience tests, while Cove proves which QNX lines ran.

- **Caption overlay:** `Native QNX /dev/coverage IPC. Zero kernel changes.`

### Beat 5 (`2:15` to `2:45`): Measured results and core metric

Show the measured scorecard from `main`. Before Cove: `0%` of `#ifdef __QNX__` drops fail Linux CI, and cloud runners lack physical boards. After Cove: `347` unit tests pass (`1` skipped high-FD guard) and `9/9` live QNX 8.0 QEMU tests pass.

Live QEMU runs confirm `100%` detection of all 4 drift classes under `10s`. They also confirm `0` false `UNSTABLE` verdicts across `10` consecutive dual-harvests (`20` boots) and `100%` catch rate on `COVE_FLAKY_SEED=1`.

Name the core ratio metric (One Metric That Matters, or OMTM): checked QNX target lines per CI run divided by total QNX target lines changed. State plainly that these numbers come from Cove's reproducible C fixtures, not customer deployments.

- **Caption overlay:** `347 unit tests. 9/9 live QEMU tests. Zero boards needed.`

### Beat 6 (`2:45` to `3:00`): Vision and call to action

Show the Dark Mode HTML report beside the CLI summary. Name the next milestone: LLVM `profraw` (Rust and Clang profile data) parsing, ARM64 board transports, and incremental lockfile updates. End with three clear steps: clone Cove, run `make demo-smoke` in under two seconds, or inspect `out/report.html?demo=1`.

- **Caption overlay:** `Stop shipping untested QNX code. Run make demo-smoke.`

## `?demo=1` deterministic fallback

If live QEMU stalls or a machine lacks QNX SDP 8.0, Cove never fakes a green pass. Cove runs two explicit paths with the same JSON schemas, CLI classes, and HTML templates.

- **Path A (live QNX 8.0 execution):** Cove boots `build/cove-x86_64.ifs` (2.3 MB) twice inside `qemu-system-x86_64 -cpu max -m 256 -nographic -no-reboot`. Each boot dumps `.gcda` counters into `/dev/shmem` and sends them through `/dev/coverage` (`ChannelCreate`, `resmgr_attach`, `message_attach`, `MsgSend`, `MsgReply`). The server streams one CRC32-checked base64 frame over `/dev/ser1` UART in about `0.9s` to `2s` for two boots. Host `ntox86_64-gcov` decodes counts, compares both runs to `coverage.lock`, and writes the CLI diff and offline HTML report. Opt-in `--transport tcp` (`virtio-net-pci` plus `dlopen("libsocket.so.4")`) ships pre-wired for `io-sock` images and fails closed (`ERR_TCP_TRANSPORT`, Exit `2`) on the minimal IFS.
- **Path B (disclosed `?demo=1` fixture mode):** Cove reads checked-in QNX 8.0 fixtures (`fixtures/harvest_run1.json`, `fixtures/harvest_run2.json`, `fixtures/harvest_run2_unstable.json`, and `fixtures/coverage.lock`) through the same reconciler. It renders `out/report.html?demo=1` with a permanent `DEMO MODE: CACHED QNX 8.0 FIXTURE` banner and a copyable replay command.
- **Graceful failure checks:** If QEMU hits its 15-second boot timeout, `/dev/ser1` drops bytes, CRC32 fails, or `--transport tcp` can't connect, Cove prints the exact error code. It reaps child processes cleanly, exits non-zero, and prints the `?demo=1` command instead of faking a pass. The HTML report inlines all CSS, JS, and SVG with zero external requests, so HTTP 429 errors can't break report views.

### Reproducible 10-second smoke checks

1. **Cached demo check (no QNX SDP required, under two seconds):**

   ```bash
   make demo-smoke
   ```

   Or run the CLI directly:

   ```bash
   PYTHONPATH=src python3 -m cove plan --demo --lock fixtures/coverage.lock --html out/report.html
   ```

   This checks all four drift classes plus `UNSTABLE` (Exit `1`) and writes `out/report.html`.

2. **Live warm-IFS check (under two seconds locally, under 10 seconds OMTM budget):**

   ```bash
   PYTHONPATH=src python3 -m cove plan --ifs build/cove-x86_64.ifs --lock fixtures/coverage.lock --html out/live-report.html
   ```

   This boots `build/cove-x86_64.ifs` twice, checks Harvest 1 equals Harvest 2, and prints the four seeded fixture drifts (Exit `1`).

### Three-tier live demo fallback

| Tier | Setup | When to use |
| --- | --- | --- |
| Tier 1 (static report URL) | Hosted offline HTML report with `?demo=1` disclosed and saved CI logs | Default safe fallback if local hardware stalls |
| Tier 2 (local server + live QEMU) | `PYTHONPATH=src python3 -m cove serve --dir out --port 8765` on Linux with `qemu-system-x86_64` | Primary live demo path |
| Tier 3 (pre-recorded 1080p video) | Offline 1080p MP4 at `110%` to `125%` zoom with notifications muted and captions active | Network or live machine outage |

### Submission readiness hygiene

- **Done on `main`:** Root `LICENSE` (MIT), clean Git history (zero `.env`, zero `*.lic`, zero private keys), updated `README.md`, and green `make check-fast`, `make demo-smoke`, and `make check-full`.
- **Left before freeze (`2026-12-15T19:00:00+00:00`):** Record the 3-minute 1080p Dark Mode video and `docs/assets/cove-hero.gif`. Fill the two Quick Links in `README.md`, test every URL in an incognito browser, and upload the Devpost draft at least two hours early.

## Top 3 judge Q&A defenses

### Q1: "Isn't this just like Linux `gcov`/`lcov` or `qshim`?"

In `fixtures/hal_qnx.c`, lines 55 to 57 sit inside `#ifdef __QNX__`. Linux `gcov` skips them at compile time and prints green while zero QNX lines run.

Likewise, `qshim` interposes `/dev/*` paths with `_RESMGR_FLAG_BEFORE` to inject errno faults and replay device traces. That tests fault resilience, not source line execution. Cove serves solo and small RTOS teams on QNX 8.0 x86_64 QEMU without physical boards. It runs a native `/dev/coverage` resource manager and compares target hits to `coverage.lock` in one declarative plan.

### Q2: "How does this scale to 100,000 concurrent users?"

Name the real bottleneck first: when one host boots `qemu-system-x86_64` and drains `/dev/ser1` synchronously, thousands of parallel pull requests stall it fast.

To scale, pull-request webhooks push jobs into an async queue backed by stateless autoscaled QEMU worker pools. Workers pull immutable QNX IFS layers from regional cache and stream compact frames over `vtnet` TCP on `io-sock` images. The `coverage_resmgr.c` binary already loads `libsocket.so.4` dynamically for `--transport tcp`, so it needs no rebuild. Small `coverage.lock` JSON diffs and static HTML reports hit object storage, so the coordinator stays thin.

### Q3: "What did you actually build versus calling an off-the-shelf tool or API?"

We built five custom deterministic components rather than wrap a viewer.

1. Native C `/dev/coverage` QNX 8.0 resource manager (`qnx_agent/coverage_resmgr.c`) built with `ChannelCreate`, `dispatch_create_channel`, `resmgr_attach`, `message_attach`, `dispatch_block`, and `MsgReply`, plus `dlopen("libsocket.so.4")` TCP export in a 2.3 MB `mkifs` image (`qnx_agent/cove.build`).
2. Zero-guest-disk target collector (`qnx_agent/collector_hooks.c`) built with `ConnectAttach`, `MsgSend`, an `__attribute__((destructor))` autoflush, and `/dev/shmem` `__gcov_dump` (`GCOV_PREFIX_STRIP=99`), plus a `-finstrument-functions` and `ntox86_64-addr2line` fallback (`src/cove/symbolizer.py`).
3. Ephemeral QEMU runner and CRC32 frame parser (`src/cove/runner.py`) with a 15-second boot timeout, child process reaping, and fail-closed `ERR_TCP_TRANSPORT` checks.
4. Dual-harvest reconciler (`src/cove/planner.py`) and `coverage.lock` store (`src/cove/lockfile.py`) with `UNSTABLE` fail-closed verdicts, four drift classes (`-`, `+`, `~`, `!`), and atomic `apply` and `undo`.
5. Offline Light/Dark HTML5 report (`src/cove/render.py`) with inline Cove SVG branding, a zero-baseline bar chart, a keyboard-navigable Source Drift Inspector, and the disclosed `?demo=1` fixture mode.

## Root landing page alignment

The live repository landing page lives at [README.md](../../README.md) and stays aligned with this kit. Before Devpost submission, fill the two `[TBD]` rows in `README.md` Quick Links (`3-minute demo video (1080p)` and `docs/assets/cove-hero.gif`) and test every link in an incognito browser.

### Judge compliance checklist

- **Runtime SDK in critical path:** QNX SDP 8.0 (`qcc`, `mkifs`, `ntox86_64-gcov`, `ChannelCreate`, `resmgr_attach`, `message_attach`, `MsgSend`, `MsgReply`) runs on every live plan.
- **App Check and auth:** Not required. Cove runs locally with zero cloud auth and zero external runtime requests.
- **Platform preference:** Targets x86_64 QEMU on Linux with zero physical hardware required.
- **Open-source license:** Root [LICENSE](../../LICENSE) uses MIT.
- **Video length:** Scripted for 180 seconds (`3:00`) at `1920x1080` and `110%` to `125%` zoom.
