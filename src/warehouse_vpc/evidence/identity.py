"""Opaque source, run, session, and occurrence identity primitives."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from warehouse_vpc.contracts.identity import (
    IdentityKind,
    new_identity,
    require_identity,
    source_asset_id_from_sha256,
)

_LEGACY_PREFIX_KIND = {
    "asset": IdentityKind.SOURCE_ASSET,
    "run": IdentityKind.PROCESSING_RUN,
    "stream": IdentityKind.STREAM_SESSION,
    "occ": IdentityKind.OCCURRENCE,
    "evt": IdentityKind.EVENT,
}


class SourceKind(str, Enum):
    """Observation source represented by an evidence identity context."""

    UPLOAD = "UPLOAD"
    RTSP = "RTSP"


def new_opaque_id(prefix: str) -> str:
    """Create a path-safe opaque identifier with 128 random bits."""
    kind = _LEGACY_PREFIX_KIND.get(prefix)
    if kind is None or kind is IdentityKind.SOURCE_ASSET:
        raise ValueError("opaque ID prefix must contain lowercase letters only")
    return new_identity(kind)


def upload_asset_id(path: str | Path) -> str:
    """Return the stable SHA-256 content identity of one uploaded asset."""
    source = Path(path)
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return source_asset_id_from_sha256(digest.hexdigest())


@dataclass(frozen=True)
class EvidenceIdentityContext:
    """Identity shared by every occurrence in one processing invocation.

    Uploads use a stable content-derived ``source_asset_id``. RTSP sources use
    one ``stream_session_id`` per uninterrupted observable connection. Every
    invocation has a distinct ``processing_run_id`` for auditability.
    """

    source_kind: SourceKind
    processing_run_id: str
    source_asset_id: str | None = None
    stream_session_id: str | None = None

    def __post_init__(self) -> None:
        require_opaque_id(self.processing_run_id, "processing_run_id", "run")
        if self.source_kind is SourceKind.UPLOAD:
            if self.source_asset_id is None or self.stream_session_id is not None:
                raise ValueError(
                    "UPLOAD identity requires source_asset_id and forbids stream_session_id"
                )
            require_opaque_id(self.source_asset_id, "source_asset_id", "asset")
        elif self.source_kind is SourceKind.RTSP:
            if self.stream_session_id is None or self.source_asset_id is not None:
                raise ValueError(
                    "RTSP identity requires stream_session_id and forbids source_asset_id"
                )
            require_opaque_id(
                self.stream_session_id,
                "stream_session_id",
                "stream",
            )

    @classmethod
    def for_upload(
        cls,
        source_asset_id: str,
        *,
        processing_run_id: str | None = None,
    ) -> EvidenceIdentityContext:
        return cls(
            source_kind=SourceKind.UPLOAD,
            source_asset_id=source_asset_id,
            processing_run_id=processing_run_id or new_opaque_id("run"),
        )

    @classmethod
    def for_upload_path(
        cls,
        path: str | Path,
        *,
        processing_run_id: str | None = None,
    ) -> EvidenceIdentityContext:
        return cls.for_upload(
            upload_asset_id(path),
            processing_run_id=processing_run_id,
        )

    @classmethod
    def for_stream(
        cls,
        *,
        stream_session_id: str | None = None,
        processing_run_id: str | None = None,
    ) -> EvidenceIdentityContext:
        return cls(
            source_kind=SourceKind.RTSP,
            stream_session_id=stream_session_id or new_opaque_id("stream"),
            processing_run_id=processing_run_id or new_opaque_id("run"),
        )


def require_opaque_id(value: str, field_name: str, prefix: str) -> None:
    kind = _LEGACY_PREFIX_KIND.get(prefix)
    if kind is None:
        raise ValueError(
            f"{field_name} must be an opaque '{prefix}_' ID containing only "
            "lowercase hexadecimal content"
        )
    try:
        require_identity(value, kind, field_name)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be an opaque '{prefix}_' ID containing only "
            "lowercase hexadecimal content"
        ) from exc
