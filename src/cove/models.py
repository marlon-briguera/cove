"""Canonical Cove data models and deterministic ``coverage.lock`` I/O."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SCHEMA_VERSION = 1
BACKUP_SUFFIX = ".bak"


class UnsupportedSchemaVersion(ValueError):
    """Lockfile declares a schema version this build cannot read."""


@dataclass(frozen=True)
class Harvest:
    mode: Literal["gcov", "pc", "demo"]
    fixture_sha256: str
    lines: dict[str, dict[int, int]]


@dataclass(frozen=True)
class FileLock:
    qnx_only_lines: tuple[int, ...] = ()
    expected: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Lockfile:
    schema_version: int
    fixture_sha256: str
    files: dict[str, FileLock] = field(default_factory=dict)


@dataclass(frozen=True)
class DriftItem:
    drift_class: Literal[
        "newly-uncovered",
        "covered-but-expected-zero",
        "stale",
        "never-hit-qnx-only",
    ]
    file: str
    line: int
    expected: int | None
    observed: int | None
    qnx_only: bool
    source_text: str


@dataclass(frozen=True)
class DivergenceItem:
    file: str
    line: int
    run1: int
    run2: int


@dataclass(frozen=True)
class FileSummary:
    file: str
    covered_lines: int
    total_lines: int
    qnx_only_hit: int
    qnx_only_total: int
    drift_count: int


@dataclass(frozen=True)
class PlanResult:
    verdict: Literal["PASS", "DRIFT", "UNSTABLE"]
    exit_code: Literal[0, 1]
    demo_mode: bool
    run1_total_hits: int
    run2_total_hits: int
    qnx_only_hit: int
    qnx_only_total: int
    qnx_only_lock_hit: int
    divergences: tuple[DivergenceItem, ...]
    drifts: tuple[DriftItem, ...]
    files: tuple[FileSummary, ...]
    repro_command: str
    lock_sha256: str = ""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _staging_dir(path: Path) -> Path:
    """Stage temp files under the repo's ``.scratch/`` when it shares ``path``'s filesystem."""
    parent = path.parent
    for candidate in (parent, *parent.parents):
        if (candidate / ".git").exists():
            scratch = candidate / ".scratch"
            try:
                scratch.mkdir(parents=True, exist_ok=True)
                same_fs = os.stat(scratch).st_dev == os.stat(parent).st_dev
            except OSError:
                same_fs = False
            return scratch if same_fs else parent
    return parent


def _atomic_write(path: Path, data: str | bytes) -> None:
    """Write via a temp file so an interrupted write never truncates ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = _staging_dir(path)
    try:
        _write_staged(path, staging, data)
    except OSError as exc:
        # shortcut: st_dev pre-check misses bind/overlay mounts, retry beside target on EXDEV
        if exc.errno != errno.EXDEV or staging == path.parent:
            raise
        _write_staged(path, path.parent, data)


def _write_staged(path: Path, directory: Path, data: str | bytes) -> None:
    mode, encoding = ("wb", None) if isinstance(data, bytes) else ("w", "utf-8")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, mode, encoding=encoding) as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save_lockfile(lock: Lockfile, path: Path) -> None:
    payload = {
        "schema_version": lock.schema_version,
        "fixture_sha256": lock.fixture_sha256,
        "files": {
            file: {
                "qnx_only_lines": sorted(set(entry.qnx_only_lines)),
                "expected": entry.expected,
            }
            for file, entry in lock.files.items()
        },
    }
    _atomic_write(path, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _is_int(value: object) -> bool:
    return type(value) is int


def load_lockfile(path: Path) -> Lockfile:
    payload = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(payload, dict), "lockfile must be a JSON object")
    _require("schema_version" in payload, "lockfile missing required field 'schema_version'")
    version = payload["schema_version"]
    _require(
        _is_int(version),
        f"schema_version must be an integer, got {version!r}",
    )
    if version != SCHEMA_VERSION:
        raise UnsupportedSchemaVersion(
            f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}"
        )
    _require("fixture_sha256" in payload, "lockfile missing required field 'fixture_sha256'")
    fixture_sha256 = payload["fixture_sha256"]
    _require(
        isinstance(fixture_sha256, str),
        f"fixture_sha256 must be a string, got {fixture_sha256!r}",
    )
    _require("files" in payload, "lockfile missing required field 'files'")
    raw_files = payload["files"]
    _require(isinstance(raw_files, dict), "files must be an object")
    files: dict[str, FileLock] = {}
    for file, entry in raw_files.items():
        _require(isinstance(entry, dict), f"files[{file!r}] must be an object")
        _require(
            "qnx_only_lines" in entry,
            f"files[{file!r}] missing required field 'qnx_only_lines'",
        )
        lines = entry["qnx_only_lines"]
        _require(
            isinstance(lines, list) and all(_is_int(line) for line in lines),
            f"files[{file!r}].qnx_only_lines must be a list of integers",
        )
        for line in lines:
            _require(
                line > 0,
                f"files[{file!r}].qnx_only_lines line {line!r} must be a positive integer",
            )
        _require("expected" in entry, f"files[{file!r}] missing required field 'expected'")
        raw_expected = entry["expected"]
        _require(
            isinstance(raw_expected, dict),
            f"files[{file!r}].expected must be an object",
        )
        expected: dict[int, int] = {}
        for line, hits in raw_expected.items():
            try:
                line_no = int(line)
            except (TypeError, ValueError):
                line_no = None
            _require(
                line_no is not None and str(line_no) == str(line) and line_no > 0,
                f"files[{file!r}].expected key {line!r} must be a positive integer string",
            )
            _require(
                _is_int(hits),
                f"files[{file!r}].expected[{line!r}] must be an integer, got {hits!r}",
            )
            _require(
                hits >= 0,
                f"files[{file!r}].expected[{line!r}] hits must be non-negative, got {hits!r}",
            )
            expected[line_no] = hits
        files[file] = FileLock(
            qnx_only_lines=tuple(sorted(set(lines))), expected=dict(sorted(expected.items()))
        )
    return Lockfile(schema_version=version, fixture_sha256=fixture_sha256, files=files)


def apply_lockfile(
    harvest: Harvest,
    lock_path: Path,
    qnx_only_map: dict[str, set[int]] | None = None,
) -> Path:
    """Promote ``harvest`` to the baseline; return the backup path.

    ``qnx_only_map=None`` preserves the existing lock's ``qnx_only_lines``.
    """
    backup = lock_path.with_name(lock_path.name + BACKUP_SUFFIX)
    previous_backup = backup.read_bytes() if backup.exists() else None
    existing_bytes = lock_path.read_bytes() if lock_path.exists() else None
    existing = None
    if existing_bytes is not None:
        try:
            existing = load_lockfile(lock_path)
        except UnsupportedSchemaVersion:
            raise  # never overwrite a lock a newer build owns
        except (OSError, ValueError):
            existing = None  # corrupt lock: keep the previous good .bak
        if existing is not None:
            _atomic_write(backup, existing_bytes)
    if qnx_only_map is None:
        qnx_only_map = (
            {file: set(entry.qnx_only_lines) for file, entry in existing.files.items()}
            if existing is not None
            else {}
        )
    lock = Lockfile(
        schema_version=SCHEMA_VERSION,
        fixture_sha256=harvest.fixture_sha256,
        files={
            file: FileLock(
                qnx_only_lines=tuple(sorted(qnx_only_map.get(file, set()))),
                expected=dict(sorted(lines.items())),
            )
            for file, lines in harvest.lines.items()
        },
    )
    try:
        save_lockfile(lock, lock_path)
    except BaseException:
        try:
            if previous_backup is None:
                backup.unlink(missing_ok=True)
            else:
                _atomic_write(backup, previous_backup)
        except OSError:
            pass  # the original failure is the one worth reporting
        raise
    return backup


def undo_lockfile(lock_path: Path) -> None:
    backup = lock_path.with_name(lock_path.name + BACKUP_SUFFIX)
    if not backup.exists():
        raise FileNotFoundError(f"no {backup.name} to restore next to {lock_path}")
    _atomic_write(lock_path, backup.read_bytes())
