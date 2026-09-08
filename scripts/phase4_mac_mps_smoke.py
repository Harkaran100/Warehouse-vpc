#!/usr/bin/env python3
"""Run the exact P4-009 runtime smoke through the fixed deny-network wrapper."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from warehouse_vpc.modeling.real_smoke import (
    execute_network_denied_runtime_smoke,
    run_sandboxed_runtime_smoke,
)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inside-network-sandbox", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    arguments = _arguments()
    repository_root = arguments.repository_root.resolve(strict=True)
    storage_volume = arguments.storage_volume.resolve(strict=True)
    if arguments.inside_network_sandbox:
        report = execute_network_denied_runtime_smoke(
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
    else:
        report = run_sandboxed_runtime_smoke(
            # Keep the virtual-environment entry path. Resolving this symlink
            # would select the bare system interpreter without project deps.
            python_executable=Path(sys.executable),
            entry_point=Path(__file__).resolve(strict=True),
            repository_root=repository_root,
            storage_volume=storage_volume,
        )
    sys.stdout.buffer.write(report.canonical_bytes())
    sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
