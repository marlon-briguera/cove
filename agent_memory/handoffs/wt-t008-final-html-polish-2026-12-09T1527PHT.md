# T-008 round 2 handoff

## Timestamp and branch

- 2026-12-09T1527 PHT (UTC+8)
- Coding Worker Sol 6.2 in `.worktrees/wt-t008-final-html-polish` on `wt/t008-final-html-polish`.
- Astra 6.2 reviewed `a34fc3834f1e950b311409abd39986cbfaefba12` and requested changes. Git could not create the linked worktree's `index.lock`. The branch still points to that commit. The round 2 bundle contains one child commit on the same branch ref.

## Changes and verification

- Addressed all 12 review findings. The offline report reads the selected lockfile baseline, separates PASS drift scope from QNX-only coverage, restores row selection and source details, and shows the correct live or cached replay inputs. [Ticket](../../docs/tickets/T-008-final-html-report-polish.md)
- The first regression run against the reviewed renderer yielded 25 failures and 22 passes. The cached replay fallback also failed its focused test before the fix. The final `tests/unit/test_render.py` run yielded 47 passes, including Node script compatibility and four headless Firefox cases.
- `make demo-smoke REPORT_OUT=.scratch/t008-r2-work/drift.html` passed. The seeded DRIFT and UNSTABLE plans both exited 1. CLI-generated DRIFT, PASS, scoped PASS, UNSTABLE, and a mocked live plan fed the browser checks.
- Headless Firefox under `HOME=/home/pancho` verified all five filters, empty-state behavior, row selection by click and keyboard, clipboard readback, theme persistence and OS changes, PASS file details, UNSTABLE withholding, and `?demo=1`. The seeded DRIFT report showed 19 baseline covered lines, a chart marker at 76%, and SHA-256 `6238c90d9ca6704585afc1982186cd06737aedcbcfb5e4ceb88ece9f8f96256f`. The scoped PASS report showed zero drift and a +33.3 pp coverage delta. The browser recorded zero console errors, page errors, and external requests.
- The standard `make check-fast` stopped before collection because `pytest_rerunfailures` could not open a TCP socket. The CLI loopback test hit the same `PermissionError: [Errno 1] Operation not permitted` with plugin autoload disabled. The fast check with plugin autoload disabled and that test deselected yielded 304 passes, 24 runner skips, and 1 deselection. `git diff --check` passed.

## Fleet state

T-008 remains in progress pending Astra 6.2's independent rereview. [Fleet status](../fleet_status.md)

## Next steps

1. Import `.scratch/t008-r2.bundle` from a checkout with writable Git metadata and base commit `a34fc38`. Fetch `refs/heads/wt/t008-final-html-polish` from the bundle and review `git diff main...FETCH_HEAD`.
2. Run `make check-fast` with loopback enabled. Run `make check-full` before merging and send the updated branch for independent review.

## Pitfalls

- The runner tests report port 5005 as busy for any socket error. The sandbox denied socket creation in this run. [Previous handoff](wt-t008-final-html-polish-2026-12-09T1403PHT.md)
- The live report's hidden demo banner contains a cached replay. The CLI test parses the cached command on its own and still checks that the live commands carry the effective transport and timeout.
