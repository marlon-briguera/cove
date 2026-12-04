# Pitfalls & Workarounds

Append-only log of non-obvious failures, environment gotchas, and verified workarounds. Workers scan relevant `[scope]` headings before coding.

<!-- Format:
## [<scope>] <Short title> (<YYYY-MM-DD>)
- **Symptom:** ...
- **Root Cause:** ...
- **Workaround:** ...
-->

## [tests] Fresh worktree lacks `.scratch/`, so pytest basetemp fails (2026-12-04)
- **Symptom:** every test errors at setup with
  `FileNotFoundError: .../.scratch/pytest` before collection of any assertion.
- **Root Cause:** `pyproject.toml` sets `--basetemp=.scratch/pytest`, but
  `.scratch/` is gitignored and a new worktree does not get it from checkout.
- **Workaround:** `mkdir -p .scratch` once per worktree before `make check-fast`.

## [fixtures] Hand-written gcov counts drift from real gcc output (2026-12-04)
- **Symptom:** reviewer flagged that `fixtures/harvest_run*.json` carried
  invented counts (every line 1, `57: 2` on the flaky run) instead of what gcc
  actually records.
- **Root Cause:** `gcov` does not instrument blank lines, declarations without
  initialisers, or structural braces the way a naive "executable line" list
  suggests. Library functions (`hal_post`) and `hal_trace` get call counts
  above 1, and the closing `}` of an instrumented function carries a count too.
- **Workaround:** verify any cached harvest with
  `gcc -D__QNX__ --coverage -O0 hal_qnx.c -o hal && ./hal && gcov -o hal-hal_qnx hal_qnx.c`
  inside `.scratch/`, then delete `.scratch/gcov/`. Line 13/49 are never
  instrumented, 24/32/37/39 are instrumented but 0, and line 45 (closing brace)
  carries a count that the scanner classifies as non-executable — so the harvest
  JSON should omit 13/49/45 while keeping the 0s.

## [planner] Source discovery must exclude the lockfile's own stale file (2026-12-04)
- **Symptom:** adding `*.c` discovery alone still returned `PASS` for a file
  that existed in the harvest but had been deleted from disk, because discovery
  only listed files present on disk.
- **Root Cause:** the scan list was `discovered ∪ harvest ∪ lock`, but only
  discovered paths were normalized; a stale key could slip in unvalidated.
- **Workaround:** normalize every declared path through `_relative()` (rejects
  absolute and `..` keys) and union it with the discovery list before reading.

## [make] `demo-smoke` cannot be a bare CLI call, because DRIFT exits 1 (2026-12-04)
- **Symptom:** `make demo-smoke` failed with `Error 1` even though the plan
  printed the correct 4 drift classes and `UNSTABLE`.
- **Root Cause:** the seeded demo harvest is *supposed* to drift, so
  `python3 -m cove plan --demo` legitimately exits `1`; make treats any
  non-zero recipe status as failure.
- **Workaround:** the `demo-smoke` recipe captures the status, asserts it is
  exactly `1`, greps the four class names, then re-runs `--demo-unstable` and
  asserts `UNSTABLE` + exit `1`. Never "fix" drift by making the demo exit 0.

## [cli] `apply` accepts DRIFT, refuses only UNSTABLE (2026-12-04)
- **Symptom:** an `apply --demo` that reconciles the fixture against the
  checked-in lock always sees DRIFT (line 57 is seeded), so a `verdict != PASS`
  guard made `apply` impossible.
- **Root Cause:** `apply` exists to promote the *stable observed harvest*; drift
  against the old lock is the normal reason to apply.
- **Workaround:** refuse only `verdict == "UNSTABLE"` (both runs must agree);
  any stable harvest may become the new baseline.

## [cli] `main()` must return, not raise, on bad argv (2026-12-04)
- **Symptom:** `main(["bogus"])` raised `SystemExit` instead of returning `2`,
  breaking the documented `main(argv) -> int` contract and any in-process caller.
- **Root Cause:** `argparse.ArgumentParser` calls `sys.exit()` on help/usage
  errors; storing `main` as a `[project.scripts]` entry point relies on the
  return value, not an exception (the console wrapper calls `sys.exit(main())`).
- **Workaround:** subclass `ArgumentParser` and raise a private `_UsageExit`,
  caught in `main()` and converted to the `status` int (`--help` -> 0,
  bad args -> 2). Never touch the process-wide `SystemExit` in library code.

## [render] HTML report temp file inherits `mkstemp` 0600 (2026-12-04)
- **Symptom:** a generated `out/report.html` was `-rw-------`, unreadable by a
  shared CI user or a static server running as another account.
- **Root Cause:** `tempfile.mkstemp` creates the file with mode `0600` by
  design; `os.replace` keeps that mode on the destination.
- **Workaround:** after writing, `chmod` the temp file to `0o666 & ~umask`
  before `os.replace`, so the report gets ordinary artifact permissions while
  staying atomically published and never written to `/tmp`.

## [cli] `--html` pointing at `--lock` truncates the baseline (2026-12-04)
- **Symptom:** Sol 6.2 review finding #1 — `plan --lock X --html X` reconciled
  fine, then wrote the report *over* the lockfile; the lock was gone.
- **Root Cause:** the renderer is told nothing about which paths are inputs; the
  write happened after the read with no guard.
- **Workaround:** compare `Path(html).resolve()` against the resolved `--lock`
  (and `--file`) *before* reconciling; mismatch -> exit `2`, inputs untouched.
  Use `resolve()` so `nested/../coverage.lock` is caught too.

## [render] Copyable HTML commands were hard-coded, not replayable (2026-12-04)
- **Symptom:** the report told users `cove apply --demo --lock
  fixtures/coverage.lock` even when they selected another `--lock`, and long
  button labels lost the real trailing args.
- **Root Cause:** command strings were folded inline; `result.files` was never
  consulted for per-file buttons.
- **Workaround:** build every command with `shlex.join([...])` (proper quoting of
  spaces/quotes) **before** `html.escape`, thread the selected `lock_path` into
  `render_html`, and emit one `cmd-file-<i>` block for each `result.files` row.

## [cli] Writing the report after printing its path hides failures (2026-12-04)
- **Symptom:** a disk-full `os.replace` printed `HTML report: ...` and
  `Exit 1` first, then `cove: error: disk full` — success advertised before it
  existed.
- **Root Cause:** `print(render_cli(...))` ran before `_atomic_write_text`.
- **Workaround:** write the HTML first; only print the plan (with
  `report_path=`) once the atomic replace succeeded. A failure yields a single
  stderr line and exit `2`, stdout empty (asserted).

## [make] `demo-smoke` could pass with "0 stale" (2026-12-04)
- **Symptom:** grepping each drift class name matched the legend/summary text,
  so a regression that dropped the stale class still passed.
- **Root Cause:** bare `grep -q "<class>"` matches any occurrence, including
  `0 <class>`.
- **Workaround:** require `"1 <class>"`, and pin one exact diff line per class
  (`- 39`, `+ 55`, `~ 999`, `! 57`). Note `grep -qF -- "$$expected"` needs the
  `--` because the first diff token is a literal `-`.

## [qnx] ConnectAttach pid 0 targets the caller, not the server (2026-12-04)
- **Symptom:** Client reads a published chid, calls `ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0)`, fails with `ESRCH` ("No such process").
- **Root Cause:** `pid` argument 0 means "the calling process". chid 1 does not exist there.
- **Workaround:** Publish `"<pid> <chid>"` (resmgr writes `getpid()`), parse both, pass the real pid.

## [qnx] A serviced resmgr must be backgrounded in the startup script (2026-12-04)
- **Symptom:** Resmgr prints "listening on chid 1" and then nothing else in the IFS ever runs.
- **Root Cause:** Without `&` the startup script waits for the never-exiting server.
- **Workaround:** `[pri=50] /proc/boot/coverage_resmgr &`.

## [qnx] /dev/shmem is flat: mkdir() returns ENOSYS (2026-12-04)
- **Symptom:** `profiling:/home: Cannot create directory` then `.gcda` skipped.
- **Root Cause:** libgcov rebuilds the absolute source path under `GCOV_PREFIX`; `/dev/shmem` supports files but not directories.
- **Workaround:** `GCOV_PREFIX=/dev/shmem` with a large `GCOV_PREFIX_STRIP` (e.g. 99) flattens output to `/dev/shmem/<unit>.gcda`.

## [qnx] No len field in a uint16_t-prefixed message struct (2026-12-04)
- **Symptom:** Payloads truncated; `SEQ` came out as a timestamp-like garbage value but the CRC still validated.
- **Root Cause:** `struct { uint16_t type; uint16_t len; uint8_t data[]; }` pads to 4 bytes; `sizeof type + sizeof len + len` under-sends by 2.
- **Workaround:** Drop the length field and use `info.srcmsglen` on the receive side; send `sizeof msg.type + len`.

## [qnx] mkifs -l lines are prepended, and mkifs writes .sym into the CWD (2026-12-04)
- **Symptom:** `Bootstrap section isn't first item in buildfile`; also an untracked `procnto-smp-instr.sym` appeared in the repo root.
- **Root Cause:** `-l` input lines precede the build file; mkifs emits `.sym` next to the CWD by default.
- **Workaround:** Use `${COVE_BUILD}` variables inside the build file and pass `-o .scratch/mkifs`.

## [qemu] QNX 8.0 x86_64 IFS boot in QEMU (2026-12-04)
- **Symptom:** `-serial stdio` produced no output; `-D8250..115200 -zz` with a single dot did not bind COM1.
- **Root Cause:** Default `qemu64` CPU lacks features this SFT uses; startup needs the double-dot PCI form.
- **Workaround:** `-cpu max` and `startup-x86 -D8250..115200 -zz`, plus `devc-ser8250 -u1 3f8,4` for `/dev/ser1`.

## [qnx] Do not link -lsocket into the minimal IFS binary (2026-12-04)
- **Symptom:** `coverage_resmgr` links, but the minimal image cannot exec it: `ldd:FATAL: Could not load library libsocket.so.4` before `main()`.
- **Root Cause:** `-lsocket` records `libsocket.so.4` as a `DT_NEEDED` entry; the dynamic loader resolves it at startup even on code paths never taken.
- **Workaround:** Keep `socket`/`connect`/`inet_pton` behind `dlopen("libsocket.so.4", RTLD_NOW)` + `dlsym()` in the `tcp` transport only. The minimal image keeps `/dev/ser1` and no `libsocket` dependency. A real TCP link still needs an image with `io-sock`, PCI and `/dev/random` (see ADR 0001).

## [toolchain] qcc scratch escapes TMPDIR into /tmp (2026-12-04)
- **Symptom:** `export TMPDIR=.scratch/tmp` still left `file*_qcc_*` directories in `/tmp` after every build.
- **Root Cause:** qcc's driver names its scratch dir with glibc `tmpnam()`, which always returns `/tmp` and ignores `TMPDIR`.
- **Workaround:** after exporting `TMPDIR`, re-exec under `unshare --user --map-root-user --mount` with `.scratch/tmp` bind-mounted over `/tmp`. Build then touches no host `/tmp` entry.

## [qnx] Running `qcc` / `make check-full` from `agy` shell needs `HOME=/home/pancho` (2026-12-04)
- **Symptom:** `qcc` exits 129 (`You don't have a valid license for this product`) when invoked directly from an `agy` shell.
- **Root Cause:** `agy` sets `HOME=/home/pancho/.agy-profiles/mbriguera`, whereas the QNX SDP 8.0 license lives under `/home/pancho/.qnx/`.
- **Workaround:** Prefix QNX build/full-test commands with `HOME=/home/pancho` (e.g., `HOME=/home/pancho make check-full`). Never copy license files into the repo.

## [qemu] Guest cwd ≠ repo: relative `-kernel` vanishes (2026-12-04)
- **Symptom:** `cove plan --ifs build/cove-x86_64.ifs` printed
  `qemu: could not open kernel file 'build/cove-x86_64.ifs': No such file or directory`
  even though the IFS existed.
- **Root Cause:** the runner spawns QEMU with `cwd=<repo>/.scratch` (scratch
  discipline), so a relative `--ifs` resolves against `.scratch/`, not the repo.
- **Workaround:** pass `str(ifs.resolve())` in argv, and resolve the `.gcno`
  /`hal_qnx.elf` siblings from the same absolute path. Unit test
  `test_child_runs_with_scratch_as_cwd_never_the_host_tmp` pins the cwd.

## [qemu] `hostfwd` is the wrong direction for the TCP harvest (2026-12-04)
- **Symptom:** `-netdev user,hostfwd=tcp:127.0.0.1:<rand>-:5005` failed with
  `Could not set up host forwarding rule`; the guest TCP harvest looked broken.
- **Root Cause:** `hostfwd` forwards *host -> guest*. The exporter runs in the
  guest and dials `10.0.2.2:5005`, which slirp already maps to host loopback,
  so the **host must listen on 5005** and no forward rule is needed (or legal).
- **Workaround:** bind `127.0.0.1:5005` with `socket.create_server` (SO_REUSEADDR)
  *before* spawning QEMU; pass only `-netdev user,id=cove -device virtio-net-pci,netdev=cove`
  (the QNX `vtnet` driver binds to virtio-net, not the older `e1000` emulation).
  Probe port availability with `socket.create_server`, not a bare `bind` — a
  TIME_WAIT socket otherwise reads as "port busy" and skips the test.

## [symbolizer] gcov needs the source text where `Source:` resolves (2026-12-04)
- **Symptom:** `ntox86_64-gcov -t` printed only the four `0:Source:`/`Graph:`
  annotation rows and `Lines executed:0.00% of 0`, so the harvest was empty,
  and a direct `.gcno` run reported `stamp mismatch with notes file`.
- **Root Cause:** gcov resolves the `.gcno`'s recorded `Source:../fixtures/hal_qnx.c`
  against its own CWD; with no source file there it emits no line rows. The
  stamp mismatch came from pairing an old `.gcda` with a rebuilt `.gcno`.
- **Workaround:** copy each `.gcno`-recorded source into the staging dir at the
  *same relative path* (`obj/fixtures/hal_qnx.c`), run gcov with `cwd=obj`, and
  always take `.gcno`+`.gcda` from the same build. Parse `-t` stdout, never the
  `.gcov` file.

## [qnx] Fixture object must be `-O0`, agent stays `-O2` (2026-12-04)
- **Symptom:** at `-O2` the live harvest reported `hal_trace` line 44 as
  never-hit and inflated the drift set with a bogus newly-uncovered line.
- **Root Cause:** `-O2` inlines `hal_post` (counts 2 -> 1) and folds
  `hal_trace`/its call site, so the seeded per-line counts in
  `fixtures/coverage.lock` cannot be reproduced; lines 24/32 stop being
  instrumented at all.
- **Workaround:** `FIXTURE_OPT ?= -O0` in `qnx_agent/Makefile`, applied only to
  the fixture `.o`. At `-O0` the observed lines match the lock exactly except
  the four seeded drift items (`39`, `55`, `999`, `57`).

## [qnx] Fixture destructor needs a forward declaration (2026-12-04)
- **Symptom:** `collector_hooks.c: implicit declaration of function
  'cove_collect_gcov' [-Werror=implicit-function-declaration]`.
- **Root Cause:** the `__attribute__((destructor))` hook sits above the
  definition of `cove_collect_gcov`, and `-Werror` rejects the implicit decl.
- **Workaround:** declare `int cove_collect_gcov(int, uint32_t);` and the static
  flag above the destructor; set the flag at the top of the real function so an
  explicit fixture flush suppresses the exit hook.

## [symbolizer] gcov counts a closing brace the scanner calls non-executable (2026-12-04)
- **Symptom:** a fresh live `apply` made the very next `plan` report
  `~ fixtures/hal_qnx.c:45` (the closing brace of `main()`) as stale.
- **Root Cause:** `ntox86_64-gcov` emits a count for an instrumented function's
  closing `}`; the scanner excludes braces, so `apply` promoted line 45 into the
  lock and `reconcile` then called it stale (not in the scanner's executable set).
- **Fix:** `symbolizer._executable_lines` filters every gcov body through
  `scanner.scan_executable_lines` before the harvest is built, so a promoted
  harvest can only contain lines the planner considers executable. The filter
  reads gcov's own annotated body (the text the counts were compiled from), never
  a same-named file in the tree, so a deleted/edited source cannot drop a count.
- **Workaround (none needed):** the pre-fix fail-closed assertion is gone; the
  roundtrip test now asserts `[PASS]`.

## [tests] A live `apply` needs a seeded IFS to reach `[PASS]` on this fixture (2026-12-04)
- **Symptom:** originally T-007 criterion 5 was written up as unreachable:
  apply then plan printed `[DRIFT]` with `! fixtures/hal_qnx.c:57`.
- **Root Cause:** criterion 2 requires the `never-hit-qnx-only` seed at line 57,
  and `reconcile` flags *every* executable QNX-only line with 0 hits as `!`
  regardless of the lock. A single stable harvest records `57: 0`, so no applied
  lock can pass.
- **Resolution:** bake `COVE_FLAKY_SEED=1` into a `.scratch/` variant IFS so
  *both* boots hit line 57. The image stays deterministic (identical harvest on
  every boot), every executable QNX-only line is covered, and the real
  apply -> plan -> undo roundtrip reaches `[PASS]` without touching the seeded
  drift fixture or its lock. The 4-class drift proof still uses the stable
  `build/cove-x86_64.ifs`, unchanged.

## [tests] A single `--ifs` cannot make a dual-harvest disagree (2026-12-04)
- **Symptom:** the "injected flaky seed" criterion reads as if one live
  `--ifs` run could yield UNSTABLE; it cannot.
- **Root Cause:** `_live_harvests` boots the *same* image twice, and
  `fixtures/hal_qnx.c` is deterministic per image. The flaky branch only fires
  when the guest env has `COVE_FLAKY_SEED`, which is baked into an IFS.
- **Workaround:** prove the catch two ways — (1) no seam: one real stable boot
  plus one real seeded boot, `reconcile`d directly to `UNSTABLE`; (2) CLI:
  run **unmodified** `python3 -m cove` processes with a per-run
  `qemu-system-x86_64` PATH shim that asserts the CLI passed the expected
  `-kernel <stable>` and swaps in the seeded image on even boots. No Python seam.

## [tests] `mkifs` drops a `.gcno` for a variant IFS in a mkdtemp dir (2026-12-04)
- **Symptom:** `cove plan --ifs <run>/seeded.ifs` failed with
  `missing gcov notes for --ifs ... expected <run>/seeded.gcno`.
- **Root Cause:** `__main__._notes_beside` resolves `<ifs>.gcno` or
  `hal_qnx.gcno` *beside* the image; a variant living in a per-run dir has
  neither, though both runs share build-identical notes.
- **Workaround:** after `mkifs`, copy `build/hal_qnx.gcno` to
  `<run>/seeded.gcno`. Only the guest startup env changed, so notes are identical.

## [make] A second `-q` hides pytest's pass/fail summary (2026-12-04)
- **Symptom:** `make check-full` printed only dots and exited 0; no
  `N passed in Xs` line, so the gate's evidence was invisible.
- **Root Cause:** `pyproject.toml` already sets `addopts = "-q ..."`, and the
  Makefile added another `-q`; pytest reads `-qq` as "quiet twice", which drops
  the summary line entirely.
- **Workaround:** do not pass `-q` from the Makefile. Give the target the
  prerequisite check and the `TMPDIR`/`TEMP`/`TMP` exports instead, and let
  pytest's configured verbosity stand.
