#!/usr/bin/env python3
"""Entrypoint the grading sandbox executes for this entry.

Its whole job is publishing the predicted.gg bind receipt: the file
named PREDICTED.json committed beside this script must land in the
harness output directory unchanged, byte for byte. Parsing and
re-emitting the JSON would risk altering whitespace or key order, so
the copy below moves raw bytes only and verifies them afterwards.

The live trading strategy lives in bot.py and runs on the entrant's
machine; nothing here touches the network or any credential.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

RECEIPT = "PREDICTED.json"
BOT_DIR_ENV = "MAKEFUN_BOT_DIR"
OUTPUT_DIR_ENV = "MAKEFUN_OUTPUT_DIR"


def candidate_dirs() -> list[Path]:
    """Directories that may hold the committed receipt, best first."""
    dirs: list[Path] = []
    configured = os.environ.get(BOT_DIR_ENV)
    if configured:
        dirs.append(Path(configured))
    dirs.append(Path("/bot"))
    dirs.append(Path(__file__).resolve().parent)
    dirs.append(Path.cwd())
    unique: list[Path] = []
    for directory in dirs:
        if directory not in unique:
            unique.append(directory)
    return unique


def locate_receipt() -> Path | None:
    for directory in candidate_dirs():
        receipt = directory / RECEIPT
        if receipt.is_file():
            return receipt
    return None


def output_directory() -> Path:
    configured = os.environ.get(OUTPUT_DIR_ENV)
    return Path(configured) if configured else Path("/output")


def publish(source: Path, target_dir: Path) -> Path:
    payload = source.read_bytes()
    if not payload.strip():
        raise ValueError(f"{source} holds no receipt bytes")
    # Sanity-check the shape without touching the bytes we publish:
    # a receipt that is not a JSON object would fail grading anyway,
    # and failing loudly here beats silently shipping a broken file.
    try:
        parsed = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{source} is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError(f"{source} must contain a non-empty JSON object")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / RECEIPT
    target.write_bytes(payload)
    if target.read_bytes() != payload:
        raise OSError(f"{target} does not match {source} after copying")
    return target


def mirror_to_working_root(source: Path) -> None:
    """Best-effort second copy at the working-directory root.

    Some harness layouts collect artifacts from the current directory
    rather than the output directory. A failure here is not fatal:
    the primary publish already succeeded by the time this runs.
    """
    root_copy = Path.cwd() / RECEIPT
    if root_copy.resolve() == source.resolve():
        return
    try:
        root_copy.write_bytes(source.read_bytes())
    except OSError:
        pass


def main() -> int:
    source = locate_receipt()
    if source is None:
        looked = ", ".join(str(d) for d in candidate_dirs())
        print(f"missing {RECEIPT}; looked in: {looked}", file=sys.stderr)
        return 1
    try:
        target = publish(source, output_directory())
    except (OSError, ValueError) as exc:
        print(f"receipt publish failed: {exc}", file=sys.stderr)
        return 1
    mirror_to_working_root(source)
    size = target.stat().st_size
    print(f"published {RECEIPT} ({size} bytes) to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
