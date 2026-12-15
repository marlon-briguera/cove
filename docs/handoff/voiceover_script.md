# Cove 6-Beat Voiceover Script (Fish Audio Copy-Paste Ready)

Save the 6 exported MP3 files into:
`/home/pancho/projects/cove/.scratch/demo-media/audio/`

Total length: ~412 words (~2:45 to 2:55, safely under the 3:00 Devpost limit).
All blocks below use plain spoken text (no backticks, no em dashes) so Fish Audio reads technical terms cleanly.

---

## Beat 1 — Save as `01-hook.mp3` (target ~18–20s)

```text
Look at these two terminals. On the left, Linux g-cov stays green while the QNX code on line 57 runs zero times. On the right, Cove boots real QNX 8.0 in QEMU and catches that dead branch in under two seconds. Exit one.
```

---

## Beat 2 — Save as `02-arch.mp3` (target ~18–20s)

```text
Meet Cove: Terraform-style coverage plans for QNX 8.0 C I. Your untouched C fixture runs inside a two point three megabyte QNX boot image. It sends real hit counts through slash dev slash coverage over serial UART, with TCP ready for networked images, and compares two runs against coverage dot lock.
```

---

## Beat 3 — Save as `03-demo.mp3` (target ~55–58s)

```text
Watch a live run with zero setup. Cove boots QNX 8.0 twice, checks that Run 1 and Run 2 both report 21 hits, and flags four exact drifts: newly uncovered line 39, unexpected line 55, stale line 999, and never-hit QNX line 57.

Open the offline Dark Mode report. There is no external server, and no demo banner on live runs. You see four KPI cards with the lockfile hash, a zero-baseline bar chart, and filter chips. Select line 57 to open the Source Drift Inspector with a copyable replay command.

Now watch what happens when a test flakes. Cove runs the unstable check, spots three divergent lines, withholds the diff chart, and fails closed with UNSTABLE. When your fix is stable, cove apply updates the lockfile and cove undo rolls it back atomically.
```

---

## Beat 4 — Save as `04-tech.mp3` (target ~32–35s)

```text
Under the hood, this is real QNX 8.0 engineering. Coverage resmgr dot c creates a channel, attaches slash dev slash coverage in user space with resmgr attach and message attach, and replies with Message Reply, with zero kernel changes.

In collector hooks dot c, an autoflush destructor dumps g-cov counters straight into slash dev slash shmem RAM, so guest disk is never touched and your C fixture needs zero boilerplate. Unlike q-shim, which injects device faults, Cove proves which QNX source lines actually ran.
```

---

## Beat 5 — Save as `05-impact.mp3` (target ~28–30s)

```text
On our deterministic C fixtures, Linux C I catches zero percent of ifdef QNX regressions, and cloud runners have no hardware boards. Cove passes 347 unit tests and all nine live QNX QEMU tests. Ten straight dual harvests, twenty real boots, produced zero false unstable exits, while catching 100 percent of injected flaky seeds. Our core metric is simple: checked QNX target lines per C I run divided by QNX lines changed.
```

---

## Beat 6 — Save as `06-cta.mp3` (target ~14–15s)

```text
Next up: LLVM prof-raw for Rust and Clang, plus ARM 64 board transports. Stop shipping untested QNX branches on green Linux builds. Clone Cove, run make demo smoke in two seconds, and inspect the report today.
```
