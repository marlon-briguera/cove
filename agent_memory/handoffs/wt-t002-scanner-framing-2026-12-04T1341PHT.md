# Worker Handoff — T-002 C Preprocessor Scanner & Framed Transport Parser

- **Worktree:** `.worktrees/wt-t002-scanner-framing`
- **Branch:** `wt/t002-scanner-framing`
- **Date:** 2026-12-04T1341PHT
- **Ticket:** `docs/tickets/T-002-preprocessor-and-frame-parser.md`
- **Status:** Sol 6.2 round 3 approved `framing.py`; the 3 final surgical
  scanner findings are fixed and green, awaiting final sign-off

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

## Review round 3 — CHANGES_REQUESTED edge cases (all 7)

TDD: 10 regression tests added first, all RED for the stated reason, then the
minimal implementation, then green.

| # | Finding | Fix |
|---|---|---|
| 1 | Extra `@@COVE_END@@` | `_fields` collects every marker index; exactly one start and one end are required, and end must follow start, else `ERR_FRAME_CORRUPT`. |
| 2 | Unrelated `KEY=VALUE` noise | Only the five required wire names are read; other `KEY=VALUE` lines (e.g. `CPU=0`, `CPU=1`) are ignored, so duplicate detection sees only real frame fields. |
| 3 | Multi-line block comments before directives | `_logical_lines` now splices block comments across physical lines too (still backslash continuations), replacing them with spaces and keeping the physical `(start, count)` span, so `#ifdef /* c\n*/ __QNX__` parses. |
| 4 | Comment-only continuation lines | New `_comment_only_lines()` drops physical lines whose only content is comment from both result sets. |
| 5 | C integer literals / `defined(X) && !X` | `_literal()` uses `int(tok, 0)` (so `00` is false); macro assignments are tri-state `{undefined, 0, nonzero}`, so `defined(FEATURE)` and `!FEATURE` can both hold. Unknown valuation cap `_UNKNOWN_CAP=8` with 3 values each. |
| 6 | Nested/opaque `#elif` reachability | Frames carry `enclosing` guard expressions plus negated `prior` branches; `_condition(guard, tokens)` evaluates only under those guards, so inner `#elif` inherits `#ifdef FEATURE`. `#elif` after an opaque `#if` is evaluated with the host able to skip the opaque branch, so `#elif defined(__QNX__)` stays QNX-only. |
| 7 | Multi-line prototypes | `_prototype_lines()` joins a declaration start (`_PROTOTYPE_START`) with following physical lines up to `;` (bounded to 8 lines, no `{`/`}`), and excludes the full span from both sets. |

### Verification (round 3)

```text
$ make check-fast      # 0.52s
python3 -m compileall -q src tests            # exit 0
PYTHONPATH=src pytest -q tests/unit
......................................        [100%]
38 passed

$ make check-full
check-full: no integration tests yet (scaffold only)
```

New limits (round 3): a declaration whose return type ends the first physical
line (`static const char *\nname(void);`) is still executable, and enumeration
is capped at 8 distinct unknown macros (3 values each) per conditional group.


## Review round 4 — Sol 6.2 final 3 surgical scanner fixes

`framing.py` approved as-is (round 3). TDD: 3 tests added first, all RED
(crash `_ParseError: unbalanced parentheses`, `{2,3,4}` instead of `{4,5}`,
`{2,3,4}` instead of `{5}`), then fixed.

| # | Finding (`scanner.py` line) | Fix |
|---|---|---|
| 1 | 215 `#if ENABLED(FEATURE)` raised `_ParseError` | `_directive_tokens()` parses the token stream once on each platform before returning it; on `_ParseError` it returns `None`, so the branch is unknown and the following `#elif defined(__QNX__)` is still QNX-only. Detection is by parse, not pattern, so `defined(__QNX__) && ENABLED(F)` behaves the same and `(FEATURE)` stays a real constraint. |
| 2 | 304 blank lines inside a trailing block comment | `_comment_only_lines()` now also adds a blank line when a block comment is open across it (`in_block` after stripping), so `qnx(); /*\n\n*/` no longer puts the blank line in either set. |
| 3 | 314 prototype split after return type | New `_TYPE_FRAGMENT` matches a bare `static int`-style return-type line; `_prototype_lines()` joins it with the next line and proceeds through the same `;`-bounded scan, excluding the whole span from both sets. |

### Verification (round 4)

```text
$ make check-fast
python3 -m compileall -q src tests            # exit 0
PYTHONPATH=src pytest -q tests/unit
.........................................     [100%]
41 passed
```

### New known limits (round 4)

- The prototype split fix requires the return type to be a plain identifier
  fragment (`static int`, `static char *`); a line ending in a keyword such as
  `static const` alone is not treated as a return-type line.
- Blank-line suppression inside a block comment relies on the physical line
  being blank *and* the comment being open; a blank line that closes the
  comment on a later line is still handled by the normal comment stripping.
