"""Behaviour tests for the QNX SDP host symbolizer."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable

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
        body = SAMPLE_SOURCE.splitlines()[number - 1]
        rows.append(f"{counts.get(number, '-'):>9}:{number:>5}:{body}")
    return "\n".join(rows) + "\n"


def _tool(tmp_path: Path, name: str, body: str) -> Path:
    script = tmp_path / name
    script.write_text("#!/usr/bin/env bash\nset -eu\n" + body, encoding="utf-8")
    script.chmod(0o755)
    return script


def _check_block(tmp_path: Path) -> str:
    """Bash that records argv + cwd to disk so a test can assert on them."""
    return (
        f"printf '%s\\n' \"$PWD\" > '{tmp_path / 'tool.cwd'}'\n"
        f"printf '%s\\n' \"$@\" > '{tmp_path / 'tool.argv'}'\n"
    )


def _assert_invocations(
    tmp_path: Path, expected_argv: list[str], *, cwd_check: Callable[[Path], bool]
) -> None:
    recorded = (tmp_path / "tool.argv").read_text(encoding="utf-8").splitlines()
    assert recorded == expected_argv, f"unexpected argv: {recorded}"
    cwd = Path((tmp_path / "tool.cwd").read_text(encoding="utf-8").strip()).resolve()
    assert cwd_check(cwd), f"tool ran in an unexpected cwd: {cwd}"


def _frame(
    payload: bytes | None = None, *, mode: str = "gcov", seq: int = 1
) -> FramePayload:
    if payload is None:
        payload = PC_PAYLOAD if mode == "pc" else b"adcg-bytes"
    return FramePayload(version=1, mode=mode, seq=seq, payload=payload, crc32_hex="0" * 8)


def _repo(tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    # A self-contained checkout: staging must resolve to this .scratch/, not the
    # enclosing worktree's, so the test never writes into the real repo.
    (target / ".git").mkdir(parents=True)
    (target / "fixtures").mkdir()
    # The .gcno records qnx_agent/ as the compilation dir; it must exist.
    (target / "qnx_agent").mkdir()
    (target / "fixtures" / "hal.c").write_text(SAMPLE_SOURCE, encoding="utf-8")
    return target


def _gcno_bytes(comp_dir: Path, recorded: str = "../fixtures/hal.c") -> bytes:
    """A minimal .gcno: 12-byte header, then the length-prefixed comp-dir and path."""
    chunks = [
        comp_dir.as_posix().encode() + b"\x00",
        recorded.encode() + b"\x00",
    ]
    body = b""
    for chunk in chunks:
        body += len(chunk).to_bytes(4, "little") + chunk
    return b"oncg\x00\x00\x00\x00" + b"\x00" * 8 + body


def _gcov_stub(
    tmp_path: Path,
    counts: dict[int, str] | None = None,
    *,
    expect_payload: bytes = b"adcg-bytes",
    expect_gcno: bytes | None = None,
    expect_source: str | None = None,
    expected_cwd: str | None = None,
) -> Path:
    (tmp_path / "out.gcov").write_text(
        _gcov_text(counts if counts is not None else {1: "1", 4: "1"}),
        encoding="utf-8",
    )
    # `-t` puts the annotated body on stdout, exactly like the real tool. Every
    # input gcov would consume is validated before any output is emitted.
    body = _check_block(tmp_path)
    body += "test \"$#\" -eq 4\n"
    body += "test \"$1\" = '-t' && test \"$2\" = '-o'\n"
    body += "test \"$3\" = 'hal.gcno' && test \"$4\" = 'hal.gcno'\n"
    if expect_gcno is not None:
        body += f"test \"$(sha256sum < hal.gcno | cut -d' ' -f1)\" = '{_sha256(expect_gcno)}'\n"
    body += f"test \"$(sha256sum < hal.gcda | cut -d' ' -f1)\" = '{_sha256(expect_payload)}'\n"
    if expect_source is not None:
        # The recorded source must be staged at the path gcov resolves.
        body += (
            f"test \"$(sha256sum < '{expect_source}' | cut -d' ' -f1)\" = "
            f"'{_sha256(SAMPLE_SOURCE.encode())}'\n"
        )
    if expected_cwd is not None:
        # Shell glob so a random staging dir can be matched by shape.
        body += f"case \"$PWD\" in {expected_cwd}) ;; *) false ;; esac\n"
    body += f"cat '{tmp_path / 'out.gcov'}'\n"
    return _tool(tmp_path, "ntox86_64-gcov", body)


def _sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def test_gcov_mode_builds_a_canonical_sorted_harvest(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    payload = _gcno_bytes(target / "qnx_agent")
    gcno.write_bytes(payload)
    (tmp_path / "expected.gcno").write_bytes(gcno.read_bytes())
    gcov = _gcov_stub(
        tmp_path,
        {1: "2", 3: "2", 4: "2", 7: "1", 9: "1", 10: "#####", 12: "1"},
        expect_gcno=payload,
        expect_source="../fixtures/hal.c",
        expected_cwd="*/obj",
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
    _assert_invocations(
        tmp_path,
        ["-t", "-o", "hal.gcno", "hal.gcno"],
        cwd_check=lambda cwd: cwd.is_relative_to((target / ".scratch").resolve())
        and cwd.name == "obj",
    )


def test_gcov_harvest_drops_counted_lines_the_scanner_calls_non_executable(
    tmp_path: Path,
) -> None:
    """gcov counts closing braces; the scanner does not, so neither may a harvest.

    A counted line 5 (``}``) and 8 (``{``) would otherwise be promoted into the
    lock as a stale line the moment ``apply`` writes it.
    """
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    gcov = _gcov_stub(
        tmp_path, {1: "1", 3: "1", 4: "1", 5: "1", 8: "1", 12: "1"}
    )

    harvest = symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov
    )

    assert harvest.lines == {"fixtures/hal.c": {1: 1, 3: 1, 4: 1, 12: 1}}


def test_gcov_harvest_fails_closed_when_every_line_is_non_executable(
    tmp_path: Path,
) -> None:
    """A body with only braces has no executable line: an empty harvest, not data."""
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    (tmp_path / "braces.gcov").write_text(
        "-:    0:Source:fixtures/hal.c\n"
        "-:    1:{\n"
        "    3:    2:}\n"
        "-:    3:{\n"
        "    1:    4:}\n",
        encoding="utf-8",
    )
    gcov = _tool(tmp_path, "ntox86_64-gcov", f"cat '{tmp_path / 'braces.gcov'}'")

    with pytest.raises(RunnerError) as raised:
        symbolize_frame(
            _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov
        )

    assert raised.value.code == "ERR_GCOV"


def test_gcov_harvest_filters_by_the_source_gcov_annotated_not_the_repo_copy(
    tmp_path: Path,
) -> None:
    """Counts were compiled from the recorded source; the tree may have moved on."""
    target = _repo(tmp_path)
    # The disk copy now has a brace at 9, the annotated body has code there.
    (target / "fixtures" / "hal.c").write_text(
        SAMPLE_SOURCE.replace("    if (channel < 0) {", "    }", 1),
        encoding="utf-8",
    )
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    gcov = _gcov_stub(tmp_path, {1: "1", 5: "1", 9: "1"})

    harvest = symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov
    )

    # gcov's body still says line 9 is code, so its count is kept; line 5 is a
    # brace there and dropped, whatever the repo copy now says.
    assert harvest.lines == {"fixtures/hal.c": {1: 1, 9: 1}}


def test_gcov_staging_lives_under_scratch_and_is_cleaned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    payload = _gcno_bytes(target / "qnx_agent")
    gcno.write_bytes(payload)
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
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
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


def test_staging_never_probes_the_host_temp_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")

    def forbidden(*args: object, **kwargs: object) -> str:
        raise AssertionError("staging must not probe the host temp dir")

    # The old validator probed the host temp dir to prove it was outside the
    # checkout; the checkout's own .scratch/ needs no such external look.
    monkeypatch.setattr(symbolizer.tempfile, "gettempdir", forbidden)

    assert symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=_gcov_stub(tmp_path)
    ).lines
    source = target / "fixtures" / "hal.c"
    pc_stub = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{source}:3\\n'\nprintf 'hal_recover\\n{source}:9\\n'\n",
    )
    assert symbolize_frame(
        _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=pc_stub
    ).lines


def test_pc_harvest_keeps_a_caller_relative_executable_path(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    # The host tool runs with cwd=.scratch/, so a caller-relative executable in
    # a sibling dir would vanish unless it is resolved against the caller's cwd.
    tool_dir = tmp_path / "bin"
    tool_dir.mkdir()
    addr2line = _tool(
        tool_dir,
        "fake-addr2line",
        f"printf 'hal_post\\n{source}:3\\n'\n"
        f"printf 'hal_recover\\n{source}:9\\n'\n",
    )
    relative = os.path.relpath(addr2line, Path.cwd())

    harvest = symbolize_frame(
        _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=relative
    )

    assert harvest.lines == {"fixtures/hal.c": {3: 1, 9: 1}}


def test_pc_harvest_keeps_a_bare_command_looking_up_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    tool_dir = tmp_path / "tools"
    tool_dir.mkdir()
    _tool(
        tool_dir,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{source}:3\\n'\n"
        f"printf 'hal_recover\\n{source}:9\\n'\n",
    )
    monkeypatch.setenv("PATH", f"{tool_dir}{os.pathsep}{os.environ['PATH']}")

    harvest = symbolize_frame(
        _frame(mode="pc"),
        mode="pc",
        elf=elf,
        source_root=target,
        addr2line="ntox86_64-addr2line",
    )

    assert harvest.lines == {"fixtures/hal.c": {3: 1, 9: 1}}


def test_bare_override_resolves_through_a_relative_path_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    # The tool runs with cwd=.scratch/, so a relative PATH entry ('bin') must be
    # made absolute before the spawn, in both discovery and explicit override.
    bin_dir = target / "bin"
    bin_dir.mkdir()
    _tool(
        bin_dir,
        "ntox86_64-gcov",
        f"printf '%s\\n' '-:    0:Source:{source}'\n"
        "printf '%s\\n' '        1:    1:line 1'\n",
    )
    _tool(
        bin_dir,
        "fake-addr2line",
        f"printf 'hal_post\\n{source}:3\\n'\n"
        f"printf 'hal_recover\\n{source}:9\\n'\n",
    )
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    monkeypatch.chdir(target)
    monkeypatch.setenv("PATH", f"bin{os.pathsep}{os.environ['PATH']}")

    # Automatic lookup (override None) must survive cwd=.scratch/.
    assert symbolizer._tool("ntox86_64-gcov", None) == str(
        (bin_dir / "ntox86_64-gcov").resolve()
    )
    assert symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target
    ).lines

    # An explicit bare override is a PATH lookup too, and must run.
    harvest = symbolize_frame(
        _frame(mode="pc"),
        mode="pc",
        elf=elf,
        source_root=target,
        addr2line="fake-addr2line",
    )

    assert harvest.lines == {"fixtures/hal.c": {3: 1, 9: 1}}


def test_tool_lookup_preserves_symlink_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # bin is a symlink to sdk/bin, so 'bin/..' means sdk/, not the checkout
    # root: lexical collapsing (abspath) would miss the tool that is there.
    repo = tmp_path / "repo"
    repo.mkdir()
    sdk = tmp_path / "sdk"
    (sdk / "bin").mkdir(parents=True)
    tool = _tool(sdk, "ntox86_64-gcov", "exit 0\n")
    (repo / "bin").symlink_to(sdk / "bin", target_is_directory=True)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("PATH", "bin/..")

    for found in (
        symbolizer.find_tool("ntox86_64-gcov", sdp=tmp_path / "no-sdp"),
        symbolizer._tool("ntox86_64-gcov", None),
    ):
        assert found is not None
        assert Path(found).is_file(), found
        assert os.path.realpath(found) == os.path.realpath(tool)

    # An explicit relative path with a separator keeps the same traversal.
    found = symbolizer._tool("ntox86_64-gcov", "bin/../ntox86_64-gcov")

    assert Path(found).is_file(), found
    assert os.path.realpath(found) == os.path.realpath(tool)


def test_a_bare_override_missing_on_the_caller_path_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A relative PATH entry can resolve from the child's cwd, not the caller's:
    # PATH='bin' from .scratch/ finds .scratch/bin, which the caller never sees.
    # The lookup must fail before the spawn, so the impostor can never run.
    repo = _repo(tmp_path)
    bin_dir = repo / ".scratch" / "bin"
    bin_dir.mkdir(parents=True)
    elf = repo / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    addr2line_marker = bin_dir / "addr2line.cwd"
    gcov_marker = bin_dir / "gcov.cwd"
    # The impostor writes the marker if it ever runs: a regression then fails
    # the assertion below instead of silently passing.
    _tool(
        bin_dir,
        "fake-addr2line",
        f"printf '%s\\n' \"$PWD\" > '{addr2line_marker}'\nexit 0\n",
    )
    _tool(
        bin_dir,
        "fake-gcov",
        f"printf '%s\\n' \"$PWD\" > '{gcov_marker}'\nexit 0\n",
    )
    gcno = repo / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(repo / "qnx_agent"))
    monkeypatch.chdir(repo)

    # addr2line runs with cwd=.scratch/, where PATH='bin' resolves to the impostor.
    monkeypatch.setenv("PATH", f"bin{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(RunnerError) as excinfo:
        symbolizer._tool("ntox86_64-addr2line", "fake-addr2line")
    assert excinfo.value.code == "ERR_TOOL_NOT_FOUND"
    assert "fake-addr2line" in str(excinfo.value)

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(mode="pc"),
            mode="pc",
            elf=elf,
            source_root=repo,
            addr2line="fake-addr2line",
        )
    assert excinfo.value.code == "ERR_TOOL_NOT_FOUND"
    assert not addr2line_marker.exists()

    # gcov runs with cwd=.scratch/gcov-*/obj, where PATH='../../bin' resolves to
    # the same impostor directory.
    monkeypatch.setenv("PATH", f"../../bin{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(RunnerError) as excinfo:
        symbolizer._tool("ntox86_64-gcov", "fake-gcov")
    assert excinfo.value.code == "ERR_TOOL_NOT_FOUND"
    assert "fake-gcov" in str(excinfo.value)

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(), mode="gcov", gcno=gcno, source_root=repo, gcov="fake-gcov"
        )
    assert excinfo.value.code == "ERR_TOOL_NOT_FOUND"
    assert not gcov_marker.exists()


def test_staging_rejects_a_scratch_dir_outside_the_repo(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    # Reject an override that is adjacent to the checkout, and one that is a
    # real directory inside it but not the .scratch/ root (checkout/build).
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    inside_checkout_but_not_scratch = target / "build"
    inside_checkout_but_not_scratch.mkdir()

    for rejected in (outside, inside_checkout_but_not_scratch):
        with pytest.raises(ValueError, match="outside"):
            symbolize_frame(
                _frame(),
                mode="gcov",
                gcno=gcno,
                source_root=target,
                gcov=_gcov_stub(tmp_path),
                scratch=rejected,
            )
        assert not list(rejected.iterdir()), f"nothing may be staged in {rejected}"

    # A subdirectory strictly inside .scratch/ is the one accepted override.
    inside = target / ".scratch" / "nested"
    symbolize_frame(
        _frame(),
        mode="gcov",
        gcno=gcno,
        source_root=target,
        gcov=_gcov_stub(tmp_path),
        scratch=inside,
    )
    assert inside.is_dir()


def test_staging_rejects_a_scratch_override_that_is_a_symlink(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    outside = tmp_path / "outside"
    outside.mkdir()
    link = target / "link-scratch"
    link.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="symlink"):
        symbolize_frame(
            _frame(),
            mode="gcov",
            gcno=gcno,
            source_root=target,
            gcov=_gcov_stub(tmp_path),
            scratch=link,
        )

    assert not list(outside.iterdir()), "a symlink must never widen the staging root"


def test_staging_rejects_a_symlinked_scratch_that_escapes(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (target / ".scratch").symlink_to(outside, target_is_directory=True)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))

    with pytest.raises(ValueError, match="outside"):
        symbolize_frame(
            _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=_gcov_stub(tmp_path)
        )

    assert not list(outside.iterdir()), "a symlink must never widen the staging root"


def test_both_tools_run_inside_an_accepted_scratch_override(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    source = target / "fixtures" / "hal.c"
    elf = target / "hal.elf"
    elf.write_bytes(b"\x7fELF-override")
    nested = target / ".scratch" / "nested"

    gcov = _gcov_stub(tmp_path, expected_cwd="*/nested/*/obj")
    symbolize_frame(
        _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov, scratch=nested
    )

    # addr2line gets the override itself as cwd, not the checkout's .scratch/.
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        _check_block(tmp_path)
        + f"test \"$PWD\" = '{nested.resolve()}'\n"
        + f"printf 'hal_post\\n{source}:3\\n'\n"
        + f"printf 'hal_recover\\n{source}:9\\n'\n",
    )
    symbolize_frame(
        _frame(mode="pc"),
        mode="pc",
        elf=elf,
        source_root=target,
        addr2line=addr2line,
        scratch=nested,
    )
    _assert_invocations(
        tmp_path,
        ["-f", "-C", "-e", str(elf.resolve()), "0x400100", "0x400200"],
        cwd_check=lambda cwd: cwd == nested.resolve(),
    )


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
    (target / "fixtures").mkdir(parents=True)
    (target / "fixtures" / "hal.c").write_text(SAMPLE_SOURCE, encoding="utf-8")
    gcno = tmp_path / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(tmp_path))
    gcov = _tool(tmp_path, "ntox86_64-gcov", "echo 'boom: bad notes' >&2\nexit 1\n")

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(_frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov)

    assert "gcov" in str(excinfo.value).lower()


def test_gcov_body_without_executable_lines_raises_runner_error(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    gcno = tmp_path / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(tmp_path))
    gcov = _tool(
        tmp_path, "ntox86_64-gcov", 'printf "           -:    0:Source:x.c\\n"\n'
    )

    with pytest.raises(RunnerError):
        symbolize_frame(_frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov)


def test_gcov_timeout_is_a_runner_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = _repo(tmp_path)
    gcno = target / "fixtures" / "hal.gcno"
    gcno.write_bytes(_gcno_bytes(target / "qnx_agent"))
    # A real path, not a bare name: a bare name must resolve on the caller's
    # PATH before the spawn, and this test wants to reach the timeout.
    gcov = _tool(tmp_path, "ntox86_64-gcov", "exit 0\n")

    def hang(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd="ntox86_64-gcov", timeout=60)

    monkeypatch.setattr(symbolizer.subprocess, "run", hang)

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(), mode="gcov", gcno=gcno, source_root=target, gcov=gcov
        )

    assert "timeout" in str(excinfo.value).lower()


def test_pc_mode_symbolizes_pcs_through_addr2line(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = target / "hal.elf"
    elf_bytes = b"\x7fELF-pc-mode"
    elf.write_bytes(elf_bytes)
    scratch = (target / ".scratch").resolve()
    # addr2line -f prints the function name, then the `file:line`, per PC.
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        _check_block(tmp_path)
        + "test \"$1\" = '-f' && test \"$2\" = '-C' && test \"$3\" = '-e'\n"
        + f"test \"$4\" = '{elf.resolve()}'\n"
        + "test \"$#\" -eq 6\n"
        + "test \"$5\" = '0x400100' && test \"$6\" = '0x400200'\n"
        # The tool must run inside the checkout's staged .scratch/ ...
        + f"test \"$PWD\" = '{scratch}'\n"
        # ... and it must actually see the ELF bytes at the path it was given.
        + f"test \"$(sha256sum < '{elf.resolve()}' | cut -d' ' -f1)\" = "
        + f"'{_sha256(elf_bytes)}'\n"
        + f"printf 'hal_post\\n{source}:3\\n'\n"
        + f"printf 'hal_recover\\n{source}:9\\n'\n",
    )

    harvest = symbolize_frame(
        _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
    )

    assert harvest.mode == "pc"
    assert harvest.lines == {"fixtures/hal.c": {3: 1, 9: 1}}
    # Repo-relative, never the host-absolute staging path.
    assert all(not Path(file).is_absolute() for file in harvest.lines)
    # addr2line gets an absolute ELF and the validated .scratch/ as its cwd.
    _assert_invocations(
        tmp_path,
        ["-f", "-C", "-e", str(elf.resolve()), "0x400100", "0x400200"],
        cwd_check=lambda cwd: cwd == scratch,
    )


def test_pc_location_accepts_a_discriminator_suffix(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{source}:3 (discriminator 1)\\n'\n"
        f"printf 'hal_recover\\n{source}:9\\n'\n",
    )

    harvest = symbolize_frame(
        _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
    )

    assert harvest.lines == {"fixtures/hal.c": {3: 1, 9: 1}}


def test_pc_harvest_fails_when_any_pc_is_unresolved(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{source}:3\\n'\n"
        "printf '??\\n??:0\\n'\n",
    )

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
        )

    assert "partial" in str(excinfo.value).lower()


def test_pc_harvest_fails_when_addr2line_answers_fewer_pcs_than_sent(
    tmp_path: Path,
) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    addr2line = _tool(
        tmp_path, "ntox86_64-addr2line", f"printf 'hal_post\\n{source}:3\\n'"
    )

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
        )

    assert "returned 2 lines for 2 PCs" in str(excinfo.value)


def test_pc_harvest_fails_when_addr2line_answers_more_pcs_than_sent(
    tmp_path: Path,
) -> None:
    target = _repo(tmp_path)
    source = target / "fixtures" / "hal.c"
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    # Two PCs sent, three function/location pairs returned: an extra pair is
    # as untrustworthy as a missing one, so it must never be truncated away.
    addr2line = _tool(
        tmp_path,
        "ntox86_64-addr2line",
        f"printf 'hal_post\\n{source}:3\\n';"
        f"printf 'hal_recover\\n{source}:9\\n';"
        f"printf 'hal_extra\\n{source}:12\\n'",
    )

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(mode="pc"), mode="pc", elf=elf, source_root=target, addr2line=addr2line
        )

    assert "returned 6 lines for 2 PCs" in str(excinfo.value)
    assert "hal_extra" in excinfo.value.tail_lines[-2]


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


def test_pc_addr2line_timeout_is_a_runner_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "repo"
    target.mkdir()
    elf = tmp_path / "hal.elf"
    elf.write_bytes(b"\x7fELF")
    # A real path, not a bare name: a bare name must resolve on the caller's
    # PATH before the spawn, and this test wants to reach the timeout.
    addr2line = _tool(tmp_path, "ntox86_64-addr2line", "exit 0\n")

    def hang(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd="ntox86_64-addr2line", timeout=60)

    monkeypatch.setattr(symbolizer.subprocess, "run", hang)

    with pytest.raises(RunnerError) as excinfo:
        symbolize_frame(
            _frame(mode="pc"),
            mode="pc",
            elf=elf,
            source_root=target,
            addr2line=addr2line,
        )

    assert "timeout" in str(excinfo.value).lower()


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
    found = symbolizer.find_tool("ntox86_64-gcov", sdp=symbolizer.QNX_SDP)

    assert found is not None
    assert Path(found).name == "ntox86_64-gcov"
    assert Path(found).is_file()


def test_find_tool_honours_qnx_sdp_when_sdp_is_not_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A non-default SDK on QNX_SDP, with no host tool anywhere on PATH.
    sdk = tmp_path / "fake-sdk"
    tool = sdk / "host" / "linux" / "x86_64" / "usr" / "bin" / "ntox86_64-gcov"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    tool.chmod(0o755)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("QNX_SDP", str(sdk))

    assert symbolizer.find_tool("ntox86_64-gcov") == str(tool.resolve())
    assert symbolizer.find_tool("ntox86_64-addr2line") is None


def test_find_tool_a_trailing_space_qnx_sdp_is_not_the_real_sdk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The raw value is used as the path, so '/sdk ' is not silently '/sdk'.
    sdk = tmp_path / "fake-sdk"
    tool = sdk / "host" / "linux" / "x86_64" / "usr" / "bin" / "ntox86_64-gcov"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    tool.chmod(0o755)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("QNX_SDP", f"{sdk} ")

    assert symbolizer._default_sdp() == Path(f"{sdk} ")
    assert symbolizer.find_tool("ntox86_64-gcov") is None


def test_find_tool_a_blank_qnx_sdp_is_not_the_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Blank means "no SDK", never a silent fall back to /home/pancho/qnx800.
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("QNX_SDP", "   ")

    assert symbolizer.find_tool("ntox86_64-gcov") is None
    with pytest.raises(ValueError, match="QNX_SDP is set but blank"):
        symbolizer._tool("ntox86_64-gcov", None)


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
    # A basename that exists only outside the repo must not be remapped onto it.
    assert symbolizer._repo_relative("hal.c", target) is None


def test_dotdot_is_resolved_against_the_recorded_compilation_dir(tmp_path: Path) -> None:
    target = _repo(tmp_path)

    assert (
        symbolizer._repo_relative("../fixtures/hal.c", target, target / "qnx_agent")
        == "fixtures/hal.c"
    )
    # Same string against a compilation dir that escapes the repo must not pass.
    assert symbolizer._repo_relative("../fixtures/hal.c", target, tmp_path) is None


def test_comp_dir_escape_is_not_rebased_onto_a_same_named_repo_file(
    tmp_path: Path,
) -> None:
    target = _repo(tmp_path)
    outside = tmp_path / "outside"
    (outside / "qnx_agent" / "fixtures").mkdir(parents=True)
    # Against the recorded comp_dir the path is a real file, but it escapes the
    # repo. The repo also has fixtures/hal.c: same recorded name, different file.
    external = outside / "qnx_agent" / "fixtures" / "hal.c"
    external.write_text("/* an external hal.c */\n", encoding="utf-8")
    assert (target / "fixtures" / "hal.c").is_file()

    assert (
        symbolizer._repo_relative("fixtures/hal.c", target, outside / "qnx_agent")
        is None
    )
    # The same recorded path resolves normally through the repo's own comp_dir.
    assert (
        symbolizer._repo_relative(
            "fixtures/hal.c", target, target / "qnx_agent"
        )
        == "fixtures/hal.c"
    )


def test_a_symlink_that_escapes_the_repo_is_rejected(tmp_path: Path) -> None:
    target = _repo(tmp_path)
    outside = tmp_path / "outside.c"
    outside.write_text(SAMPLE_SOURCE, encoding="utf-8")
    (target / "fixtures" / "link.c").symlink_to(outside)

    assert symbolizer._repo_relative("fixtures/link.c", target) is None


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
    one_pc = PC_PAYLOAD[:8]

    with pytest.raises(ValueError, match="outside"):
        symbolize_frame(
            _frame(one_pc, mode="pc"),
            mode="pc",
            elf=elf,
            source_root=target,
            addr2line=addr2line,
        )
