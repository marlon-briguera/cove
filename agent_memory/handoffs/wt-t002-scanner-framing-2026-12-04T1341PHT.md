# Worker Handoff — T-002 C Preprocessor Scanner & Framed Transport Parser

- **Worktree:** `.worktrees/wt-t002-scanner-framing`
- **Branch:** `wt/t002-scanner-framing`
- **Date:** 2026-12-04T1341PHT
- **Ticket:** `docs/tickets/T-002-preprocessor-and-frame-parser.md`
- **Status:** review round 2 complete — all 8 CHANGES_REQUESTED findings fixed, awaiting re-review

## Skills loaded

`test-driven-development`, `verification-before-completion`, `robust-python`,
`pythonic-idioms`, `python-anti-patterns`, `python-best-practices`.

## Files created

- `src/cove/scanner.py` — `scan_qnx_only_lines`, `scan_executable_lines`
- `src/cove/framing.py` — `FramePayload`, `FrameError`, `extract_frame`
- `tests/unit/test_scanner.py` — 9 tests
- `tests/unit/test_framing.py` — 9 tests

## TDD evidence

- **RED:** tests written first, run `PYTHONPATH=src pytest tests/unit/...` →
  `ModuleNotFoundError: No module named 'cove.scanner'` / `'cove.framing'`.
- **GREEN:** implementations added; suite green.
- **RED again (found real bug):** first scanner draft used a single per-branch
  `reach` flag; nested `#ifdef __QNX__` + inner `#else` and `#ifdef` inside a
  generic `#else` were misclassified. Rewrote with per-platform
  `active`/`dead` state → all green.
- **REFACTOR:** no behaviour change after green.

## Design notes

- **Scanner:** models two platforms (host, QNX target where `__QNX__` and
  `__QNXNTO__` are defined). A line is QNX-only when some QNX build reaches it
  and no host build can. Other macros are unknown, so neither branch is
  classified. Handles nested `#if`/`#ifdef`/`#ifndef`/`#elif`/`#else`/`#endif`,
  `!defined(...)` negation, and `/* */` / `//` comments including multi-line
  blocks. Blank lines, comment-only lines, lone braces and directives excluded
  from `scan_executable_lines`.
- **Framing:** splits on lines, finds `@@COVE_START@@`/`@@COVE_END@@`, parses
  `KEY=VALUE` fields, strict base64 (`validate=True`), verifies `zlib.crc32`
  lowercase hex (uppercase accepted), preserves the last 15 serial lines in
  `FrameError.tail_lines`. All failures use code `ERR_FRAME_CORRUPT` per spec
  §4 (missing markers, missing `@@COVE_END@@`, bad base64, bad CRC, bad
  `MODE`, non-integer `VERSION`/`SEQ`).

## Verification

```text
$ make check-fast
python3 -m compileall -q src tests            # exit 0
PYTHONPATH=src pytest -q tests/unit
..................                            [100%]
18 passed in 0.02s
```

## Open risks / follow-ups

- `PAYLOAD_BASE64` is assumed to be one line. The locked wire format in the
  spec shows a single line; if T-005 emits wrapped base64, the parser must join
  continuation lines.
- `#elif` chains that are *exactly* `defined(__QNXNTO__)` versus `__QNX__` are
  treated as equivalent (target defines both); a build that defines only one is
  not modelled.
- Consumers: T-003 (`planner`) and T-006 (`runner`, `symbolizer`) should use
  `FramePayload` as-is; no adapters requested.

## Git

Commit on `wt/t002-scanner-framing` only. `main`, Docker, KVM untouched; no
`/tmp` writes; scratch not used.

## Review round 2 — CHANGES_REQUESTED fixes (all 8)

TDD: 9 regression tests added first, all failed for the stated reason
(`IndexError`/wrong sets/uncaught marker handling), then implementations
changed.

| # | Finding | Fix |
|---|---|---|
| 1 | Backslash-continued directives | `_logical_lines()` splices continuations before parsing and yields the physical `(start, count)` span; QNX-only and executable sets expand that span, so physical 1-based lines are kept and no `IndexError` is possible. |
| 2 | QNX-only accuracy | Replaced the two-valued `(may be true, may be false)` abstraction with exhaustive assignment evaluation: unknown macros in the *current and all earlier branches* of the group are enumerated (`_UNKNOWN_CAP = 12`, above which the group is assumed undecidable). Lexer returns `None` on `~`, char/string literals or stray punctuation; parser raises `_ParseError` on unbalanced/trailing tokens. Either way the condition is unknown, never raised. This also fixes the previously wrong `unknown && __QNX__` case (was "unknown", is now QNX-only). |
| 3 | C comment rules | `_strip_comments()` tracks `"`/`'` literals with escapes and replaces every comment with a space, so `#ifdef/**/__QNX__` parses and `puts("/* x");` survives. |
| 4 | `#elif` reachability | Frames keep `pending` (reachable and still falsifiable) plus the `prior` condition list; `_condition()` discounts assignments that would have taken an earlier branch. `#if defined(A) / #elif !defined(A) / #elif defined(__QNX__)` is now unreachable. |
| 5 | Prototypes | `_PROTOTYPE` excludes declaration-form statements (`int helper(void);`, `static const char *name(void);`) while leaving calls and statement keywords (`return qnx_main();`) executable. |
| 6 | Frame envelope | Duplicate/nested `@@COVE_START@@` and repeated field names raise `ERR_FRAME_CORRUPT` via `_corrupt(..., tail)`. |
| 7 | Wire protocol | `VERSION` must equal 1; `VERSION=2` raises `ERR_FRAME_CORRUPT`. Parsed once before `MODE`. |
| 8 | Interleaved logs | Test with kernel lines between required fields decodes successfully (no code change needed; already tolerant — the test locks the behaviour). |

### Verification (round 2)

```text
$ make check-fast
python3 -m compileall -q src tests            # exit 0
PYTHONPATH=src pytest -q tests/unit
............................                  [100%]
28 passed
```

### New known limits

- `_unknown_macros` enumeration is exponential in the number of distinct unknown
  macros per conditional group; capped at 12 (`_UNKNOWN_CAP`) where the group
  degrades to "undecidable" (conservative: no QNX-only report).
- `_PROTOTYPE` is single-line only; a prototype split across lines is still
  counted as executable.
- `_logical_lines()` synthesizes text (no separator between spliced segments),
  so a token split by a continuation is joined exactly as the compiler would.

