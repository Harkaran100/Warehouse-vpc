#!/usr/bin/env python3
"""Derive P4-015 NOT_COMPARABLE from exact aggregate evidence only."""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

from warehouse_vpc.modeling.baseline_disposition import (
    build_p4_015_not_comparable_report,
    p4_015_derivation_bundle_sha256,
    persist_p4_015_report,
)

_MAX_INPUT_BYTES = 256 * 1024


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository-root", required=True, type=Path)
    parser.add_argument("--gate-packet", required=True, type=Path)
    parser.add_argument("--development-evaluation", required=True, type=Path)
    parser.add_argument("--output-directory", required=True, type=Path)
    return parser.parse_args()


def _read_stable_regular_file(path: Path) -> bytes:
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("P4-015 input path is invalid")
    with path.open("rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > _MAX_INPUT_BYTES:
            raise ValueError("P4-015 input file is invalid")
        content = handle.read(_MAX_INPUT_BYTES + 1)
        after = os.fstat(handle.fileno())
    current = path.stat(follow_symlinks=False)
    signatures = {
        (item.st_dev, item.st_ino, item.st_mode, item.st_size, item.st_mtime_ns, item.st_ctime_ns)
        for item in (before, after, current)
    }
    if len(signatures) != 1 or len(content) != before.st_size:
        raise ValueError("P4-015 input changed while it was read")
    return content


def main() -> int:
    arguments = _arguments()
    try:
        repository_root = arguments.repository_root.resolve(strict=True)
        report = build_p4_015_not_comparable_report(
            _read_stable_regular_file(arguments.gate_packet),
            _read_stable_regular_file(arguments.development_evaluation),
            derivation_bundle_sha256=p4_015_derivation_bundle_sha256(repository_root),
        )
        destination = persist_p4_015_report(report, arguments.output_directory)
    except (OSError, TypeError, ValueError) as error:
        print(
            json.dumps(
                {"event": "p4_015.failed", "failure": type(error).__name__},
                sort_keys=True,
                separators=(",", ":"),
            ),
            file=sys.stderr,
        )
        return 1

    print(
        json.dumps(
            {
                "disposition": report.disposition.value,
                "event": "p4_015.completed",
                "report_file": destination.name,
                "report_sha256": report.content_digest,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
