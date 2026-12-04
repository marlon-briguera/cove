"""Build the Cove QNX 8.0 IFS and verify one ephemeral QEMU boot emits a
CRC32-valid @@COVE_START@@ ... @@COVE_END@@ frame over /dev/ser1."""

from __future__ import annotations

import base64
import re
import shutil
import subprocess
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
QNX_SDP = Path("/home/pancho/qnx800")
BUILD_SCRIPT = ROOT / "scripts" / "build_ifs.sh"
IFS_PATH = ROOT / "build" / "cove-x86_64.ifs"

FRAME_RE = re.compile(
    r"@@COVE_START@@\s*\n(.*?)\n?@@COVE_END@@", re.DOTALL
)


def _qnx_available() -> bool:
    return (QNX_SDP / "qnxsdp-env.sh").is_file()


pytestmark = pytest.mark.skipif(
    not _qnx_available(), reason="QNX SDP 8.0 not installed at /home/pancho/qnx800"
)


def _parse_frame(serial: str) -> dict[str, str]:
    match = FRAME_RE.search(serial)
    assert match is not None, (
        "no @@COVE_START@@ ... @@COVE_END@@ frame in serial output.\n"
        f"last 15 lines:\n" + "\n".join(serial.splitlines()[-15:])
    )
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition("=")
        fields[key.strip()] = value.strip()
    return fields


def _build() -> None:
    assert BUILD_SCRIPT.is_file(), f"missing {BUILD_SCRIPT}"
    result = subprocess.run(
        ["bash", str(BUILD_SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, (
        f"build_ifs.sh failed rc={result.returncode}\n"
        f"stdout:\n{result.stdout[-4000:]}\nstderr:\n{result.stderr[-4000:]}"
    )


@pytest.fixture(scope="module")
def built_ifs() -> Path:
    _build()
    assert IFS_PATH.is_file(), f"{IFS_PATH} was not produced"
    return IFS_PATH


def test_build_produces_elf_and_ifs(built_ifs: Path) -> None:
    assert built_ifs.stat().st_size > 0
    assert (ROOT / "build" / "hal_qnx.elf").is_file()


def test_ephemeral_qemu_emits_crc32_frame(built_ifs: Path) -> None:
    qemu = shutil.which("qemu-system-x86_64")
    assert qemu, "qemu-system-x86_64 not installed"

    argv = [
        qemu,
        "-cpu",
        "max",
        "-m",
        "256",
        "-display",
        "none",
        "-serial",
        "stdio",
        "-no-reboot",
        "-kernel",
        str(built_ifs),
    ]

    # The target keeps serving after FLUSH; the host owns the lifecycle, so we
    # stop the ephemeral VM as soon as the frame is complete.
    lines: list[str] = []
    proc = subprocess.Popen(
        argv,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append(line)
            if "@@COVE_END@@" in line:
                break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - hard hang
            proc.kill()
            proc.wait(timeout=10)

    serial = "".join(lines)
    fields = _parse_frame(serial)
    assert fields.get("VERSION") == "1"
    assert fields.get("MODE") == "gcov"

    payload = base64.b64decode(fields["PAYLOAD_BASE64"])
    assert payload[:4] == b"adcg", "payload is not a QNX .gcda blob"
    expected_crc = zlib.crc32(payload) & 0xFFFFFFFF
    assert int(fields["CRC32"], 16) == expected_crc, "CRC32 mismatch over decoded payload"
