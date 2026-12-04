"""Canonical Cove data models and deterministic ``coverage.lock`` I/O."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SCHEMA_VERSION = 1
BACKUP_SUFFIX = ".bak"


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
    lock_sha256: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_lockfile(lock: Lockfile, path: Path) -> None:
    payload = {
        "schema_version": lock.schema_version,
        "fixture_sha256": lock.fixture_sha256,
        "files": {
            file: {
                "qnx_only_lines": list(entry.qnx_only_lines),
                "expected": entry.expected,
            }
            for file, entry in lock.files.items()
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_lockfile(path: Path) -> Lockfile:
    payload = json.loads(path.read_text(encoding="utf-8"))
    version = payload.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}")
    files = {
        file: FileLock(
            qnx_only_lines=tuple(sorted(entry.get("qnx_only_lines", ()))),
            expected=dict(sorted((int(line), hits) for line, hits in entry["expected"].items())),
        )
        for file, entry in payload.get("files", {}).items()
    }
    return Lockfile(
        schema_version=version,
        fixture_sha256=payload.get("fixture_sha256", ""),
        files=files,
    )


def apply_lockfile(
    harvest: Harvest, qnx_only_map: dict[str, set[int]], lock_path: Path
) -> Path:
    backup = lock_path.with_name(lock_path.name + BACKUP_SUFFIX)
    if lock_path.exists():
        shutil.copyfile(lock_path, backup)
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
    save_lockfile(lock, lock_path)
    return backup


def undo_lockfile(lock_path: Path) -> None:
    backup = lock_path.with_name(lock_path.name + BACKUP_SUFFIX)
    if not backup.exists():
        raise FileNotFoundError(f"no {backup.name} to restore next to {lock_path}")
    shutil.copyfile(backup, lock_path)
