"""Disclosed ``?demo=1`` loader for the cached QNX 8.0 fixture harvests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cove.models import Harvest


def _load(fixtures_dir: Path, name: str) -> Harvest:
    payload: Any = json.loads((fixtures_dir / name).read_text(encoding="utf-8"))
    return Harvest(
        mode=payload["mode"],
        fixture_sha256=payload["fixture_sha256"],
        lines={
            file: {int(line): hits for line, hits in lines.items()}
            for file, lines in payload["lines"].items()
        },
    )


def load_demo_harvests(
    fixtures_dir: Path, unstable: bool = False
) -> tuple[Harvest, Harvest]:
    """Return the cached ``(run1, run2)`` pair; ``unstable`` selects the flaky run."""
    run2 = "harvest_run2_unstable.json" if unstable else "harvest_run2.json"
    return _load(fixtures_dir, "harvest_run1.json"), _load(fixtures_dir, run2)
