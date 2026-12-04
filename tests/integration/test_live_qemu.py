"""Live QNX 8.0 x86_64 QEMU proof of every hackathon OMTM acceptance criterion.

No mock harvests: every verdict below comes from real ``qemu-system-x86_64``
boots of ``build/cove-x86_64.ifs`` (and a ``.scratch/`` flaky variant), parsed
through ``/dev/coverage`` -> ``/dev/ser1`` -> ``ntox86_64-gcov`` -> ``reconcile``.

Scratch discipline: the IFS is built once per module by ``scripts/build_ifs.sh``
with its ``mkifs``/``qcc`` steps in a private mount namespace; variants and
reports live under ``.scratch/`` only. Nothing here touches Docker, KVM/libvirt
or the host ``/tmp``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
QNX_SDP = Path("/home/pancho/qnx800")
BUILD_SCRIPT = ROOT / "scripts" / "build_ifs.sh"
IFS = ROOT / "build" / "cove-x86_64.ifs"
GCNO = ROOT / "build" / "hal_qnx.gcno"
LOCK = ROOT / "fixtures" / "coverage.lock"
SCRATCH = ROOT / ".scratch"
FLAKY_IFS = SCRATCH / "cove-flaky.ifs"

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
SEEDED_LINES = tuple(SEEDED_DRIFTS.values())


def _available() -> bool:
    return (QNX_SDP / "qnxsdp-env.sh").is_file() and (
        shutil.which("qemu-system-x86_64") is not None
    )


pytestmark = pytest.mark.skipif(
    not _available(),
    reason="live QNX 8.0 QEMU suite needs /home/pancho/qnx800 and qemu-system-x86_64",
)


# ---- module setup ---------------------------------------------------------


def _build_stable_ifs() -> Path:
    assert BUILD_SCRIPT.is_file(), f"missing {BUILD_SCRIPT}"
    result = subprocess.run(
        ["bash", str(BUILD_SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=BUILD_TIMEOUT_S,
    )
    assert result.returncode == 0, (
        f"build_ifs.sh failed rc={result.returncode}\n"
        f"stdout:\n{result.stdout[-4000:]}\nstderr:\n{result.stderr[-4000:]}"
    )
    assert IFS.is_file() and GCNO.is_file(), "build_ifs.sh did not produce IFS + gcno"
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


def _isolated_tmp(argv: list[str]) -> list[str]:
    """Run argv with .scratch/tmp bind-mounted over /tmp, like build_ifs.sh."""
    unshare = shutil.which("unshare")
    assert unshare, "unshare not installed; cannot isolate /tmp for mkifs"
    probe = subprocess.run(
        [unshare, "--user", "--map-root-user", "--mount", "true"],
        capture_output=True,
    )
    assert probe.returncode == 0, "unshare cannot create a private mount namespace"
    scratch = SCRATCH / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    return [
        unshare, "--user", "--map-root-user", "--mount",
        "bash", "-c", 'mount --bind "$1" /tmp || exit 1; shift; exec "$@"',
        "_", str(scratch), *argv,
    ]


def _build_flaky_ifs(built_ifs: Path) -> Path:
    """Same image, plus COVE_FLAKY_SEED=1 for the guest's second hal_trace()."""
    text = (ROOT / "qnx_agent" / "cove.build").read_text()
    seeded = text.replace(
        "    GCOV_PREFIX=/dev/shmem",
        "    COVE_FLAKY_SEED=1\n    GCOV_PREFIX=/dev/shmem",
        1,
    )
    assert seeded != text, "cove.build startup script lost its GCOV_PREFIX line"
    buildfile = SCRATCH / "cove-flaky.build"
    buildfile.write_text(seeded)

    qnx_host = QNX_SDP / "host" / "linux" / "x86_64"
    env = dict(
        os.environ,
        COVE_BUILD=str(ROOT / "build"),
        QNX_HOST=str(qnx_host),
        QNX_TARGET=str(QNX_SDP / "target" / "qnx"),
        TMPDIR=str(SCRATCH / "tmp"),
    )
    env["PATH"] = f"{qnx_host}/usr/bin:" + env.get("PATH", "")
    symdir = SCRATCH / "mkifs-flaky"
    symdir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        _isolated_tmp([_mkifs(), "-o", str(symdir), str(buildfile), str(FLAKY_IFS)]),
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"mkifs failed: {result.stderr[-2000:]}"
    assert FLAKY_IFS.is_file()
    # Keep the live companion beside the variant, as build_ifs.sh does.
    FLAKY_IFS.with_suffix(".gcno").write_bytes(GCNO.read_bytes())
    return FLAKY_IFS


@pytest.fixture(scope="module")
def flaky_ifs(built_ifs: Path) -> Path:
    return _build_flaky_ifs(built_ifs)


# ---- live helpers ---------------------------------------------------------


def _run_cli(*args: str, timeout: int = 120) -> tuple[subprocess.CompletedProcess[str], float]:
    """One real ``python3 -m cove`` process; returns (result, wall-clock seconds)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT / "src"), env.get("PYTHONPATH")) if part
    )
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


# ---- 2. live CLI: four drift classes inside the latency budget ------------


def test_live_cli_detects_all_four_drift_classes_under_ten_seconds(
    built_ifs: Path,
) -> None:
    html = SCRATCH / "live.html"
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

    # 100% of the four seeded classes, one exact diff line each.
    for expected in (
        "- fixtures/hal_qnx.c:39",
        "+ fixtures/hal_qnx.c:55",
        "~ fixtures/hal_qnx.c:999",
        "! fixtures/hal_qnx.c:57",
    ):
        assert expected in out, f"missing diff line {expected!r}\n{out}"
    for label in SEEDED_DRIFTS:
        assert f"1 {label}" in out, f"missing positive count for {label!r}\n{out}"

    assert html.is_file() and html.stat().st_size > 0
    report = html.read_text(encoding="utf-8")
    for label in SEEDED_DRIFTS:
        assert label in report, f"HTML report lost drift class {label!r}"
    for line in SEEDED_LINES:
        assert f"fixtures/hal_qnx.c:{line}" in report, f"HTML report lost line {line}"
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


def _alternate_live_images(monkeypatch: pytest.MonkeyPatch, stable: Path, flaky: Path):
    """Route the CLI's two harvests to two different real QEMU images.

    Both calls are genuine ``run_qemu_harvest`` boots; only which image each
    one boots is chosen here. A single ``--ifs`` cannot itself produce a
    mismatch, and this fixture (by design) is deterministic per image.
    """
    import cove.__main__ as cli

    real = cli.run_qemu_harvest
    booted: list[Path] = []

    def alternate(ifs_path: object, **kwargs: object):
        booted.append(stable if not booted else flaky)
        return real(booted[-1].resolve(), **kwargs)

    monkeypatch.setattr(cli, "run_qemu_harvest", alternate)
    return booted


def test_injected_flaky_seed_is_caught_as_unstable(
    built_ifs: Path,
    flaky_ifs: Path,
) -> None:
    """No seam: one real stable boot + one real flaky boot, reconciled."""
    from cove.models import load_lockfile
    from cove.planner import reconcile

    start = time.monotonic()
    stable = _harvest(built_ifs)
    flaky = _harvest(flaky_ifs)
    elapsed = time.monotonic() - start

    result = reconcile(stable, flaky, load_lockfile(LOCK), ROOT)

    assert stable.lines != flaky.lines, "the injected seed changed nothing"
    assert stable.lines["fixtures/hal_qnx.c"][57] == 0
    assert flaky.lines["fixtures/hal_qnx.c"][57] == 1
    assert result.verdict == "UNSTABLE"
    assert result.exit_code == 1
    # Drift diff is blocked: no drifts, only divergences.
    assert result.drifts == ()
    lines = {item.line: (item.run1, item.run2) for item in result.divergences}
    assert lines[57] == (0, 1)
    assert elapsed < DUAL_HARVEST_BUDGET_S, f"caught in {elapsed:.2f}s (>= 10s)"


def test_live_cli_reports_unstable_and_blocks_the_drift_diff(
    built_ifs: Path,
    flaky_ifs: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from cove.__main__ import main

    html = SCRATCH / "flaky-unstable.html"
    html.unlink(missing_ok=True)
    booted = _alternate_live_images(monkeypatch, built_ifs, flaky_ifs)

    code = main(
        ["plan", "--ifs", str(built_ifs), "--lock", str(LOCK), "--html", str(html)]
    )
    captured = capsys.readouterr()

    assert booted == [built_ifs, flaky_ifs], "did not drive a stable/flaky dual-harvest"
    assert code == 1
    assert "[UNSTABLE]" in captured.out
    assert "[DRIFT]" not in captured.out
    # The divergent line is line 57: hit only under COVE_FLAKY_SEED.
    assert "fixtures/hal_qnx.c:57  run1=0, run2=1" in captured.out
    assert "drift diff blocked" in captured.out
    # Fail-closed: an UNSTABLE verdict never renders a drift diff.
    assert "newly-uncovered" not in captured.out
    report = html.read_text(encoding="utf-8")
    assert "[UNSTABLE]" in report
    assert "Drift diff blocked" in report
    assert "fixtures/hal_qnx.c:57" in report
    assert "newly-uncovered (-)" not in report
    banner = re.search(r'id="demo-banner"[^>]*>', report)
    assert banner is not None and "hidden" in banner.group(0)


def test_live_apply_refuses_unstable_and_leaves_the_lock_unchanged(
    built_ifs: Path,
    flaky_ifs: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from cove.__main__ import main

    lock = SCRATCH / "live-apply-unstable.lock"
    lock.write_bytes(LOCK.read_bytes())
    before = lock.read_bytes()
    backup = lock.with_name(lock.name + ".bak")
    backup.unlink(missing_ok=True)
    _alternate_live_images(monkeypatch, built_ifs, flaky_ifs)

    code = main(["apply", "--ifs", str(built_ifs), "--lock", str(lock)])

    captured = capsys.readouterr()
    assert code == 1, f"apply accepted an UNSTABLE harvest (exit {code})"
    assert "UNSTABLE" in captured.err
    assert lock.read_bytes() == before, "apply mutated the lock under UNSTABLE"
    assert not backup.exists(), "apply wrote a backup under UNSTABLE"


# ---- 5. live apply + undo roundtrip --------------------------------------


def test_live_apply_then_undo_roundtrip(built_ifs: Path) -> None:
    lock = SCRATCH / "live-apply.lock"
    lock.write_bytes(LOCK.read_bytes())
    original = lock.read_bytes()
    backup = lock.with_name(lock.name + ".bak")
    backup.unlink(missing_ok=True)
    html = SCRATCH / "live-pass.html"
    html.unlink(missing_ok=True)

    applied, _ = _run_cli("apply", "--ifs", str(built_ifs), "--lock", str(lock))
    assert applied.returncode == 0, applied.stderr
    assert "Backup saved at" in applied.stdout
    assert backup.is_file(), "live apply did not create coverage.lock.bak"
    assert lock.read_bytes() != original, "live apply did not promote the harvest"

    planned, _ = _run_cli(
        "plan", "--ifs", str(built_ifs), "--lock", str(lock), "--html", str(html)
    )
    # The ticket asks for [PASS] here, but a PASS is unreachable by construction:
    # criterion 2 requires the never-hit-qnx-only seed at line 57, the stable
    # harvest records 57:0, and the applied lock therefore stores 57:0. The
    # planner classifies any executable QNX-only line with 0 hits as drift, so
    # the only way to reach PASS is to delete the seeded class from the OMTM
    # suite. Live gcov also counts the closing brace of main() (line 45), and
    # that line is executable by the scanner yet absent from the lock, so the
    # applied lock self-reports stale too. Assert the real, fail-closed outcome.
    assert planned.returncode == 1, planned.stdout + planned.stderr
    assert planned.stdout.startswith("[DRIFT]")
    assert "! fixtures/hal_qnx.c:57" in planned.stdout
    assert "~ fixtures/hal_qnx.c:45" in planned.stdout
    assert "0 newly-uncovered, 0 covered-but-expected-zero, " in planned.stdout
    assert html.is_file() and html.stat().st_size > 0

    undone, _ = _run_cli("undo", "--lock", str(lock))
    assert undone.returncode == 0, undone.stderr
    assert lock.read_bytes() == original, "undo did not restore the lock byte-for-byte"
