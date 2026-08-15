"""Opaque, path-safe identities shared by Phase 1 edge and cloud code."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, StringConstraints


class IdentityKind(StrEnum):
    """Approved Phase 1 identity namespaces."""

    ORGANIZATION = "organization"
    FACILITY = "facility"
    USER = "user"
    INVITATION = "invitation"
    SITE_AGENT = "site_agent"
    AGENT_INSTALLATION = "agent_installation"
    CAMERA = "camera"
    CREDENTIAL = "credential"
    CONFIGURATION_BUNDLE = "configuration_bundle"
    PROCESSING_RUN = "processing_run"
    SOURCE_ASSET = "source_asset"
    STREAM_SESSION = "stream_session"
    OCCURRENCE = "occurrence"
    EVENT = "event"
    EVIDENCE = "evidence"
    OUTBOX_ITEM = "outbox_item"
    OPERATION = "operation"
    MESSAGE = "message"
    CORRELATION = "correlation"
    NOTIFICATION_INTENT = "notification_intent"
    NOTIFICATION_ATTEMPT = "notification_attempt"
    NOTIFICATION_ACTION = "notification_action"
    DESTINATION_REFERENCE = "destination_reference"


class _IdentitySpec(tuple[str, int]):
    """Prefix and lowercase hexadecimal payload length for one ID kind."""

    __slots__ = ()

    @property
    def prefix(self) -> str:
        return self[0]

    @property
    def hex_chars(self) -> int:
        return self[1]


_SPECS: dict[IdentityKind, _IdentitySpec] = {
    IdentityKind.ORGANIZATION: _IdentitySpec(("org", 32)),
    IdentityKind.FACILITY: _IdentitySpec(("fac", 32)),
    IdentityKind.USER: _IdentitySpec(("usr", 32)),
    IdentityKind.INVITATION: _IdentitySpec(("inv", 32)),
    IdentityKind.SITE_AGENT: _IdentitySpec(("agent", 32)),
    IdentityKind.AGENT_INSTALLATION: _IdentitySpec(("inst", 32)),
    IdentityKind.CAMERA: _IdentitySpec(("cam", 32)),
    IdentityKind.CREDENTIAL: _IdentitySpec(("cred", 32)),
    IdentityKind.CONFIGURATION_BUNDLE: _IdentitySpec(("cfg", 32)),
    IdentityKind.PROCESSING_RUN: _IdentitySpec(("run", 32)),
    IdentityKind.SOURCE_ASSET: _IdentitySpec(("asset", 64)),
    IdentityKind.STREAM_SESSION: _IdentitySpec(("stream", 32)),
    IdentityKind.OCCURRENCE: _IdentitySpec(("occ", 32)),
    IdentityKind.EVENT: _IdentitySpec(("evt", 32)),
    IdentityKind.EVIDENCE: _IdentitySpec(("evd", 32)),
    IdentityKind.OUTBOX_ITEM: _IdentitySpec(("outbox", 32)),
    IdentityKind.OPERATION: _IdentitySpec(("op", 32)),
    IdentityKind.MESSAGE: _IdentitySpec(("msg", 32)),
    IdentityKind.CORRELATION: _IdentitySpec(("corr", 32)),
    IdentityKind.NOTIFICATION_INTENT: _IdentitySpec(("nintent", 32)),
    IdentityKind.NOTIFICATION_ATTEMPT: _IdentitySpec(("nattempt", 32)),
    IdentityKind.NOTIFICATION_ACTION: _IdentitySpec(("naction", 32)),
    IdentityKind.DESTINATION_REFERENCE: _IdentitySpec(("dest", 32)),
}
_PREFIX_TO_KIND = {spec.prefix: kind for kind, spec in _SPECS.items()}
_LOWER_HEX = re.compile(r"^[0-9a-f]+$")


def new_identity(kind: IdentityKind) -> str:
    """Create a random identity for a non-content-derived namespace."""

    spec = _SPECS[kind]
    if kind is IdentityKind.SOURCE_ASSET:
        raise ValueError("source_asset_id must be derived from the upload SHA-256 digest")
    return f"{spec.prefix}_{secrets.token_hex(spec.hex_chars // 2)}"


def source_asset_id_from_sha256(digest: str) -> str:
    """Create the stable upload identity from a lowercase SHA-256 digest."""

    if len(digest) != 64 or _LOWER_HEX.fullmatch(digest) is None:
        raise ValueError("source asset digest must be 64 lowercase hexadecimal characters")
    return f"asset_{digest}"


def require_identity(value: str, kind: IdentityKind, field_name: str | None = None) -> str:
    """Validate an identity against its exact namespace and return it."""

    label = field_name or f"{kind.value}_id"
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    spec = _SPECS[kind]
    prefix = f"{spec.prefix}_"
    payload = value.removeprefix(prefix)
    if (
        not value.startswith(prefix)
        or len(payload) != spec.hex_chars
        or _LOWER_HEX.fullmatch(payload) is None
    ):
        raise ValueError(
            f"{label} must be an opaque '{spec.prefix}_' ID with "
            f"{spec.hex_chars} lowercase hexadecimal characters"
        )
    return value


def require_known_identity(value: str) -> str:
    """Validate any registered identity without weakening its exact format."""

    if not isinstance(value, str):
        raise TypeError("operation identity must be a string")
    prefix, separator, _payload = value.partition("_")
    if not separator or prefix not in _PREFIX_TO_KIND:
        raise ValueError("operation identity must use an approved opaque ID namespace")
    return require_identity(value, _PREFIX_TO_KIND[prefix], "operation identity")


def _validator(kind: IdentityKind) -> Callable[[str], str]:
    def validate(value: str) -> str:
        return require_identity(value, kind)

    return validate


def _constraints(kind: IdentityKind) -> StringConstraints:
    spec = _SPECS[kind]
    return StringConstraints(
        strict=True,
        pattern=rf"^{spec.prefix}_[0-9a-f]{{{spec.hex_chars}}}$",
    )


_KNOWN_PATTERN = (
    "^(?:"
    + "|".join(rf"{spec.prefix}_[0-9a-f]{{{spec.hex_chars}}}" for spec in _SPECS.values())
    + ")$"
)


type OrganizationId = Annotated[
    str,
    _constraints(IdentityKind.ORGANIZATION),
    AfterValidator(_validator(IdentityKind.ORGANIZATION)),
]
type FacilityId = Annotated[
    str,
    _constraints(IdentityKind.FACILITY),
    AfterValidator(_validator(IdentityKind.FACILITY)),
]
type UserId = Annotated[
    str,
    _constraints(IdentityKind.USER),
    AfterValidator(_validator(IdentityKind.USER)),
]
type InvitationId = Annotated[
    str,
    _constraints(IdentityKind.INVITATION),
    AfterValidator(_validator(IdentityKind.INVITATION)),
]
type SiteAgentId = Annotated[
    str,
    _constraints(IdentityKind.SITE_AGENT),
    AfterValidator(_validator(IdentityKind.SITE_AGENT)),
]
type AgentInstallationId = Annotated[
    str,
    _constraints(IdentityKind.AGENT_INSTALLATION),
    AfterValidator(_validator(IdentityKind.AGENT_INSTALLATION)),
]
type CameraId = Annotated[
    str,
    _constraints(IdentityKind.CAMERA),
    AfterValidator(_validator(IdentityKind.CAMERA)),
]
type CredentialId = Annotated[
    str,
    _constraints(IdentityKind.CREDENTIAL),
    AfterValidator(_validator(IdentityKind.CREDENTIAL)),
]
type ConfigurationBundleId = Annotated[
    str,
    _constraints(IdentityKind.CONFIGURATION_BUNDLE),
    AfterValidator(_validator(IdentityKind.CONFIGURATION_BUNDLE)),
]
type ProcessingRunId = Annotated[
    str,
    _constraints(IdentityKind.PROCESSING_RUN),
    AfterValidator(_validator(IdentityKind.PROCESSING_RUN)),
]
type SourceAssetId = Annotated[
    str,
    _constraints(IdentityKind.SOURCE_ASSET),
    AfterValidator(_validator(IdentityKind.SOURCE_ASSET)),
]
type StreamSessionId = Annotated[
    str,
    _constraints(IdentityKind.STREAM_SESSION),
    AfterValidator(_validator(IdentityKind.STREAM_SESSION)),
]
type OccurrenceId = Annotated[
    str,
    _constraints(IdentityKind.OCCURRENCE),
    AfterValidator(_validator(IdentityKind.OCCURRENCE)),
]
type EventId = Annotated[
    str,
    _constraints(IdentityKind.EVENT),
    AfterValidator(_validator(IdentityKind.EVENT)),
]
type EvidenceId = Annotated[
    str,
    _constraints(IdentityKind.EVIDENCE),
    AfterValidator(_validator(IdentityKind.EVIDENCE)),
]
type OutboxItemId = Annotated[
    str,
    _constraints(IdentityKind.OUTBOX_ITEM),
    AfterValidator(_validator(IdentityKind.OUTBOX_ITEM)),
]
type OperationId = Annotated[
    str,
    _constraints(IdentityKind.OPERATION),
    AfterValidator(_validator(IdentityKind.OPERATION)),
]
type MessageId = Annotated[
    str,
    _constraints(IdentityKind.MESSAGE),
    AfterValidator(_validator(IdentityKind.MESSAGE)),
]
type CorrelationId = Annotated[
    str,
    _constraints(IdentityKind.CORRELATION),
    AfterValidator(_validator(IdentityKind.CORRELATION)),
]
type NotificationIntentId = Annotated[
    str,
    _constraints(IdentityKind.NOTIFICATION_INTENT),
    AfterValidator(_validator(IdentityKind.NOTIFICATION_INTENT)),
]
type NotificationAttemptId = Annotated[
    str,
    _constraints(IdentityKind.NOTIFICATION_ATTEMPT),
    AfterValidator(_validator(IdentityKind.NOTIFICATION_ATTEMPT)),
]
type NotificationActionId = Annotated[
    str,
    _constraints(IdentityKind.NOTIFICATION_ACTION),
    AfterValidator(_validator(IdentityKind.NOTIFICATION_ACTION)),
]
type DestinationReferenceId = Annotated[
    str,
    _constraints(IdentityKind.DESTINATION_REFERENCE),
    AfterValidator(_validator(IdentityKind.DESTINATION_REFERENCE)),
]
type KnownIdentity = Annotated[
    str,
    StringConstraints(strict=True, pattern=_KNOWN_PATTERN),
    AfterValidator(require_known_identity),
]
