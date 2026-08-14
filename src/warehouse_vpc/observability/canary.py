"""Synthetic secret generation and fail-closed output-channel scanning."""

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from warehouse_vpc.observability.classification import (
    IMPLEMENTED_OUTPUT_CHANNELS,
    OutputChannel,
)

_RUN_ID = re.compile(r"^[A-Z0-9]{6,32}$")


class CanaryClass(StrEnum):
    RTSP = "RTSP"
    PAIRING = "PAIRING"
    SESSION = "SESSION"
    DEVICE = "DEVICE"
    PRESIGNED = "PRESIGNED"


@dataclass(frozen=True, slots=True)
class Canary:
    secret_class: CanaryClass
    value: str

    @classmethod
    def generate(cls, run_id: str, secret_class: CanaryClass) -> Canary:
        if _RUN_ID.fullmatch(run_id) is None:
            raise ValueError("canary run ID must be a bounded uppercase token")
        value = f"WVPC_CANARY_{run_id}_{secret_class.value}_{secrets.token_hex(12).upper()}"
        return cls(secret_class=secret_class, value=value)


class CanaryScanError(AssertionError):
    pass


@dataclass(frozen=True, slots=True)
class CanaryScanReport:
    channel_count: int
    artifact_count: int
    byte_count: int


def scan_output_channels(
    canaries: Sequence[Canary],
    outputs: Mapping[OutputChannel, Sequence[bytes | str]],
) -> CanaryScanReport:
    """Fail if a required channel is missing/uncollected or contains a canary."""

    if not canaries:
        raise CanaryScanError("at least one synthetic canary is required")
    missing = IMPLEMENTED_OUTPUT_CHANNELS - outputs.keys()
    if missing:
        names = sorted(channel.value for channel in missing)
        raise CanaryScanError(f"required output channels were not collected: {names}")
    artifact_count = 0
    byte_count = 0
    for channel in IMPLEMENTED_OUTPUT_CHANNELS:
        artifacts = outputs[channel]
        if not artifacts:
            raise CanaryScanError(f"required output channel was empty: {channel.value}")
        for artifact in artifacts:
            content = artifact if isinstance(artifact, bytes) else artifact.encode("utf-8")
            if not content:
                raise CanaryScanError(
                    f"required output channel contained an empty artifact: {channel.value}"
                )
            artifact_count += 1
            byte_count += len(content)
            if any(canary.value.encode("utf-8") in content for canary in canaries):
                raise CanaryScanError(f"synthetic secret found in output channel: {channel.value}")
    return CanaryScanReport(
        channel_count=len(IMPLEMENTED_OUTPUT_CHANNELS),
        artifact_count=artifact_count,
        byte_count=byte_count,
    )
