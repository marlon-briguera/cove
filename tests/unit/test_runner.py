"""Behaviour tests for the ephemeral QEMU boot harness."""

from __future__ import annotations

import base64
import inspect
import json
import os
import socket
import subprocess
import time
import zlib
from pathlib import Path

import pytest

from cove import runner
from cove.framing import FramePayload
from cove.runner import (
    ERR_FRAME_CORRUPT,
    ERR_QEMU_TIMEOUT,
    ERR_TCP_TRANSPORT,
    RunnerError,
    run_qemu_harvest,
)

_PRELUDE = (
    "#!/usr/bin/env python3\n"
    "import json, os, sys, time\n"
    "from pathlib import Path\n"
    "H = Path(__file__).resolve().parent\n"
    "(H / 'argv.json').write_text(json.dumps(sys.argv[1:]))\n"
    "(H / 'pid').write_text(str(os.getpid()))\n"
)


def _fake_qemu(tmp_path: Path, body: str) -> Path:
    """A stand-in ``qemu-system-x86_64`` that records its argv and runs ``body``."""
    script = tmp_path / "fake-qemu"
    script.write_text(_PRELUDE + body, encoding="utf-8")
    script.chmod(0o755)
    return script


def _write_serial(tmp_path: Path, text: str) -> Path:
    """Body that prints ``text`` and exits, the way a booting guest would."""
    data = tmp_path / "serial.txt"
    data.write_text(text, encoding="utf-8")
    return _fake_qemu(
        tmp_path,
        f"sys.stdout.write((H / 'serial.txt').read_text())\n"
        "sys.stdout.flush()\n",
    )


def _frame(
    payload: bytes = b"adcg-payload", *, mode: str = "gcov", seq: int = 1, crc: str | None = None
) -> str:
    encoded = base64.b64encode(payload).decode("ascii")
    checksum = crc if crc is not None else f"{zlib.crc32(payload):08x}"
    return (
        "@@COVE_START@@\n"
        "VERSION=1\n"
        f"MODE={mode}\n"
        f"SEQ={seq}\n"
        f"PAYLOAD_BASE64={encoded}\n"
        f"CRC32={checksum}\n"
        "@@COVE_END@@\n"
    )


def _require_free_guest_port() -> None:
    """Skip when another process owns the port the guest dials.

    socket.create_server (used by the runner) sets SO_REUSEADDR, so the probe
    must too, or a TIME_WAIT socket would be misread as a busy port.
    """
    try:
        probe = socket.create_server(("127.0.0.1", runner.GUEST_TCP_PORT))
    except OSError:
        pytest.skip(f"port {runner.GUEST_TCP_PORT} is already in use")
    probe.close()


def _boot_log(n: int = 5) -> str:
    return "".join(f"boot-line-{line}\n" for line in range(1, n + 1))


def test_returns_the_verified_frame(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(
        tmp_path, _boot_log() + _frame(b"adcg-data", seq=2) + "tail\n"
    )

    frame = run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    assert frame == FramePayload(
        version=1,
        mode="gcov",
        seq=2,
        payload=b"adcg-data",
        crc32_hex=f"{zlib.crc32(b'adcg-data'):08x}",
    )


def test_argv_is_an_explicit_list_and_shell_is_false(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ifs = tmp_path / "with space" / "cove x86.ifs"
    ifs.parent.mkdir()
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _frame())

    seen: dict[str, object] = {}
    real_popen = subprocess.Popen

    def spy(argv: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["argv"] = argv
        seen["shell"] = kwargs.get("shell")
        return real_popen(argv, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    argv = seen["argv"]
    assert isinstance(argv, list), "argv must be a list, never a shell string"
    assert seen["shell"] is False
    assert argv[0] == str(qemu)
    assert argv[1:] == [
        "-cpu", "max",
        "-m", "256",
        "-nographic",
        "-no-reboot",
        "-kernel", str(ifs),
    ], "the path with spaces must survive as one argv element"
    assert json.loads((tmp_path / "argv.json").read_text()) == argv[1:]


def test_timeout_terminates_the_child_and_keeps_the_tail(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _fake_qemu(
        tmp_path,
        "sys.stdout.write('hung guest\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(60)\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=0.3)

    error = excinfo.value
    assert error.code == ERR_QEMU_TIMEOUT
    assert error.tail_lines == ("hung guest",)

    pid = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_corrupt_frame_reports_frame_corrupt_with_the_last_15_lines(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    noise = "".join(f"noise-{line}\n" for line in range(1, 41))
    qemu = _write_serial(tmp_path, noise + _frame(crc="deadbeef"))

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    error = excinfo.value
    assert error.code == ERR_FRAME_CORRUPT
    assert len(error.tail_lines) == 15
    assert error.tail_lines == tuple((noise + _frame(crc="deadbeef")).splitlines()[-15:])


def test_tcp_failure_is_reported_and_never_falls_back_to_serial(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    # The guest dials a fixed port, so the host must own it; skip a busy port.
    _require_free_guest_port()
    # A TCP-mode guest prints the connect failure and emits no serial frame.
    qemu = _write_serial(
        tmp_path,
        "coverage_resmgr: /dev/coverage transport=tcp\n"
        "coverage_resmgr: tcp connect 10.0.2.2:5005 failed\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=0.4)

    error = excinfo.value
    assert error.code == ERR_TCP_TRANSPORT
    assert "tcp" in error.message.lower()
    assert any("tcp connect" in line for line in error.tail_lines)


def test_tcp_harvest_accepts_a_frame_from_the_guest(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()

    frame = _frame(b"adcg-over-tcp", seq=3)
    data = tmp_path / "frame.txt"
    data.write_text(frame, encoding="utf-8")
    # The guest dials 10.0.2.2:5005, which slirp maps to host loopback.
    qemu = _fake_qemu(
        tmp_path,
        "import socket\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        f"s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "time.sleep(0.2)\n",
    )

    result = run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)

    assert result.payload == b"adcg-over-tcp"
    assert result.seq == 3


def test_debug_serial_echoes_the_boot_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _boot_log(3) + _frame())

    run_qemu_harvest(ifs, qemu=qemu, timeout=5, debug_serial=True)

    assert "boot-line-3" in capsys.readouterr().err


def test_missing_ifs_or_qemu_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="IFS"):
        run_qemu_harvest(tmp_path / "absent.ifs", qemu="/bin/true", timeout=1)

    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    with pytest.raises(ValueError, match="qemu-system-x86_64"):
        run_qemu_harvest(ifs, qemu=None, timeout=1, search_path="")


def test_unknown_transport_is_rejected(tmp_path: Path) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")

    with pytest.raises(ValueError, match="transport"):
        run_qemu_harvest(ifs, qemu="/bin/true", transport="carrier-pigeon", timeout=1)


def test_default_timeout_is_15_seconds() -> None:
    assert runner.DEFAULT_TIMEOUT_S == 15.0

    signature = inspect.signature(run_qemu_harvest)
    assert signature.parameters["timeout"].default == runner.DEFAULT_TIMEOUT_S


def test_child_runs_with_scratch_as_cwd_never_the_host_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "repo"
    (target / ".git").mkdir(parents=True)
    ifs = target / "build" / "cove.ifs"
    ifs.parent.mkdir()
    ifs.write_bytes(b"ifs")
    qemu = _write_serial(tmp_path, _frame())

    seen: dict[str, object] = {}
    real_popen = subprocess.Popen

    def spy(argv: object, **kwargs: object) -> subprocess.Popen[bytes]:
        seen["cwd"] = kwargs.get("cwd")
        return real_popen(argv, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.subprocess, "Popen", spy)

    run_qemu_harvest(ifs, qemu=qemu, timeout=5)

    cwd = Path(str(seen["cwd"]))
    assert cwd.is_relative_to(target / ".scratch"), f"{cwd} is not under .scratch/"


def test_tcp_drain_does_not_hang_when_a_grandchild_holds_the_pipe(
    tmp_path: Path,
) -> None:
    ifs = tmp_path / "cove.ifs"
    ifs.write_bytes(b"ifs")
    _require_free_guest_port()
    frame = _frame(b"adcg-tcp")
    (tmp_path / "frame.txt").write_text(frame, encoding="utf-8")
    # The guest sends the frame, then leaves a grandchild alive that inherits
    # stdout and never exits: a blocking read-to-EOF would hang the host.
    qemu = _fake_qemu(
        tmp_path,
        "import socket, subprocess\n"
        "s = socket.create_connection(('127.0.0.1', "
        f"{runner.GUEST_TCP_PORT}), timeout=4)\n"
        "s.sendall((H / 'frame.txt').read_bytes())\n"
        "s.close()\n"
        "subprocess.Popen(['sleep', '30'])\n"
        "sys.stdout.write('grandchild holds the pipe\\n')\n"
        "sys.stdout.flush()\n",
    )

    started = time.monotonic()
    result = run_qemu_harvest(ifs, qemu=qemu, transport="tcp", timeout=6)
    elapsed = time.monotonic() - started

    assert result.payload == b"adcg-tcp"
    assert elapsed < 6 + 2, f"drain blocked for {elapsed:.1f}s"
