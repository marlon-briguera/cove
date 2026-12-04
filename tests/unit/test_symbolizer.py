"""Behaviour tests for the QNX SDP host symbolizer."""

from __future__ import annotations

from pathlib import Path

import pytest

from cove import symbolizer
from cove.framing import FramePayload
from cove.runner import RunnerError
from cove.symbolizer import symbolize_frame

ROOT = Path(__file__).resolve().parents[2]

SAMPLE_SOURCE = """\
int hal_post(void)
{
    g_hits++;
    return g_hits;
}

int hal_recover(int channel)
{
    if (channel < 0) {
        return -1;
    }
    return hal_post();
}
"""

PC_PAYLOAD = b"".join(
    pc.to_bytes(8, "little") for pc in (0x400100, 0x400200)
)


def _gcov_text(counts: dict[int, str] | None = None, *, source: str = "fixtures/hal.c") -> str:
    """A ``.gcov`` body: ``<count>:<line>:<source text>``."""
    counts = counts or {}
    rows = [
        f"-:    0:Source:{source}",
        "-:    0:Graph:hal.gcno",
        "-:    0:Data:hal.gcda",
        "-:    0:Runs:1",
    ]
    for number in range(1, len(SAMPLE_SOURCE.splitlines()) + 1):
        rows.append(f"{counts.get(number, '-'):>9}:{number:>5}:line {number}")
    return "\n".join(rows) + "\n"


def _tool(tmp_path: Path, name: str, body: str) -> Path:
    script = tmp_path / name
    script.write_text("#!/usr/bin/env bash\nset -eu\n" + body, encoding="utf-8")
    script.chmod(0o755)
    return script


def _frame(
    payload: bytes | None = None, *, mode: str = "gcov", seq: int = 1
) -> FramePayload:
    if payload is None:
        payload = PC_PAYLOAD if mode == "pc" else b"adcg-bytes"
    return FramePayload(version=1, mode=mode, seq=seq, payload=payload, crc32_hex="0" * 8)


def _repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    (target / "fixtures").mkdir(parents=True)
    (target / "fixtures" / "hal.c").write_text(SAMPLE_SOURCE, encoding="utf-8")
    return target


def _gcov_stub(tmp_path: Path, counts: dict[int, str] | None = None) -> Path:
    (tmp_path / "out.gcov").write_text(
        _gcov_text(counts if counts is not None else {1: "1", 4: "1"}),
        encoding="utf-8",
    )
    # `-t` puts the annotated body on stdout, exactly like the real tool.
    return _tool(
        tmp_path,
        "ntox86_64-gcov",
        'printf "adcg" > hal.gcda\n'
        f"cat '{tmp_path / 'out.gcov'}'\n",
    )


def test_gcov_mode_builds_a_canonical_sorted_harvest(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    gcno = tmp_path / "hal.gcno"
    gcno.write_bytes(b"notes")
    gcov = _gcov_stub(
        tmp_path, {1: "2", 3: "2", 4: "2", 7: "1", 9: "1", 10: "#####", 12: "1"}
    )

    harvest = symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov
    )

    assert harvest.mode == "gcov"
    assert harvest.lines == {
        "fixtures/hal.c": {1: 2, 3: 2, 4: 2, 7: 1, 9: 1, 10: 0, 12: 1}
    }
    # Zero-hit executable lines stay present, keys are sorted.
    assert list(harvest.lines["fixtures/hal.c"]) == sorted(harvest.lines["fixtures/hal.c"])


def test_gcov_staging_lives_under_scratch_and_is_cleaned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(tmp_path)
    (target / ".git").mkdir()
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(b"notes")
    entered: list[Path] = []

    def record(stage: Path) -> Path:
        entered.append(stage)
        return stage

    monkeypatch.setattr(symbolizer, "_entered_stage", record)

    symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=_gcov_stub(tmp_path)
    )

    assert entered, "gcov must run inside a staging dir"
    staging = entered[0]
    assert staging.is_relative_to(target / ".scratch"), f"{staging} is not under .scratch/"
    assert not staging.exists(), "the staging dir must be removed after symbolizing"


def test_staging_never_uses_the_host_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = _repo(tmp_path)
    (target / ".git").mkdir()
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(b"notes")
    dirs: list[object] = []
    real_mkdtemp = symbolizer.tempfile.mkdtemp

    def record(*args: object, **kwargs: object) -> str:
        dirs.append(kwargs.get("dir"))
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(symbolizer.tempfile, "mkdtemp", record)

    symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=_gcov_stub(tmp_path)
    )

    assert dirs and all(Path(str(d)).is_relative_to(target / ".scratch") for d in dirs)


def test_gcov_without_a_gcno_is_a_clean_value_error(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()

    with pytest.raises(ValueError, match="gcno"):
        symbolize_frame(
            _frame(),
            mode="gcov",
            gcno=tmp_path / "absent.gcno",
            source_root=target,
            gcov="/bin/true",
        )


def test_gcov_tool_failure_raises_runner_error(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    gcno = tmp_path / "hal.gcno"
    gcno.write_bytes(b"notes")
    gcov = _tool(tmp_path, "ntox86_64-gcov", "echo 'boom: bad notes' >&2\nexit 1\n")

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(_frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov)

    assert "gcov" in str(excinfo.value).lower()


def test_gcov_body_without_executable_lines_raises_runner_error(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    gcno = tmp_path / "hal.gcno"
    gcno.write_bytes(b"notes")
    gcov = _tool(
        tmp_path, "ntox86_64-gcov", 'printf "           -:    0:Source:x.c\\n"\n'
    )

    with pytest.raises(RunnerError):
        symbolize_frame(_frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov)


def test_pc_mode_symbolizes_pcs_through_addr2line(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    # addr2line -f prints the function name, then the `file:line`, per PC.
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{source}:3\\n'\n"
        f"printf 'hal_recover\\n{source}:9\\n'\n",
    )

    harvest = symbolize_frame(
        _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
    )

    assert harvest.mode == "pc"
    assert harvest.lines == {"fixtures/hal.c": {3: 1, 9: 1}}
    # Repo-relative, never the host-absolute staging path.
    assert all(not Path(file).is_absolute() for file in harvest.lines)


def test_pc_mode_without_an_elf_is_a_clean_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ELF"):
        symbolize_frame(
            _frame(mode="pc"),
            mode="pc",
            elf=tmp_path / "absent.elf",
            source_root=tmp_path,
            addr2line="/bin/true",
        )


def test_pc_addr2line_failure_raises_runner_error(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    addr2line = _tool(tmp_path, "ntox86_64-addr2line", "echo nope >&2\nexit 3\n")

    with pytest.raises(RunnerError):
        symbolize_frame(
            _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
        )


def test_pc_payload_must_be_whole_pcs(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")

    with pytest.raises(ValueError, match="8-byte"):
        symbolize_frame(
            _frame(b"short", mode="pc"),
            mode="pc",
            elf=elf,
            source_root=target,
            addr2line="/bin/true",
        )


def test_mode_must_match_the_frame(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()

    with pytest.raises(ValueError, match="mode"):
        symbolize_frame(
            _frame(mode="gcov"),
            mode="pc",
            elf=tmp_path / "x.elf",
            source_root=target,
            addr2line="/bin/true",
        )


def test_unknown_mode_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()

    with pytest.raises(ValueError, match="mode"):
        symbolize_frame(_frame(mode="gcov"), mode="telepathy", source_root=target)


@pytest.mark.skipif(
    not Path("/home/pancho/qnx800/host/linux/x86_64/usr/bin/ntox86_64-gcov").is_file(),
    reason="QNX SDP host tools not installed",
)
def test_real_ntox86_64_gcov_is_discoverable() -> None:
    found = symbolizer.find_tool("ntox86_64-gcov")

    assert found is not None
    assert Path(found).name == "ntox86_64-gcov"
    assert Path(found).is_file()


def test_paths_outside_the_source_root_are_rejected_not_keyed(
    tmp_path: Path,
) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    outside = tmp_path / "outside" / "hal.c"
    outside.parent.mkdir()
    outside.write_text(SAMPLE_SOURCE, encoding="utf-8")

    assert symbolizer._repo_relative(str(outside), target) is None
    assert symbolizer._repo_relative("../outside/hal.c", target) is None


def test_pc_mode_rejects_a_path_outside_the_source_root(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    outside = tmp_path / "outside.c"
    outside.write_text(SAMPLE_SOURCE, encoding="utf-8")
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{outside}:3\\n'\n",
    )

    with pytest.raises(ValueError, match="outside"):
        symbolize_frame(
            _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
        )
