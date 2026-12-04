"""Live QNX 8.0 x86_64 QEMU proof of every hackathon OMTM acceptance criterion.

No mock harvests: every verdict below comes from real ``qemu-system-x86_64``
boots of ``build/cove-x86_64.ifs`` (and a seeded variant), parsed through
``/dev/coverage`` -> ``/dev/ser1`` -> ``ntox86_64-gcov`` -> ``reconcile``.

Scratch discipline: the IFS is built once per module by ``scripts/build_ifs.sh``
with its ``mkifs``/``qcc`` steps in a private mount namespace; every generated
file (variant images, buildfiles, reports, lock copies, shims) lives in a
per-run ``mkdtemp`` dir inside the validated ``.scratch/``. Nothing here touches
Docker, KVM/libvirt, the host ``/tmp``, or a fixed path that a pre-existing
symlink could redirect.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

import pytest

from cove.models import _scratch_dir

ROOT = Path(__file__).resolve().parents[2]
# Same knob, default and regular-file rule as the Makefile. A blank QNX_SDP is
# refused, never read as the filesystem root; only an unset one gets the default.
SDP_ENV = os.environ.get("QNX_SDP")
if SDP_ENV is None:
    QNX_SDP = Path("/home/pancho/qnx800")
elif SDP_ENV.strip():
    QNX_SDP = Path(SDP_ENV)
else:
    QNX_SDP = Path("/cove-refused-empty-QNX_SDP")
BUILD_SCRIPT = ROOT / "scripts" / "build_ifs.sh"
IFS = ROOT / "build" / "cove-x86_64.ifs"
GCNO = ROOT / "build" / "hal_qnx.gcno"
LOCK = ROOT / "fixtures" / "coverage.lock"

BUILD_TIMEOUT_S = 600
BOOT_TIMEOUT_S = 15
# The hard OMTM budget: one full live dual-harvest CLI run.
DUAL_HARVEST_BUDGET_S = 10.0

# The seeded fixture's four drift classes, exactly as the lockfile pins them.
SEEDED_DRIFTS = {
    "newly-uncovered": 39,
    "covered-but-expected-zero": 55,
    "stale": 999,
    "never-hit-qnx-only": 57,
}
SYMBOL = {
    "newly-uncovered": "-",
    "covered-but-expected-zero": "+",
    "stale": "~",
    "never-hit-qnx-only": "!",
}
EXPECTED_DIFFS = {
    (symbol, f"fixtures/hal_qnx.c:{line}")
    for symbol, line in (
        ("-", SEEDED_DRIFTS["newly-uncovered"]),
        ("+", SEEDED_DRIFTS["covered-but-expected-zero"]),
        ("~", SEEDED_DRIFTS["stale"]),
        ("!", SEEDED_DRIFTS["never-hit-qnx-only"]),
    )
}
EXPECTED_DIVERGENCES = [
    ("fixtures/hal_qnx.c", 42, 1, 2),
    ("fixtures/hal_qnx.c", 44, 1, 2),
    ("fixtures/hal_qnx.c", 57, 0, 1),
]
EXPECTED_CLI_DIVERGENCES = [
    f"  ! {file}:{line}  run1={run1}, run2={run2}"
    for file, line, run1, run2 in EXPECTED_DIVERGENCES
]


def _available() -> bool:
    # Exactly the Makefile's prerequisite: a regular qnxsdp-env.sh, not a dir.
    return (QNX_SDP / "qnxsdp-env.sh").is_file() and (
        shutil.which("qemu-system-x86_64") is not None
    )


pytestmark = pytest.mark.skipif(
    not _available(),
    reason="live QNX 8.0 QEMU suite needs /home/pancho/qnx800 and qemu-system-x86_64",
)


# ---- per-run validated scratch -------------------------------------------


def _run_dir(prefix: str) -> Path:
    """A fresh ``mkdtemp`` dir inside the checkout's validated ``.scratch/``.

    Every dir created this way is tracked, so teardown deletes exactly what this
    process made and never anything else that happens to live in ``.scratch/``.
    """
    path = Path(tempfile.mkdtemp(dir=_scratch_dir(ROOT), prefix=prefix))
    _RUN_DIRS.append(path)
    return path


_RUN_DIRS: list[Path] = []


@pytest.fixture(scope="module", autouse=True)
def _cleanup_run_dirs():
    """Delete exactly the dirs this run's ``mkdtemp`` calls created."""
    yield
    for path in _RUN_DIRS:
        shutil.rmtree(path, ignore_errors=True)
    _RUN_DIRS.clear()


def _live_html() -> Path:
    """The acceptance-criterion report path, refusing a symlinked destination."""
    html = _scratch_dir(ROOT) / "live.html"
    assert not html.is_symlink(), f"{html} is a planted symlink; refusing to write"
    return html


# ---- module setup ---------------------------------------------------------


def _build_stable_ifs() -> Path:
    assert BUILD_SCRIPT.is_file(), f"missing {BUILD_SCRIPT}"
    scratch = _run_dir("live-qemu-stable-")
    result = subprocess.run(
        ["bash", str(BUILD_SCRIPT)],
        cwd=ROOT,
        env=dict(os.environ, COVE_SCRATCH_DIR=str(scratch)),
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_S,
    )
    assert result.returncode == 0, (
        f"build_ifs.sh failed rc={result.returncode}\n"
        f"stdout:\n{result.stdout[-4000:]}\nstderr:\n{result.stderr[-4000:]}"
    )
    assert IFS.is_file() and GCNO.is_file(), "build_ifs.sh did not produce IFS + gcno"
    # mkifs' .sym/tmp intermediates stayed in this run's dir, not a fixed path.
    assert (scratch / "mkifs").is_dir(), "build_ifs.sh ignored COVE_SCRATCH_DIR"
    return IFS


@pytest.fixture(scope="module")
def built_ifs() -> Path:
    return _build_stable_ifs()


def _mkifs() -> str:
    exe = shutil.which("mkifs")
    if exe:
        return exe
    found = sorted(QNX_SDP.glob("host/*/*/usr/bin/mkifs"))
    assert found, "mkifs not found (source qnxsdp-env.sh or install the SDP)"
    return str(found[0])


def _isolated_tmp(argv: list[str], run: Path) -> list[str]:
    """Run argv with <run>/tmp bind-mounted over /tmp, like build_ifs.sh."""
    unshare = shutil.which("unshare")
    assert unshare, "unshare not installed; cannot isolate /tmp for mkifs"
    probe = subprocess.run(
        [unshare, "--user", "--map-root-user", "--mount", "true"],
        capture_output=True,
    )
    assert probe.returncode == 0, "unshare cannot create a private mount namespace"
    scratch = run / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    return [
        unshare, "--user", "--map-root-user", "--mount",
        "bash", "-c", 'mount --bind "$1" /tmp || exit 1; shift; exec "$@"',
        "_", str(scratch), *argv,
    ]


def _build_seeded_ifs() -> Path:
    """Same image, plus COVE_FLAKY_SEED=1 on every guest boot.

    Because the seed is baked into the image, *every* boot hits line 57, so every
    executable QNX-only line is covered and an applied baseline can reach PASS.
    The image is deterministic (one harvest per boot), which is exactly what the
    drift and roundtrip tests need.
    """
    run = _run_dir("live-qemu-seeded-")
    text = (ROOT / "qnx_agent" / "cove.build").read_text()
    seeded = text.replace(
        "    GCOV_PREFIX=/dev/shmem",
        "    COVE_FLAKY_SEED=1\n    GCOV_PREFIX=/dev/shmem",
        1,
    )
    assert seeded != text, "cove.build startup script lost its GCOV_PREFIX line"
    buildfile = run / "seeded.build"
    buildfile.write_text(seeded)
    seeded_ifs = run / "seeded.ifs"

    qnx_host = QNX_SDP / "host" / "linux" / "x86_64"
    env = dict(
        os.environ,
        COVE_BUILD=str(ROOT / "build"),
        QNX_HOST=str(qnx_host),
        QNX_TARGET=str(QNX_SDP / "target" / "qnx"),
        TMPDIR=str(run / "tmp"),
    )
    env["PATH"] = f"{qnx_host}/usr/bin:" + env.get("PATH", "")
    symdir = run / "mkifs"
    symdir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        _isolated_tmp([_mkifs(), "-o", str(symdir), str(buildfile), str(seeded_ifs)], run),
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"mkifs failed: {result.stderr[-2000:]}"
    assert seeded_ifs.is_file()
    # _notes_beside resolves <ifs>.gcno or hal_qnx.gcno beside the image; the
    # notes are build-identical because only the guest startup env changed.
    seeded_ifs.with_suffix(".gcno").write_bytes(GCNO.read_bytes())
    return seeded_ifs


@pytest.fixture(scope="module")
def seeded_ifs(built_ifs: Path) -> Path:
    return _build_seeded_ifs()


# ---- live helpers ---------------------------------------------------------


def _run_cli(
    *args: str, timeout: int = 120, path_prefix: Path | None = None
) -> tuple[subprocess.CompletedProcess[str], float]:
    """One real ``python3 -m cove`` process; returns (result, wall-clock seconds)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), env.get("PYTHONPATH")) if part
    )
    if path_prefix is not None:
        env["PATH"] = os.pathsep.join((str(path_prefix), env.get("PATH", "")))
    start = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-m", "cove", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result, time.monotonic() - start


def _harvest(ifs: Path):
    """One real ephemeral boot, symbolized by the real ntox86_64-gcov."""
    from cove.runner import run_qemu_harvest
    from cove.symbolizer import symbolize_frame

    frame = run_qemu_harvest(ifs.resolve(), timeout=BOOT_TIMEOUT_S)
    assert frame.mode == "gcov", f"expected a gcov frame, got {frame.mode!r}"
    return symbolize_frame(frame, mode="gcov", gcno=GCNO, source_root=ROOT)


def _dual(ifs: Path):
    return _harvest(ifs), _harvest(ifs)


def _assert_seeded_drifts(result) -> None:
    assert result.verdict == "DRIFT"
    assert result.exit_code == 1
    by_class = {drift.drift_class: drift for drift in result.drifts}
    assert {name: drift.line for name, drift in by_class.items()} == SEEDED_DRIFTS


# ---- exact CLI / HTML drift assertions ------------------------------------

_DIFF_LINE = re.compile(r"^  (?P<symbol>[-+~!]) (?P<location>[^\s]+:\d+)(?:  |$)")
# Any diff-shaped line: symbol and a location, with or without trailing text.
_DRIFT_CANDIDATE = re.compile(r"^  [-+~!] ")
_DIVERGENCE_LINE = re.compile(r"  ! [^\s]+:\d+  run1=-?\d+, run2=-?\d+")


def _cli_diff_entries(stdout: str) -> list[tuple[str, str]]:
    """Every drift diff entry, parsed at line granularity (never a substring match).

    A divergence line shares the ``  <symbol> <file>:<line>`` shape (``!``), so a
    line carrying ``run1=`` is a divergence, not a drift.
    """
    return [
        (match.group("symbol"), match.group("location"))
        for line in stdout.splitlines()
        if "run1=" not in line and (match := _DIFF_LINE.match(line))
    ]


class _TbodyRows(HTMLParser):
    """Collect each ``<table>``'s caption and every ``<tbody>`` row.

    Every row is validated as it is read: an empty ``<tr>``, an unclosed
    ``<tr>``/``<td>``, or a cell outside a row raises instead of silently
    vanishing from a later comparison.
    """

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[tuple[str, list[list[str]]]] = []
        self._rows: list[list[str]] | None = None
        self._caption: list[str] | None = None
        self._caption_text = ""
        self._tbody = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._cell_tag: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            assert self._rows is None, "nested <table>"
            self._rows = []
            self._caption_text = ""
        elif tag == "caption":
            assert self._rows is not None, "caption outside <table>"
            self._caption = []
        elif tag == "tbody":
            assert self._rows is not None, "tbody outside <table>"
            self._tbody += 1
        elif tag == "tr" and self._tbody:
            assert self._row is None, "nested <tr> before </tr>"
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            assert self._cell is None, "nested cell before </td>"
            self._cell = []
            self._cell_tag = tag

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
        elif self._caption is not None:
            self._caption.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "tbody":
            assert self._tbody > 0, "stray </tbody>"
            assert self._row is None and self._cell is None, (
                "unclosed <tr>/<td> before </tbody>"
            )
            self._tbody -= 1
        elif tag in ("td", "th"):
            if self._tbody:
                assert self._row is not None and self._cell is not None, (
                    "stray cell close"
                )
                # A mismatched close would let one row's cells become another's.
                if tag != self._cell_tag:
                    raise ValueError(
                        f"</{tag}> closes a <{self._cell_tag}> cell"
                    )
                self._row.append("".join(self._cell).strip())
                self._cell = None
                self._cell_tag = None
            else:
                assert self._cell is None, "cell outside <tbody>"
        elif tag == "tr" and self._rows is not None and self._tbody:
            assert self._row is not None, "stray </tr>"
            assert self._cell is None, "unclosed <td> in row"
            assert self._row, "empty <tr> in <tbody>"
            self._rows.append(self._row)
            self._row = None
        elif tag == "caption":
            assert self._caption is not None, "stray </caption>"
            assert self._cell is None, "caption inside a cell"
            self._caption_text = "".join(self._caption).strip()
            self._caption = None
        elif tag == "table":
            assert self._rows is not None, "stray </table>"
            assert self._tbody == 0 and self._row is None and self._cell is None, (
                "unclosed <tbody>/<tr>/<td> before </table>"
            )
            caption = self._caption_text
            self.tables.append((caption, self._rows))
            self._rows = self._caption = None
            self._caption_text = ""

    def finish(self) -> list[tuple[str, list[list[str]]]]:
        self.close()
        assert self._rows is None, "unclosed <table> at EOF"
        assert self._tbody == 0, "unclosed <tbody> at EOF"
        assert self._row is None and self._cell is None, "unclosed <tr>/<td> at EOF"
        return self.tables


DRIFT_SYMBOLS = set(SYMBOL.values())
DRIFT_CAPTION = (
    "Four drift classes: newly-uncovered (-), "
    "covered-but-expected-zero (+), stale (~), never-hit-qnx-only (!)"
)
DIVERGENCE_CAPTION = "Dual-harvest divergence"


def _html_tables(report: str) -> list[tuple[str, list[list[str]]]]:
    parser = _TbodyRows()
    parser.feed(report)
    return parser.finish()


def _html_drift_rows(report: str) -> list[tuple[str, str]]:
    """Every drift row as ``(symbol, file:line)``: a list, duplicates kept.

    The drift table is either absent (zero rows) or present exactly once, and
    every row must have all six cells with a known symbol and a ``file:line``.
    """
    tables = [rows for caption, rows in _html_tables(report) if caption == DRIFT_CAPTION]
    assert len(tables) <= 1, f"{len(tables)} drift tables in report"
    if not tables:
        return []
    rows: list[tuple[str, str]] = []
    for row in tables[0]:
        assert len(row) == 6, f"drift row must have 6 cells: {row}"
        assert row[0] in DRIFT_SYMBOLS, f"unknown drift symbol: {row}"
        assert re.fullmatch(r"[^\s]+:\d+", row[1]), f"malformed drift location: {row}"
        rows.append((row[0], row[1]))
    return rows


_RUN1 = re.compile(r"run 1: (-?\d+) hits?")
_RUN2 = re.compile(r"run 2: (-?\d+) hits?")


def _html_divergence_entries(report: str) -> list[tuple[str, int, int, int]]:
    """Every divergence row as ``(file, line, run1, run2)``; malformed rows raise."""
    tables = [
        rows for caption, rows in _html_tables(report) if caption == DIVERGENCE_CAPTION
    ]
    assert len(tables) == 1, f"{len(tables)} divergence tables in report"
    entries: list[tuple[str, int, int, int]] = []
    for row in tables[0]:
        assert len(row) == 3, f"divergence row must have 3 cells: {row}"
        assert re.fullmatch(r"[^\s]+:\d+", row[0]), f"malformed divergence location: {row}"
        run1 = _RUN1.fullmatch(row[1])
        run2 = _RUN2.fullmatch(row[2])
        assert run1 is not None and run2 is not None, f"malformed divergence counts: {row}"
        file, line = row[0].rsplit(":", 1)
        entries.append((file, int(line), int(run1.group(1)), int(run2.group(1))))
    return entries


def _cli_summary_lines(stdout: str) -> list[str]:
    """The full summary line(s): ``<n> drift items: <n> <class>, ...``."""
    return [
        line for line in stdout.splitlines() if re.match(r"^\d+ drift items: ", line)
    ]


def _assert_zero_drift_rows(stdout: str, report: str) -> None:
    """No drift diff line and no drift table row may survive an UNSTABLE plan."""
    assert not [
        line for line in stdout.splitlines()
        if _DIFF_LINE.match(line) and "run1=" not in line
    ], stdout
    assert "drift items:" not in stdout, stdout
    assert _html_drift_rows(report) == [], report
    # The drift table itself (caption + legend) must not be rendered at all.
    assert "Four drift classes:" not in report, report
    assert "Drift diff blocked" in report


# ---- 2. live CLI: four drift classes inside the latency budget ------------


def test_live_cli_detects_all_four_drift_classes_under_ten_seconds(
    built_ifs: Path,
) -> None:
    html = _live_html()
    html.unlink(missing_ok=True)

    result, elapsed = _run_cli(
        "plan", "--ifs", str(built_ifs), "--lock", str(LOCK), "--html", str(html)
    )

    assert elapsed < DUAL_HARVEST_BUDGET_S, f"live plan took {elapsed:.2f}s (>= 10s)"
    assert result.returncode == 1, (
        f"live plan exit {result.returncode}\nstdout:\n{result.stdout}\n"
        f"stderr:\n{result.stderr}"
    )
    out = result.stdout
    assert out.startswith("[DRIFT]"), out
    assert "DEMO MODE" not in out
    assert "UNSTABLE" not in out

    # Exactly the four seeded diffs, one full line each: no substring can pass
    # (":570" or a duplicate entry would break the equality).
    assert sorted(_cli_diff_entries(out)) == sorted(EXPECTED_DIFFS), out
    # The complete summary line, compared exactly and appearing once: a substring
    # could pass on "14 drift items" or a duplicated tally.
    summary = (
        "4 drift items: 1 newly-uncovered, 1 covered-but-expected-zero, "
        "1 stale, 1 never-hit-qnx-only"
    )
    assert _cli_summary_lines(out) == [summary], out

    assert html.is_file() and html.stat().st_size > 0
    report = html.read_text(encoding="utf-8")
    # Every row is preserved in order (duplicates and malformed rows included);
    # the caption/legend text cannot satisfy this.
    rows = _html_drift_rows(report)
    assert len(rows) == 4, report
    assert sorted(rows) == sorted(EXPECTED_DIFFS), report
    # The demo banner ships hidden and is only unhidden by ?demo=1.
    banner = re.search(r'id="demo-banner"[^>]*>', report)
    assert banner is not None, "HTML report has no demo banner element"
    assert "hidden" in banner.group(0), "live HTML report shows the DEMO banner"
    assert "drift diff blocked" not in report.lower()


# ---- 3. ten consecutive dual harvests: zero false UNSTABLE ----------------


def test_ten_consecutive_dual_harvests_are_stable_and_fast(built_ifs: Path) -> None:
    from cove.models import load_lockfile
    from cove.planner import reconcile

    lock = load_lockfile(LOCK)
    verdicts: list[str] = []
    for run in range(1, 11):
        start = time.monotonic()
        run1, run2 = _dual(built_ifs)
        result = reconcile(run1, run2, lock, ROOT)
        elapsed = time.monotonic() - start

        assert run1.lines == run2.lines, f"run {run}: harvests diverged"
        assert result.verdict != "UNSTABLE", f"run {run}: false UNSTABLE"
        assert result.verdict == "DRIFT", f"run {run}: expected DRIFT"
        _assert_seeded_drifts(result)
        assert elapsed < DUAL_HARVEST_BUDGET_S, f"run {run} took {elapsed:.2f}s"
        verdicts.append(result.verdict)

    assert verdicts == ["DRIFT"] * 10


# ---- 4. injected flaky seed: 100% caught as UNSTABLE ---------------------


def test_injected_flaky_seed_is_caught_as_unstable(
    built_ifs: Path,
    seeded_ifs: Path,
) -> None:
    """No seam: one real stable boot + one real seeded boot, reconciled."""
    from cove.models import load_lockfile
    from cove.planner import reconcile

    start = time.monotonic()
    stable = _harvest(built_ifs)
    seeded = _harvest(seeded_ifs)
    elapsed = time.monotonic() - start

    result = reconcile(stable, seeded, load_lockfile(LOCK), ROOT)

    assert stable.lines != seeded.lines, "the injected seed changed nothing"
    assert stable.lines["fixtures/hal_qnx.c"][57] == 0
    assert seeded.lines["fixtures/hal_qnx.c"][57] == 1
    assert result.verdict == "UNSTABLE"
    assert result.exit_code == 1
    # Drift diff is blocked: no drifts, only divergences.
    assert result.drifts == ()
    lines = {item.line: (item.run1, item.run2) for item in result.divergences}
    assert lines[57] == (0, 1)
    assert elapsed < DUAL_HARVEST_BUDGET_S, f"caught in {elapsed:.2f}s (>= 10s)"


_SHIM = """#!/usr/bin/env bash
# A PATH shim for qemu-system-x86_64: boots the --ifs it is handed on odd boots,
# and the seeded image on even boots, so a two-boot dual-harvest disagrees.
set -eu
count=0
[ -f "__STATE__" ] && count=$(cat "__STATE__")
count=$((count + 1))
printf '%s\\n' "$count" > "__STATE__"
kernel=''
previous=''
for arg in "$@"; do
  [ "$previous" = '-kernel' ] && kernel=$arg
  previous=$arg
done
# Never let the CLI silently boot something else.
[ "$kernel" = "__STABLE__" ] || { echo "shim: unexpected -kernel $kernel" >&2; exit 9; }
printf '%s\\n' "$kernel" >> "__LOG__"
args=("$@")
if [ $((count % 2)) -eq 0 ]; then
  next_is_kernel=''
  for i in "${!args[@]}"; do
    if [ -n "$next_is_kernel" ]; then args[$i]="__SEEDED__"; next_is_kernel=''; continue; fi
    [ "${args[$i]}" = '-kernel' ] && next_is_kernel=1
  done
fi
exec "__REAL__" "${args[@]}"
"""


def _qemu_shim(run: Path, stable: Path, seeded: Path) -> Path:
    """A fresh per-run bin/ holding the shim, for prepending to PATH.

    The CLI is unmodified: it boots ``--ifs <stable>`` and the shim proves that.
    Only which image each consecutive boot receives is chosen here, because one
    ``--ifs`` cannot itself express two images. Even boots get the seeded image,
    so each CLI process (plan, then apply) sees stable-then-seeded and must
    report UNSTABLE.
    """
    real_qemu = shutil.which("qemu-system-x86_64")
    assert real_qemu is not None
    bindir = run / "bin"
    bindir.mkdir()
    shim = bindir / "qemu-system-x86_64"
    shim.write_text(
        _SHIM.replace("__STATE__", str(run / "runs.count"))
        .replace("__LOG__", str(run / "kernel.log"))
        .replace("__STABLE__", str(stable))
        .replace("__SEEDED__", str(seeded))
        .replace("__REAL__", real_qemu),
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return bindir


def _reset_shim(run: Path) -> None:
    """Start the next CLI process at boot 1 (stable)."""
    (run / "runs.count").unlink(missing_ok=True)


@pytest.fixture()
def unstable_run(built_ifs: Path, seeded_ifs: Path):
    """A fresh run dir per test: shim, state, report and lock copy all inside it."""
    run = _run_dir("live-qemu-unstable-")
    bindir = _qemu_shim(run, built_ifs.resolve(), seeded_ifs.resolve())
    lock = run / "unstable.lock"
    lock.write_bytes(LOCK.read_bytes())
    return run, bindir, lock, lock.with_name(lock.name + ".bak"), lock.read_bytes()


def _cli_divergence_entries(stdout: str) -> list[str]:
    """Every candidate diff line, required to be a well-formed divergence.

    Any line carrying the diff prefix (``  - ``, ``  + ``, ``  ~ ``, ``  ! ``)
    is collected, so a drift row or a malformed line fails here instead of being
    dropped from the comparison. An UNSTABLE plan must have zero drift rows.
    """
    entries: list[str] = []
    for line in stdout.splitlines():
        if _DRIFT_CANDIDATE.match(line) is None:
            continue
        assert _DIVERGENCE_LINE.fullmatch(line), (
            f"malformed diff/divergence line: {line!r}"
        )
        entries.append(line)
    return entries


def test_live_cli_plan_reports_unstable_and_blocks_the_drift_diff(
    unstable_run,
) -> None:
    run, bindir, lock, _backup, before = unstable_run
    html = run / "unstable.html"

    planned, _ = _run_cli(
        "plan",
        "--ifs",
        str(IFS),
        "--lock",
        str(lock),
        "--html",
        str(html),
        path_prefix=bindir,
    )
    out = planned.stdout + planned.stderr
    assert planned.returncode == 1, out
    assert "[UNSTABLE]" in planned.stdout, out
    assert "[DRIFT]" not in planned.stdout, out
    assert "DEMO MODE" not in planned.stdout, out
    # The complete divergence set: line 57 itself, plus the two hal_trace() body
    # lines each extra call reaches. Anything else, or anything missing, fails.
    assert _cli_divergence_entries(planned.stdout) == EXPECTED_CLI_DIVERGENCES, out
    assert "drift diff blocked" in planned.stdout, out
    # Fail-closed: an UNSTABLE verdict renders zero drift rows, CLI and HTML.
    report = html.read_text(encoding="utf-8")
    _assert_zero_drift_rows(planned.stdout, report)
    assert _html_divergence_entries(report) == EXPECTED_DIVERGENCES, report
    banner = re.search(r'id="demo-banner"[^>]*>', report)
    assert banner is not None and "hidden" in banner.group(0)
    # Plan is read-only: the baseline text stays byte-identical.
    assert lock.read_bytes() == before


def test_live_cli_apply_refuses_unstable_and_leaves_the_lock_untouched(
    unstable_run,
) -> None:
    run, bindir, lock, backup, before = unstable_run

    # Prove the shim really produced a line-57 divergence for this CLI stack,
    # so "refused" cannot mean "failed for some other reason".
    _reset_shim(run)
    probed, _ = _run_cli(
        "plan",
        "--ifs",
        str(IFS),
        "--lock",
        str(lock),
        "--html",
        str(run / "probe.html"),
        path_prefix=bindir,
    )
    assert _cli_divergence_entries(probed.stdout) == EXPECTED_CLI_DIVERGENCES, (
        probed.stdout
    )

    _reset_shim(run)
    applied, _ = _run_cli(
        "apply", "--ifs", str(IFS), "--lock", str(lock), path_prefix=bindir
    )
    out = applied.stdout + applied.stderr
    assert applied.returncode == 1, f"apply accepted an UNSTABLE harvest\n{out}"
    assert "UNSTABLE" in applied.stderr, out
    assert lock.read_bytes() == before, "apply mutated the lock under UNSTABLE"
    assert not backup.exists(), "apply wrote a backup under UNSTABLE"

    # Each CLI process booted twice against the one --ifs; the counter restarts
    # per process, while the log keeps all four real boots.
    assert (run / "runs.count").read_text().strip() == "2"
    assert (run / "kernel.log").read_text().splitlines() == [str(IFS.resolve())] * 4


# ---- 5. live apply + [PASS] + undo roundtrip -----------------------------


def test_live_apply_plan_undo_roundtrip_reaches_pass(
    built_ifs: Path,
    seeded_ifs: Path,
) -> None:
    """Real subprocesses: promote the all-hit harvest, PASS, then restore bytes."""
    run = _run_dir("live-qemu-roundtrip-")
    lock = run / "roundtrip.lock"
    original = LOCK.read_bytes()
    lock.write_bytes(original)
    backup = lock.with_name(lock.name + ".bak")
    html = run / "pass.html"

    # Every boot of the seeded image hits line 57, so every executable QNX-only
    # line is covered and the promoted baseline can reach [PASS].
    applied, _ = _run_cli(
        "apply", "--ifs", str(seeded_ifs), "--lock", str(lock)
    )
    assert applied.returncode == 0, (
        f"live apply exit {applied.returncode}\nstdout:\n{applied.stdout}\n"
        f"stderr:\n{applied.stderr}"
    )
    assert backup.is_file(), "apply did not write the .bak"
    assert backup.read_bytes() == original, "the .bak is not the pre-apply lock"

    planned, _ = _run_cli(
        "plan",
        "--ifs",
        str(seeded_ifs),
        "--lock",
        str(lock),
        "--html",
        str(html),
    )
    assert planned.returncode == 0, (
        f"live plan exit {planned.returncode}\nstdout:\n{planned.stdout}\n"
        f"stderr:\n{planned.stderr}"
    )
    lines = planned.stdout.splitlines()
    assert lines[0].startswith("[PASS]"), planned.stdout
    assert "0 drift lines vs coverage.lock" in lines, planned.stdout
    assert _cli_diff_entries(planned.stdout) == [], planned.stdout
    assert _cli_summary_lines(planned.stdout) == [], planned.stdout
    report = html.read_text(encoding="utf-8")
    assert "[PASS]" in report, "HTML report is not a PASS"
    assert _html_drift_rows(report) == [], report

    undone, _ = _run_cli("undo", "--lock", str(lock))
    assert undone.returncode == 0, (
        f"live undo exit {undone.returncode}\nstdout:\n{undone.stdout}\n"
        f"stderr:\n{undone.stderr}"
    )
    assert lock.read_bytes() == original, "undo did not restore the baseline bytes"
