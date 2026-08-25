"""Synthetic-only security canaries shared by Phase 2 verification.

These markers are deliberately non-routable and non-secret.  They make a
negative-output assertion precise without placing a real source, credential,
camera fact, or media byte pattern in a test or report.
"""

from __future__ import annotations

from typing import Final

PHASE2_CANARY_CLASSES: Final = frozenset(
    {
        "RTSP_URI",
        "RTSP_USER",
        "RTSP_PASSWORD",
        "SOURCE_HOST",
        "FRAME_BYTES",
        "SNAPSHOT_BYTES",
        "ACCOUNT",
        "PRIVATE_INTAKE",
    }
)


def phase2_canary(run_id: str, kind: str, *, suffix: str = "SYNTHETIC") -> str:
    """Return one bounded marker for a declared Phase 2 sensitive-data class."""

    normalized_kind = kind.upper()
    if normalized_kind not in PHASE2_CANARY_CLASSES:
        raise ValueError("unsupported Phase 2 source canary kind")
    if not run_id or not run_id.replace("-", "").isalnum():
        raise ValueError("Phase 2 canary run ID must be non-empty alphanumeric text")
    if not suffix or not suffix.isalnum():
        raise ValueError("Phase 2 canary suffix must be non-empty alphanumeric text")
    return f"WVPC_P2_CANARY_{run_id}_{normalized_kind}_{suffix}"


__all__ = ["PHASE2_CANARY_CLASSES", "phase2_canary"]
