import base64
import zlib

import pytest

from cove.framing import FrameError, FramePayload, extract_frame

BOOT_LOG = """\
QNX Neutrino 8.0.0 x86_64
Copyright 2024 BlackBerry Limited
Welcome to QNX
Starting devc-ser8250
[0] boot ok
"""


def _frame(
    payload: bytes,
    *,
    version: int = 1,
    mode: str = "gcov",
    seq: int = 1,
    crc: str | None = None,
) -> str:
    encoded = base64.b64encode(payload).decode("ascii")
    checksum = crc if crc is not None else f"{zlib.crc32(payload):08x}"
    return (
        "@@COVE_START@@\n"
        f"VERSION={version}\n"
        f"MODE={mode}\n"
        f"SEQ={seq}\n"
        f"PAYLOAD_BASE64={encoded}\n"
        f"CRC32={checksum}\n"
        "@@COVE_END@@\n"
    )


def test_extracts_valid_frame_payload() -> None:
    raw = BOOT_LOG + _frame(b"hello qnx", mode="pc", seq=7) + BOOT_LOG

    frame = extract_frame(raw)

    assert frame == FramePayload(
        version=1,
        mode="pc",
        seq=7,
        payload=b"hello qnx",
        crc32_hex=f"{zlib.crc32(b'hello qnx'):08x}",
    )


def test_discards_interleaved_boot_logs_before_and_after() -> None:
    payload = bytes(range(256))
    raw = "noise\n" + _frame(payload) + "tail noise\nmore noise\n"

    assert extract_frame(raw).payload == payload


def test_corrupt_crc_raises_frame_corrupt_with_tail() -> None:
    raw = BOOT_LOG + _frame(b"payload", crc="deadbeef")

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    err = excinfo.value
    assert err.code == "ERR_FRAME_CORRUPT"
    assert err.tail_lines == tuple(raw.splitlines()[-15:])


def test_missing_markers_preserve_last_15_lines() -> None:
    raw = "\n".join(f"serial-line-{n}" for n in range(1, 31))

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    err = excinfo.value
    assert err.code == "ERR_FRAME_CORRUPT"
    assert err.tail_lines == tuple(raw.splitlines()[-15:])
    assert len(err.tail_lines) == 15


def test_missing_end_marker_is_frame_corrupt() -> None:
    raw = _frame(b"payload").replace("@@COVE_END@@\n", "")

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_bad_base64_is_frame_corrupt() -> None:
    raw = (
        "@@COVE_START@@\nVERSION=1\nMODE=gcov\nSEQ=1\n"
        "PAYLOAD_BASE64=not base64!!\nCRC32=00000000\n@@COVE_END@@\n"
    )

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_empty_payload_has_zero_crc() -> None:
    frame = extract_frame(_frame(b""))

    assert frame.payload == b""
    assert frame.crc32_hex == "00000000"


def test_uppercase_crc_is_accepted() -> None:
    payload = b"case test"
    raw = _frame(payload, crc=f"{zlib.crc32(payload):08X}")

    assert extract_frame(raw).payload == payload


def test_unsupported_mode_is_frame_corrupt() -> None:
    raw = _frame(b"payload", mode="telepathy")

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_nested_start_marker_is_frame_corrupt() -> None:
    raw = _frame(b"payload").replace(
        "VERSION=1\n", "VERSION=1\n@@COVE_START@@\n", 1
    )

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_duplicate_required_field_is_frame_corrupt() -> None:
    raw = _frame(b"payload").replace("MODE=gcov\n", "MODE=gcov\nMODE=pc\n")

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_unsupported_version_is_frame_corrupt() -> None:
    raw = _frame(b"payload", version=2)

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_extra_end_marker_after_frame_is_frame_corrupt() -> None:
    raw = _frame(b"payload") + "@@COVE_END@@\n"

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_end_marker_before_frame_is_frame_corrupt() -> None:
    raw = "@@COVE_END@@\n" + _frame(b"payload")

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_crlf_line_endings_are_accepted() -> None:
    raw = _frame(b"crlf-payload").replace("\n", "\r\n")

    assert extract_frame(raw).payload == b"crlf-payload"


def test_a_lone_cr_is_payload_not_a_line_break() -> None:
    # Splitting on a lone \r would manufacture a whole end-marker line out of a
    # marker that is still being written on. Only \n ends a serial line.
    raw = _frame(b"payload").replace("@@COVE_END@@\n", "@@COVE_END@@\rmore\n")

    with pytest.raises(FrameError) as excinfo:
        extract_frame(raw)

    assert excinfo.value.code == "ERR_FRAME_CORRUPT"


def test_ignores_unrelated_wire_fields_in_interleaved_log() -> None:
    payload = b"interleaved"
    raw = (
        "@@COVE_START@@\n"
        "VERSION=1\n"
        "CPU=0\n"
        "MODE=gcov\n"
        "CPU=1\n"
        "SEQ=4\n"
        f"PAYLOAD_BASE64={base64.b64encode(payload).decode('ascii')}\n"
        f"CRC32={zlib.crc32(payload):08x}\n"
        "@@COVE_END@@\n"
    )

    assert extract_frame(raw).payload == payload


def test_decodes_with_kernel_log_between_fields() -> None:
    payload = b"interleaved"
    raw = (
        "@@COVE_START@@\n"
        "VERSION=1\n"
        "QNX Neutrino 8.0.0 x86_64\n"
        "MODE=gcov\n"
        "[0] boot ok\n"
        "SEQ=3\n"
        f"PAYLOAD_BASE64={base64.b64encode(payload).decode('ascii')}\n"
        "Starting devc-ser8250\n"
        f"CRC32={zlib.crc32(payload):08x}\n"
        "@@COVE_END@@\n"
    )

    assert extract_frame(raw).payload == payload
