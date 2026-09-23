"""Minimal, non-authorizing identity probe for the P4-016 CUDA image build."""

from __future__ import annotations

import importlib.metadata
import platform

import torch


def _runtime_identity() -> tuple[str, str, str, str, str | None, str]:
    return (
        platform.system().casefold(),
        platform.machine().casefold(),
        platform.python_version(),
        torch.__version__.split("+", 1)[0],
        torch.version.cuda,
        importlib.metadata.version("ultralytics"),
    )


def main() -> int:
    observed = _runtime_identity()
    expected = ("linux", "x86_64", "3.12.3", "2.13.0", "13.0", "8.4.114")
    if observed != expected:
        print('{"event":"p4-016.cuda-build-probe-failed"}')
        return 1
    print('{"event":"p4-016.cuda-build-probe-passed"}')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
