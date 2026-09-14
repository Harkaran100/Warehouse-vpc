#!/usr/bin/env python3
"""Build and persist the exact non-authorizing P4-014 gate proposal."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_SAFE_FAILURE = b'{"failure_code":"gate-proposal-failed","outcome":"FAILED","schema_version":1}'


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path, required=True)
    return parser.parse_args()


def _write_safe_failure() -> int:
    sys.stdout.buffer.write(_SAFE_FAILURE)
    return 1


def main() -> int:
    arguments = _arguments()
    try:
        repository_root = Path(__file__).resolve(strict=True).parents[1]
        requested_root = arguments.repository_root.resolve(strict=True)
        if requested_root != repository_root:
            raise ValueError("repository root is not canonical")
        source_root = repository_root / "src"
        sys.path.insert(0, os.fspath(source_root))
        from warehouse_vpc.modeling.gate_packet_runner import (
            build_verified_proposed_p4_014_gate_packet,
            persist_p4_014_gate_packet,
        )

        storage_volume = arguments.storage_volume.resolve(strict=True)
        packet = build_verified_proposed_p4_014_gate_packet(
            repository_root=requested_root, storage_volume=storage_volume
        )
        persist_p4_014_gate_packet(
            packet, repository_root=requested_root, storage_volume=storage_volume
        )
        sys.stdout.buffer.write(packet.canonical_bytes())
        return 0
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        return _write_safe_failure()


if __name__ == "__main__":
    raise SystemExit(main())
