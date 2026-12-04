"""Guard tests for scripts/build_ifs.sh: QNX SDP knob and scratch containment.

Every case fails before the SDP env script is sourced, so no QNX 8.0 install and
no build is needed. Anything created outside ``.scratch`` is removed again.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_ifs.sh"
# A place outside the checkout's .scratch. Never created: the script must refuse.
OUTSIDE = ROOT.parent


def _run(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    sdp = tmp_path / "sdp"
    sdp.mkdir(exist_ok=True)
    (sdp / "qnxsdp-env.sh").write_text("", encoding="utf-8")
    return subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT,
        env={**os.environ, "QNX_SDP": str(sdp), **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_blank_qnx_sdp_is_refused_not_defaulted(tmp_path: Path) -> None:
    for blank in ("", "   ", "\t"):
        result = _run(tmp_path, QNX_SDP=blank)

        assert result.returncode == 1, (blank, result.stderr)
        assert "QNX SDP not found" in result.stderr, result.stderr


def test_make_check_full_refuses_a_space_padded_qnx_sdp(tmp_path: Path) -> None:
    # Make's strip/wildcard would drop the spaces and accept '/sdk ' as '/sdk',
    # letting the live gate pass with every integration test skipped. A fake SDK
    # keeps this independent of any host install.
    fake_sdk = tmp_path / "sdk"
    fake_sdk.mkdir()
    (fake_sdk / "qnxsdp-env.sh").write_text("", encoding="utf-8")
    padded = f" {fake_sdk}"
    result = subprocess.run(
        ["make", "-o", "check-fast", "check-full"],
        cwd=ROOT,
        env={**os.environ, "QNX_SDP": padded},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode != 0, result.stdout
    assert "QNX SDP" in result.stderr, result.stderr
    assert f"QNX_SDP='{padded}'" in result.stderr, result.stderr


def test_make_refuses_a_command_line_qnx_sdp(tmp_path: Path) -> None:
    # GNU Make 4.4.1 strips leading whitespace from command-line assignments
    # before export, so a padded QNX_SDP= would arrive clean and the SDK
    # prerequisite check would pass. Refuse the origin.
    fake_sdk = tmp_path / "sdk"
    fake_sdk.mkdir()
    (fake_sdk / "qnxsdp-env.sh").write_text("", encoding="utf-8")
    result = subprocess.run(
        ["make", "-o", "check-fast", "check-full", f"QNX_SDP= {fake_sdk}"],
        cwd=ROOT,
        env={k: v for k, v in os.environ.items() if k != "QNX_SDP"},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode != 0, result.stdout
    assert "QNX_SDP must be passed via the environment" in result.stderr, result.stderr


def test_scratch_outside_the_checkout_scratch_is_refused(tmp_path: Path) -> None:
    # tmp_path itself is under .scratch/pytest, so use a path known to exist
    # outside it; the script must refuse before creating anything there.
    outside = OUTSIDE / "guard-scratch-refused"
    assert not outside.exists()
    result = _run(tmp_path, COVE_SCRATCH_DIR=str(outside))

    assert result.returncode == 1, result.stderr
    assert "outside" in result.stderr, result.stderr
    assert not outside.exists(), "refused dir was created"


def test_a_symlink_then_dotdot_is_refused(tmp_path: Path) -> None:
    # '<symlink>/../guard-probe' lexically collapses into .scratch, so only a
    # raw-'..' rejection stops it; the resolved path must never be consulted.
    scratch = Path(tempfile.mkdtemp(dir=ROOT / ".scratch", prefix="guard-"))
    try:
        (scratch / "real").mkdir()
        (scratch / "link").symlink_to(scratch / "real", target_is_directory=True)

        result = _run(tmp_path, COVE_SCRATCH_DIR=str(scratch / "link" / ".." / "guard-probe"))

        assert result.returncode == 1, result.stderr
        assert ".." in result.stderr, result.stderr
        assert not (scratch / "guard-probe").exists(), "dir past '..' was created"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def test_symlinked_scratch_component_is_refused(tmp_path: Path) -> None:
    scratch = Path(tempfile.mkdtemp(dir=ROOT / ".scratch", prefix="guard-"))
    try:
        (scratch / "real").mkdir()
        (scratch / "link").symlink_to(scratch / "real", target_is_directory=True)

        result = _run(tmp_path, COVE_SCRATCH_DIR=str(scratch / "link"))

        assert result.returncode == 1, result.stderr
        assert "symlink" in result.stderr, result.stderr
        assert not (scratch / "link" / "tmp").exists(), "symlinked dir was followed"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
