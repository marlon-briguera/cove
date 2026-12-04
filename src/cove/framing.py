"""Parser for the checksummed `@@COVE_START@@ ... @@COVE_END@@` serial frame."""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from dataclasses import dataclass
from typing import Literal

_START = "@@COVE_START@@"
_END = "@@COVE_END@@"
_FIELD = re.compile(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$")
_REQUIRED = ("VERSION", "MODE", "SEQ", "PAYLOAD_BASE64", "CRC32")
_MODES = ("gcov", "pc")
TAIL_LINES = 15


@dataclass(frozen=True)
class FramePayload:
    version: int
    mode: Literal["gcov", "pc"]
    seq: int
    payload: bytes
    crc32_hex: str


class FrameError(Exception):
    """A frame that cannot be trusted; `tail_lines` holds the serial tail."""

    def __init__(self, code: str, message: str, tail_lines: tuple[str, ...]) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.tail_lines = tail_lines


def split_lines(text: str) -> list[str]:
    """Split serial text on ``\n``, dropping one optional trailing ``\r``.

    A lone ``\r`` is payload, never a line break (unlike ``str.splitlines``).
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _corrupt(message: str, lines: list[str]) -> FrameError:
    return FrameError("ERR_FRAME_CORRUPT", message, tuple(lines[-TAIL_LINES:]))


def _fields(lines: list[str], tail: list[str]) -> dict[str, str]:
    starts = [i for i, line in enumerate(lines) if line == _START]
    ends = [i for i, line in enumerate(lines) if line == _END]
    if not starts or not ends:
        raise _corrupt("missing @@COVE_START@@/@@COVE_END@@ markers", tail)
    if len(starts) > 1:
        raise _corrupt("nested or duplicate @@COVE_START@@ marker", tail)
    if len(ends) > 1:
        raise _corrupt("extra @@COVE_END@@ marker", tail)
    start, end = starts[0], ends[0]
    if end < start:
        raise _corrupt("@@COVE_END@@ before @@COVE_START@@", tail)

    fields: dict[str, str] = {}
    for line in lines[start + 1 : end]:
        match = _FIELD.match(line)
        if not match:
            continue
        name = match.group(1)
        if name not in _REQUIRED:  # unrelated boot-log KEY=VALUE noise
            continue
        if name in fields:
            raise _corrupt(f"duplicate frame field: {name}", tail)
        fields[name] = match.group(2)

    missing = [name for name in _REQUIRED if name not in fields]
    if missing:
        raise _corrupt(f"missing frame field(s): {', '.join(missing)}", tail)
    return fields


def _int_field(fields: dict[str, str], name: str, tail: list[str]) -> int:
    try:
        return int(fields[name])
    except ValueError:
        raise _corrupt(f"{name} is not an integer: {fields[name]!r}", tail) from None


def extract_frame(raw_serial_text: str) -> FramePayload:
    """Return the verified frame, discarding interleaved boot-log noise.

    Raises `FrameError` with `code="ERR_FRAME_CORRUPT"` on missing markers,
    malformed fields, or a CRC32 mismatch, keeping the last 15 serial lines.
    """
    lines = split_lines(raw_serial_text)
    fields = _fields(lines, lines)

    version = _int_field(fields, "VERSION", lines)
    if version != 1:
        raise _corrupt(f"unsupported VERSION: {version}", lines)

    mode = fields["MODE"]
    if mode not in _MODES:
        raise _corrupt(f"MODE must be one of {_MODES}, got {mode!r}", lines)

    try:
        payload = base64.b64decode(fields["PAYLOAD_BASE64"], validate=True)
    except (binascii.Error, ValueError):
        raise _corrupt("PAYLOAD_BASE64 is not valid base64", lines) from None

    expected = f"{zlib.crc32(payload):08x}"
    actual = fields["CRC32"].lower()
    if actual != expected:
        raise _corrupt(f"CRC32 mismatch: expected {expected}, got {actual}", lines)

    return FramePayload(
        version=version,
        mode=mode,
        seq=_int_field(fields, "SEQ", lines),
        payload=payload,
        crc32_hex=actual,
    )
