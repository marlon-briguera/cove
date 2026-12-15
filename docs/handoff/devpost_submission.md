# Devpost submission copy: Cove

Copy each block below into the matching Devpost form field.

## Project name

```text
Cove
```

## Tagline (108 characters)

```text
Terraform-style coverage plans for QNX 8.0 CI. Catch untested #ifdef __QNX__ branches in QEMU under 2 seconds.
```

## Built with

```text
qnx-sdp-8.0, c, python, qemu, gcov, html5, css3, javascript, playwright, pytest, gnu-make
```

## Try it out links

- **Public code repo:** `[PASTE YOUR GITHUB OR GITLAB REPO URL]`
- **3-minute demo video:** `[PASTE YOUR YOUTUBE UNLISTED OR PUBLIC URL]`
- **Two-second smoke check (no QNX SDP needed):** Run `make demo-smoke`, then open `out/report.html?demo=1`.

---

## Project story (paste into Devpost "About the project" Markdown box)

### Inspiration

When you edit a `#ifdef __QNX__` error handler, Linux `gcov` (the GCC line coverage tool) skips that branch at build time. Linux CI prints green while zero QNX lines run. Untested target code then ships with no alert.

Existing QNX tool `qshim` wraps `/dev/*` paths with `_RESMGR_FLAG_BEFORE` to inject faults and replay I/O traces. That tests fault paths, not if source lines ran. Small RTOS (real-time operating system) teams lack real QNX boards on cloud CI runners. They need a fast, board-free check on Linux to prove which QNX lines ran on each pull request.

### What it does

Cove brings Terraform-style coverage plans to QNX 8.0 x86_64 CI.

With one command, Cove boots a 2.3 MB QNX 8.0 x86_64 IFS (Image File System, a bootable disk image) twice in QEMU (a machine emulator). Each run reads real line hit counts from an untouched C test file (`fixtures/hal_qnx.c`) through a native `/dev/coverage` server.

Cove checks that Run 1 and Run 2 match line for line. If the two runs differ, Cove prints `UNSTABLE`, hides the diff chart, and exits with code `1`. Flaky tests can't sneak in as green builds.

When both runs match, Cove compares hit counts to `coverage.lock` (a saved baseline file) and marks four drift types:

- `-` `newly-uncovered`: an expected line dropped to zero hits.
- `+` `covered-but-expected-zero`: a line expected silent ran on target.
- `~` `stale`: a locked line left the source file.
- `!` `never-hit-qnx-only`: a `#ifdef __QNX__` line has zero hits on target.

Each run prints a Terraform-style CLI diff and writes one offline Light/Dark HTML5 report (`out/live-report.html`). The file has zero web calls. It holds the Cove SVG mark, 4 KPI cards with the lock hash, a zero-base bar chart, filter chips, and a Source Drift Inspector. After a clean run, `cove apply` updates `coverage.lock` in `.scratch/` and `cove undo` restores the old file fast.

If you don't have QNX SDP 8.0 on your host, run `make demo-smoke` in under two seconds. It reads saved QNX 8.0 data and renders `out/report.html?demo=1` with a bold `DEMO MODE: CACHED QNX 8.0 FIXTURE` top bar.

### How we built it

We built five custom parts from scratch with QNX SDP 8.0 in the core path:

1. **Native `/dev/coverage` QNX 8.0 server (`qnx_agent/coverage_resmgr.c`):** Written in C with `ChannelCreate(0)`, `dispatch_create_channel`, `iofunc_func_init`, `resmgr_attach`, `message_attach`, `dispatch_block`, and `MsgReply`. It holds chunks in 64 KiB of RAM, signs a CRC32 frame, and streams bytes over `/dev/ser1` UART in under two seconds for two boots. An opt-in `--transport tcp` mode loads `libsocket.so.4` through `dlopen` for `io-sock` images and fails closed on the minimal IFS.
2. **Zero-disk target hooks (`qnx_agent/collector_hooks.c`):** Uses `ConnectAttach`, `MsgSend`, and an `__attribute__((destructor))` autoflush hook so `fixtures/hal_qnx.c` needs zero Cove code. Setting `GCOV_PREFIX=/dev/shmem` and `GCOV_PREFIX_STRIP=99` writes `.gcda` bytes straight to flat RAM with zero disk writes. A `-finstrument-functions` plus `ntox86_64-addr2line` path shares the same wire format.
3. **Ephemeral QEMU runner and frame parser (`src/cove/runner.py`, `src/cove/symbolizer.py`):** Runs `qemu-system-x86_64 -cpu max -m 256 -nographic -no-reboot` with `shell=False`, a 15-second limit, clean child cleanup, CRC32 checks, and `ntox86_64-gcov` host line lookup.
4. **Dual-run drift engine and lock store (`src/cove/planner.py`, `src/cove/lockfile.py`):** Checks Run 1 against Run 2 (`UNSTABLE`, Exit `1`), sorts all four drift types, and keeps `coverage.lock` clean for Git diffs.
5. **Offline Light/Dark HTML5 report (`src/cove/render.py`):** Writes one HTML file with inline CSS, JS, and SVG, strong contrast, 320px phone reflow, and full keyboard nav.

### Challenges we ran into

- **No `<gcov.h>` or `-lgcov` on `$QNX_TARGET`:** QNX SDP 8.0 drops `libgcov.so` and `<gcov.h>` from target paths. We added `extern void __gcov_dump(void);` in C and linked the host cross-compiler's `libgcov.a` right into the test binary.
- **Flat `/dev/shmem` RAM store rejects `mkdir()`:** Stock `libgcov` tries to build nested host paths and fails with `ENOSYS` in `/dev/shmem`. Setting `GCOV_PREFIX=/dev/shmem` and `GCOV_PREFIX_STRIP=99` writes `/dev/shmem/hal_qnx.gcda` flat with zero disk I/O.
- **Fast boot vs network stack weight:** Full `pci-server`, `slogger2`, `random`, and `io-sock` stacks slowed boot time. The 2.3 MB IFS defaults to `/dev/ser1` UART so two boots finish in about `0.9s` locally. Opt-in `dlopen("libsocket.so.4")` TCP stays ready and fails closed when `io-sock` is absent.
- **Untouched target C test file:** Any edit inside `fixtures/hal_qnx.c` would shift line numbers locked in `coverage.lock`. An `__attribute__((destructor))` hook in `collector_hooks.c` flushes on exit so the test file stays pure C.

### Accomplishments that we're proud of

- **Sub-two-second live dual QNX 8.0 boots:** Two real QEMU boots, `/dev/coverage` IPC, `/dev/shmem` gcov flush, `ntox86_64-gcov` lookup, and HTML output finish in `0.9s` to `2s` on Linux.
- **Strong test suite on `main`:** `347` unit and Playwright UI tests pass (`1` skipped high-FD guard), and `9/9` live QNX 8.0 QEMU tests pass. Live QEMU checks prove `100%` 4-class drift catch under `10s`, plus `0` false `UNSTABLE` exits across `10` straight dual-runs (`20` boots). They also catch `100%` of `COVE_FLAKY_SEED=1` flakes and pass a live `apply` to `PASS` to `undo` cycle.
- **Honest scope:** Every number here comes from Cove's fixed C test files on QNX SDP 8.0 x86_64 QEMU, never fake live user data. Cached demo views always show a bold top bar.

### What we learned

- QNX 8.0 user-space servers (`resmgr_attach` plus `message_attach` on one channel) let POSIX `open`/`write` calls and direct `MsgSend` IPC share one tiny RAM buffer with zero kernel edits.
- Dual-run checks turn coverage from a weak percent bar into a real CI guard. Two matching runs catch flaky tests before a bad diff wastes an engineer's time.

### What's next for Cove

- **LLVM `profraw` support** for Rust and Clang builds on QNX 8.0.
- **ARM64 board transports** over `io-sock` TCP beside x86_64 QEMU CI pools.
- **Partial `coverage.lock` updates** scoped to changed files on large repos.
