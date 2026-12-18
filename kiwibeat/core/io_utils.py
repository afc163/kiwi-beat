"""Per-run output directory helpers."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any


def _slugify(text: str, max_len: int = 24) -> str:
    s = re.sub(r"[^A-Za-z0-9_\-]+", "_", text.strip())
    s = re.sub(r"_+", "_", s).strip("_")
    return (s[:max_len] or "run").lower()


def make_run_dir(output_root: Path, label: str = "run") -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    suffix = _slugify(label)
    candidate = output_root / f"{ts}_{suffix}"
    n = 1
    while candidate.exists():
        n += 1
        candidate = output_root / f"{ts}_{suffix}_{n}"
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def safe_run_dir(output_root: Path, run_id: str) -> Path:
    """Resolve ``output_root/run_id`` for an existing run, rejecting path traversal.

    Shared by the web history endpoints and the edit pipeline's parent-DSL
    fallback (so API and pipeline behave identically). Raises ``ValueError`` on
    an invalid id, an out-of-bounds path, or a missing directory.
    """
    if not run_id or "/" in run_id or "\\" in run_id or run_id in (".", ".."):
        raise ValueError(f"invalid run_id: {run_id!r}")
    root = output_root.expanduser().resolve()
    run_dir = (root / run_id).resolve()
    if root not in run_dir.parents:
        raise ValueError(f"run_id points outside the output folder: {run_id!r}")
    if not run_dir.is_dir():
        raise ValueError(f"run folder does not exist: {run_id}")
    return run_dir


def write_json(path: Path, data: Any, *, pretty: bool = True) -> None:
    indent = 2 if pretty else None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=indent, ensure_ascii=False), encoding="utf-8"
    )


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
