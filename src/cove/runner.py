"""Ephemeral ``qemu-system-x86_64`` boot harness for live QNX harvests.

One call boots one throw-away VM, reads exactly one ``@@COVE_START@@ ...
@@COVE_END@@`` frame from ``/dev/ser1`` (or from a TCP sink) and reaps the child.
Nothing here ever touches Docker, KVM/libvirt or the host ``/tmp``.
"""

from __future__ import annotations

import os
import select
import selectors
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from cove.framing import FrameError, FramePayload, extract_frame
from cove.models import _staging_dir

ERR_QEMU_TIMEOUT = "ERR_QEMU_TIMEOUT"
ERR_FRAME_CORRUPT = "ERR_FRAME_CORRUPT"
ERR_TCP_TRANSPORT = "ERR_TCP_TRANSPORT"

# The last 15 serial lines are always kept on an error; see cove.framing.
TAIL_LINES = 15
DEFAULT_TIMEOUT_S = 15.0
TRANSPORTS = ("ser1", "tcp")
# The target-side exporter's default (coverage_resmgr.c COVE_TCP_PORT).
GUEST_TCP_PORT = 5005
_END = b"@@COVE_END@@"


class RunnerError(Exception):
    """A live harvest that cannot be trusted; ``tail_lines`` holds the serial tail."""

    def __init__(
        self, code: str, message: str, tail_lines: tuple[str, ...] = ()
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.tail_lines = tuple(tail_lines)


def _tail(text: str) -> tuple[str, ...]:
    return tuple(text.splitlines()[-TAIL_LINES:])


def _qemu_path(qemu: str | None, search_path: str | None) -> str:
    if qemu is not None:
        if not Path(qemu).is_file():
            raise ValueError(f"qemu-system-x86_64 not found: {qemu}")
        return str(qemu)
    found = shutil.which("qemu-system-x86_64", path=search_path)
    if found is None:
        raise ValueError("qemu-system-x86_64 not found on PATH")
    return found


def _argv(qemu: str, ifs: Path, *, net: bool = False) -> list[str]:
    """Explicit argv elements: no shell, so a path with spaces stays one argument.

    ``ifs`` is resolved because the child runs with ``cwd=.scratch``; a relative
    ``--ifs`` would otherwise resolve against the staging dir and vanish.
    """
    argv = [
        qemu,
        "-cpu", "max",
        "-m", "256",
        "-nographic",
        "-no-reboot",
        "-kernel", str(ifs.resolve()),
    ]
    if net:
        # slirp only: a guest connect to 10.0.2.2:COVE_TCP_PORT lands on the
        # host's loopback listener. hostfwd is the opposite direction, so it is
        # deliberately not used here.
        argv += ["-netdev", "user,id=cove", "-device", "e1000,netdev=cove"]
    return argv


def _spawn(argv: list[str], cwd: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
        shell=False,
    )


def _terminate(proc: subprocess.Popen[bytes]) -> None:
    """terminate -> wait -> kill -> wait, so no VM outlives a harvest."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            proc.kill()
    proc.wait(timeout=10)


def _echo(chunk: bytes, enabled: bool) -> None:
    if enabled:
        print(chunk.decode("utf-8", "replace"), end="", file=sys.stderr)


def _serial_harvest(
    qemu: str, ifs: Path, scratch: Path, timeout: float, debug_serial: bool
) -> FramePayload:
    proc = _spawn(_argv(qemu, ifs), scratch)
    assert proc.stdout is not None
    selector = selectors.DefaultSelector()
    selector.register(proc.stdout, selectors.EVENT_READ)
    deadline = time.monotonic() + timeout
    seen = b""
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break  # timeout is reported below, with the tail we have
            if not selector.select(remaining):
                continue  # bounded wait expired; the deadline check above owns it
            chunk = os.read(proc.stdout.fileno(), 65536)
            if not chunk:
                break  # guest closed the wire; parse whatever arrived
            seen += chunk
            _echo(chunk, debug_serial)
            if _END in seen:
                break
    finally:
        selector.close()
        _terminate(proc)
        proc.stdout.close()

    text = seen.decode("utf-8", "replace")
    try:
        return extract_frame(text)
    except FrameError as error:
        if _END not in seen:
            exited = proc.returncode
            detail = (
                f"qemu exited with status {exited} before a complete frame"
                if exited not in (None, 0)
                else f"no complete frame from {ifs.name} within {timeout:g}s"
            )
            raise RunnerError(ERR_QEMU_TIMEOUT, detail, error.tail_lines) from None
        raise RunnerError(ERR_FRAME_CORRUPT, error.message, error.tail_lines) from None


def _drain(proc: subprocess.Popen[bytes], limit: int = 65536, budget: float = 0.2) -> str:
    """Bounded read of whatever serial QEMU left buffered after it was reaped.

    A bare ``read()`` would hang if a grandchild still holds the pipe, so this
    is non-blocking and stops after ``limit`` bytes or ``budget`` seconds.
    """
    assert proc.stdout is not None
    fd = proc.stdout.fileno()
    os.set_blocking(fd, False)
    chunks: list[bytes] = []
    total = 0
    deadline = time.monotonic() + budget
    try:
        while total < limit:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            readable, _, _ = select.select([fd], [], [], remaining)
            if not readable:
                break
            try:
                chunk = os.read(fd, min(65536, limit - total))
            except BlockingIOError:
                continue
            except OSError:
                break
            if not chunk:
                break  # EOF: the last writer closed
            chunks.append(chunk)
            total += len(chunk)
    finally:
        proc.stdout.close()
    return b"".join(chunks).decode("utf-8", "replace")


def _accept_frame(
    listener: socket.socket, deadline: float, debug_serial: bool
) -> str | None:
    """One host-side connection carrying one frame, or None when nothing arrived."""
    listener.settimeout(max(0.0, deadline - time.monotonic()))
    try:
        connection, _ = listener.accept()
    except OSError:  # includes socket.timeout
        return None
    with connection:
        connection.settimeout(max(0.0, deadline - time.monotonic()))
        data = b""
        try:
            while _END not in data:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                data += chunk
        except OSError:  # includes socket.timeout
            pass
    _echo(data, debug_serial)
    return data.decode("utf-8", "replace") if data else None


def _tcp_harvest(
    qemu: str, ifs: Path, scratch: Path, timeout: float, debug_serial: bool
) -> FramePayload:
    # The guest always connects to 10.0.2.2:<GUEST_TCP_PORT>; slirp maps that to
    # the host loopback, so the host must be the process listening on that port.
    try:
        listener = socket.create_server(("127.0.0.1", GUEST_TCP_PORT))
    except OSError as error:
        raise RunnerError(
            ERR_TCP_TRANSPORT,
            f"cannot listen on 127.0.0.1:{GUEST_TCP_PORT} for the guest TCP "
            f"harvest: {error} (no fallback to /dev/ser1)",
        ) from None
    deadline = time.monotonic() + timeout
    proc = _spawn(_argv(qemu, ifs, net=True), scratch)
    assert proc.stdout is not None
    try:
        frame_text = _accept_frame(listener, deadline, debug_serial)
    finally:
        listener.close()
        _terminate(proc)
        # shortcut: the serial tail is drained only after the TCP window, so a
        # guest that writes >limit bytes to serial before its TCP connect would
        # lose the surplus; drain both concurrently if that ever appears.
        serial = _drain(proc)

    tail = _tail(serial)
    if frame_text is None:
        raise RunnerError(
            ERR_TCP_TRANSPORT,
            f"tcp harvest on 127.0.0.1:{GUEST_TCP_PORT} received no frame "
            f"within {timeout:g}s (no fallback to /dev/ser1)",
            tail,
        )
    try:
        return extract_frame(frame_text)
    except FrameError as error:
        raise RunnerError(
            ERR_FRAME_CORRUPT, error.message, error.tail_lines or tail
        ) from None


def run_qemu_harvest(
    ifs_path: Path,
    *,
    transport: str = "ser1",
    timeout: float = DEFAULT_TIMEOUT_S,
    debug_serial: bool = False,
    qemu: str | None = None,
    search_path: str | None = None,
) -> FramePayload:
    """Boot ``ifs_path`` once and return its verified frame.

    ``transport="tcp"`` fails closed with ``ERR_TCP_TRANSPORT``; it never falls
    back to serial, to ``--demo`` or to cached fixtures.
    """
    ifs = Path(ifs_path)
    if not ifs.is_file():
        raise ValueError(f"IFS image not found: {ifs}")
    if transport not in TRANSPORTS:
        raise ValueError(f"unknown transport {transport!r}; expected one of {TRANSPORTS}")
    if timeout <= 0:
        raise ValueError(f"timeout must be positive, got {timeout!r}")
    qemu_exe = _qemu_path(qemu, search_path)
    # Any stray QEMU file (a monitor socket, a lock) lands in .scratch, never here.
    scratch = _staging_dir(ifs)

    if transport == "tcp":
        return _tcp_harvest(qemu_exe, ifs, scratch, timeout, debug_serial)
    return _serial_harvest(qemu_exe, ifs, scratch, timeout, debug_serial)
