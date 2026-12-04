"""Build the Cove QNX 8.0 IFS and verify one ephemeral QEMU boot emits exactly
one strictly-validated @@COVE_START@@ ... @@COVE_END@@ frame over /dev/ser1.

The host owns the VM lifecycle: a hard wall-clock deadline terminates and reaps
QEMU even if the guest never closes the frame.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import selectors
import shutil
import subprocess
import time
import zlib
from pathlib import Path

import pytest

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
IFS_PATH = ROOT / "build" / "cove-x86_64.ifs"

START = "@@COVE_START@@"
END = "@@COVE_END@@"
DEV_PATH = "/dev/coverage"

# Wall-clock budget for build and for one boot. Generous enough for a cold QEMU
# start, short enough that a hung guest fails the suite instead of hanging it.
BUILD_TIMEOUT_S = 600
BOOT_DEADLINE_S = 120
# Bounded drain after the stop marker so a duplicate frame is seen, not missed.
GRACE_S = 0.25


def _mkifs() -> str:
    exe = shutil.which("mkifs")
    if exe:
        return exe
    found = sorted(QNX_SDP.glob("host/*/*/usr/bin/mkifs"))
    assert found, "mkifs not found (source qnxsdp-env.sh or install the SDP)"
    return str(found[0])

REQUIRED_KEYS = {"VERSION", "MODE", "SEQ", "PAYLOAD_BASE64", "CRC32"}
KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
# Strict RFC 4648 base64: standard alphabet, padded, no whitespace.
B64_RE = re.compile(r"^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$")


def _qnx_available() -> bool:
    return (QNX_SDP / "qnxsdp-env.sh").is_file()


pytestmark = pytest.mark.skipif(
    not _qnx_available(), reason="QNX SDP 8.0 not installed at /home/pancho/qnx800"
)


def _build() -> None:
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


@pytest.fixture(scope="module")
def built_ifs() -> Path:
    _build()
    assert IFS_PATH.is_file(), f"{IFS_PATH} was not produced"
    return IFS_PATH


def _boot_until(built_ifs: Path, stop: str,
                deadline_s: int = BOOT_DEADLINE_S) -> str:
    """Boot one ephemeral VM until `stop` appears in serial output.

    Uses a selector with a hard deadline; QEMU is always terminated and reaped.
    """
    qemu = shutil.which("qemu-system-x86_64")
    assert qemu, "qemu-system-x86_64 not installed"

    argv = [
        qemu,
        "-cpu",
        "max",
        "-m",
        "256",
        "-nographic",
        "-no-reboot",
        "-kernel",
        str(built_ifs),
    ]

    proc = subprocess.Popen(
        argv,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    )
    assert proc.stdout is not None

    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    deadline = time.monotonic() + deadline_s
    chunks: list[bytes] = []
    seen = b""
    # After the stop marker, keep reading briefly so a second frame (which the
    # strict parser must reject) is captured instead of dying with QEMU.
    grace_deadline: float | None = None

    try:
        while True:
            now = time.monotonic()
            if grace_deadline is not None and now >= grace_deadline:
                break
            if now >= deadline:
                raise AssertionError(
                    f"{stop!r} not seen within {deadline_s}s; guest hung.\n"
                    f"serial so far:\n{_tail(chunks)}"
                )
            # After the stop marker, never wait past the grace window.
            active_deadline = grace_deadline if grace_deadline is not None else deadline
            if not sel.select(active_deadline - now):
                if grace_deadline is not None:
                    break  # quiet grace window: no second frame
                raise AssertionError(
                    f"no serial data for the remaining deadline window.\n"
                    f"serial so far:\n{_tail(chunks)}"
                )
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                if grace_deadline is not None:
                    break  # guest closed during grace
                raise AssertionError(
                    f"serial closed before {stop!r}.\nserial so far:\n{_tail(chunks)}"
                )
            chunks.append(chunk)
            seen += chunk
            if grace_deadline is None and stop.encode() in seen:
                grace_deadline = min(time.monotonic() + GRACE_S, deadline)
    finally:
        sel.close()
        _reap(proc)

    return seen.decode("utf-8", "replace")


def _boot_for(ifs: Path, observe_s: int) -> str:
    """Boot one ephemeral VM and collect its serial output for a fixed window.

    For images that never emit a frame: the process is still always reaped.
    """
    qemu = shutil.which("qemu-system-x86_64")
    assert qemu, "qemu-system-x86_64 not installed"

    proc = subprocess.Popen(
        [qemu, "-cpu", "max", "-m", "256", "-nographic", "-no-reboot",
         "-kernel", str(ifs)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    )
    assert proc.stdout is not None

    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    deadline = time.monotonic() + observe_s
    chunks: list[bytes] = []
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if not sel.select(remaining):
                break
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        sel.close()
        _reap(proc)

    return b"".join(chunks).decode("utf-8", "replace")


def _tail(chunks: list[bytes], lines: int = 15) -> str:
    text = b"".join(chunks).decode("utf-8", "replace")
    return "\n".join(text.splitlines()[-lines:])


def _reap(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:  # pragma: no cover - terminate ignored
        proc.kill()
        proc.wait(timeout=10)


def _lines(serial: str) -> list[str]:
    """Split on LF and drop only the trailing CR of a CRLF pair.

    Spaces are significant: no field may be padded, and markers must be lines
    of their own, never embedded in other text.
    """
    out = []
    for raw in serial.split("\n"):
        out.append(raw[:-1] if raw.endswith("\r") else raw)
    return out


def _parse_strict_frame(serial: str) -> dict[str, str]:
    lines = _lines(serial)
    starts = lines.count(START)
    ends = lines.count(END)
    assert starts == 1, f"expected exactly one {START} line, saw {starts}"
    assert ends == 1, f"expected exactly one {END} line, saw {ends}"

    start = lines.index(START)
    end = lines.index(END)
    assert start < end, f"{END} appeared before {START}"

    fields: dict[str, str] = {}
    for line in lines[start + 1 : end]:
        assert line == line.strip(), f"unexpected surrounding space: {line!r}"
        assert "=" in line, f"malformed wire line (no '='): {line!r}"
        key, _, value = line.partition("=")
        assert KEY_RE.match(key), f"malformed wire key: {key!r}"
        assert key not in fields, f"duplicate wire key: {key}"
        fields[key] = value

    missing = REQUIRED_KEYS - fields.keys()
    assert not missing, f"missing wire keys: {sorted(missing)}"

    assert fields["VERSION"] == "1", f"VERSION must be 1, got {fields['VERSION']!r}"
    assert fields["MODE"] in {"gcov", "pc"}, f"bad MODE {fields['MODE']!r}"
    seq = fields["SEQ"]
    assert re.fullmatch(r"[0-9]+", seq), f"SEQ must be decimal digits, got {seq!r}"
    assert 0 <= int(seq) <= 0xFFFFFFFF, f"SEQ out of uint32 range: {seq!r}"

    payload_b64 = fields["PAYLOAD_BASE64"]
    assert payload_b64, "PAYLOAD_BASE64 is empty"
    assert B64_RE.match(payload_b64), "PAYLOAD_BASE64 is not strict base64"
    try:
        payload = base64.b64decode(payload_b64, validate=True)
    except binascii.Error as exc:  # pragma: no cover - regex already guards
        raise AssertionError(f"PAYLOAD_BASE64 does not decode: {exc}") from exc
    assert payload, "decoded payload is empty"

    crc = fields["CRC32"]
    assert re.fullmatch(r"[0-9a-f]{8}", crc), f"CRC32 must be 8 lowercase hex chars, got {crc!r}"
    assert int(crc, 16) == zlib.crc32(payload) & 0xFFFFFFFF, (
        "CRC32 mismatch over decoded payload"
    )

    return {"fields": fields, "payload": payload}


def test_build_produces_elf_and_ifs(built_ifs: Path) -> None:
    assert built_ifs.stat().st_size > 0
    assert (ROOT / "build" / "hal_qnx.elf").is_file()


def test_ephemeral_qemu_emits_one_strict_crc32_frame(built_ifs: Path) -> None:
    serial = _boot_until(built_ifs, END)
    parsed = _parse_strict_frame(serial)
    fields = parsed["fields"]

    assert fields["MODE"] == "gcov"
    assert parsed["payload"][:4] == b"adcg", "payload is not a QNX .gcda blob"

    # The fixture must have exercised the pathname namespace, not only the
    # direct channel: this line is printed only after open()+write() on
    # /dev/coverage returned the full byte count.
    assert "pathname selftest rc=0" in serial, (
        f"/dev/coverage pathname open/write not exercised by the fixture.\n"
        f"serial:\n{serial}"
    )
    assert "transport=serial" in serial, "resmgr did not report the serial transport"
    assert f"{DEV_PATH} ready" in serial, "resmgr did not reach dispatch service"


TCP_BUILD = ROOT / ".scratch" / "tcp_variant.build"


def _isolated_tmp(argv: list[str]) -> list[str]:
    """Wrap argv so it runs with .scratch/tmp bind-mounted over /tmp in a private
    mount namespace, exactly like scripts/build_ifs.sh. Fails closed rather than
    letting a build touch the host /tmp."""
    unshare = shutil.which("unshare")
    assert unshare, "unshare not installed; cannot isolate /tmp for mkifs"
    probe = subprocess.run(
        [unshare, "--user", "--map-root-user", "--mount", "true"],
        capture_output=True,
    )
    assert probe.returncode == 0, "unshare cannot create a private mount namespace"
    scratch = ROOT / ".scratch" / "tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    return [
        unshare, "--user", "--map-root-user", "--mount",
        "bash", "-c", 'mount --bind "$1" /tmp || exit 1; shift; exec "$@"',
        "_", str(scratch), *argv,
    ]


def _tcp_variant_ifs(built_ifs: Path) -> Path:
    """Same image, but the collector is asked for TCP. Without io-sock it must
    fail closed at connect instead of silently falling back to /dev/ser1."""
    text = (ROOT / "qnx_agent" / "cove.build").read_text()
    text = text.replace(
        "/proc/boot/coverage_resmgr &",
        "/proc/boot/coverage_resmgr --transport tcp &",
    )
    TCP_BUILD.parent.mkdir(parents=True, exist_ok=True)
    TCP_BUILD.write_text(text)

    env = dict(
        os.environ,
        COVE_BUILD=str(ROOT / "build"),
        QNX_HOST=str(QNX_SDP / "host" / "linux" / "x86_64"),
        QNX_TARGET=str(QNX_SDP / "target" / "qnx"),
        TMPDIR=str(ROOT / ".scratch" / "tmp"),
    )
    # mkifs shells out to qcc for relocatable ELF inputs; keep it on PATH.
    env["PATH"] = f"{env['QNX_HOST']}/usr/bin:" + env.get("PATH", "")
    out = built_ifs.with_name("cove-tcp-variant.ifs")
    symdir = ROOT / ".scratch" / "mkifs-tcp"
    symdir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        _isolated_tmp([_mkifs(), "-o", str(symdir), str(TCP_BUILD), str(out)]),
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"mkifs failed: {result.stderr[-2000:]}"
    return out


def test_tcp_transport_is_selectable_and_fails_closed(built_ifs: Path) -> None:
    # Observe a fixed window: without io-sock there is no frame to wait for, and
    # the boot must still end rather than hang.
    serial = _boot_for(_tcp_variant_ifs(built_ifs), observe_s=15)

    assert "transport=tcp" in serial, "resmgr ignored --transport tcp"
    assert "tcp connect" in serial, (
        f"--transport tcp did not attempt a TCP connect.\nserial:\n{serial}"
    )
    # Fail closed: no harvest may leak out over the serial sink instead.
    assert START not in serial, "TCP-mode resmgr silently fell back to /dev/ser1"
