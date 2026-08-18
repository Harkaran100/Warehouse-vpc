"""Immutable non-live configuration-bundle contracts for Phase 1."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AgentCapabilityAdvertisement,
    CapabilityName,
    ContractCatalogue,
    ContractDefinition,
    ContractDirection,
    ContractRepresentation,
    UpgradeRequired,
)
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.errors import SafeContractError
from warehouse_vpc.contracts.identity import (
    CameraId,
    ConfigurationBundleId,
    CredentialId,
    MessageId,
    OutboxItemId,
)
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import AgentInstallationScope, ScopeKind
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest
from warehouse_vpc.contracts.versions import SchemaVersion

CONFIGURATION_BUNDLE_SCHEMA_VERSION = 1


def _sorted_unique(values: tuple[str, ...], *, label: str) -> None:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{label} must be sorted and contain no duplicates")


class ConfigurationCompatibility(ContractModel):
    """Execution requirements carried with an immutable bundle.

    The range applies to the configuration-bundle wire representation.  The
    receiving edge later compares it to the advertisement on its authenticated
    polling request; the cloud never guesses a capability from installation
    metadata.
    """

    minimum_schema_version: SchemaVersion
    maximum_schema_version: SchemaVersion
    required_capabilities: tuple[CapabilityName, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def _validate_range(self) -> ConfigurationCompatibility:
        if self.minimum_schema_version > self.maximum_schema_version:
            raise ValueError("minimum_schema_version must not exceed maximum_schema_version")
        _sorted_unique(self.required_capabilities, label="required_capabilities")
        return self

    def accepts_schema_version(self, schema_version: int) -> bool:
        return self.minimum_schema_version <= schema_version <= self.maximum_schema_version

    def accepts_advertisement(self, advertisement: AgentCapabilityAdvertisement) -> bool:
        support = advertisement.support_for("configuration.bundle")
        if support is None:
            return False
        return (
            any(self.accepts_schema_version(version) for version in support.schema_versions)
            and set(self.required_capabilities).issubset(advertisement.capabilities)
        )


class ConfigurationDraft(ContractModel):
    """The validated desired state from which one immutable bundle is published.

    Credential IDs are deliberately represented but cannot resolve until
    P1-026 creates the credential lifecycle.  A valid P1-023 bundle therefore
    has an empty credential list; a nonempty list is rejected by cloud
    publication as unresolved rather than silently accepted.
    """

    scope: AgentInstallationScope
    compatibility: ConfigurationCompatibility
    camera_ids: tuple[CameraId, ...] = Field(default=(), max_length=128)
    credential_ids: tuple[CredentialId, ...] = Field(default=(), max_length=128)
    mode: Literal["NON_LIVE"] = "NON_LIVE"

    @model_validator(mode="after")
    def _validate_references(self) -> ConfigurationDraft:
        _sorted_unique(self.camera_ids, label="camera_ids")
        _sorted_unique(self.credential_ids, label="credential_ids")
        return self

    @property
    def content_digest(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))


class ConfigurationBundle(ContractModel):
    """A published wire document with an integrity digest over its draft content."""

    configuration_bundle_id: ConfigurationBundleId
    configuration_version: int = Field(ge=1)
    content_digest: Sha256Digest
    draft: ConfigurationDraft

    @model_validator(mode="after")
    def _validate_digest(self) -> ConfigurationBundle:
        expected = canonical_sha256(self.draft.model_dump(mode="json"))
        if self.content_digest != expected:
            raise ValueError("content_digest does not match the canonical configuration draft")
        return self

    @property
    def scope(self) -> AgentInstallationScope:
        return self.draft.scope

    def as_json(self) -> JsonValue:
        return self.model_dump(mode="json")


class ActiveConfiguration(ContractModel):
    """The exact durable bundle currently active at one edge installation."""

    configuration_bundle_id: ConfigurationBundleId
    content_digest: Sha256Digest


class ConfigurationPollRequest(AuthenticatedAgentRequest):
    """Authenticated edge request for the newest executable configuration."""

    request_kind: Literal["configuration_poll"] = "configuration_poll"
    active_configuration: ActiveConfiguration | None = None


class ConfigurationNoChange(ContractModel):
    """The cloud has no newer bundle for the advertised edge state."""

    status: Literal["NO_CHANGE"] = "NO_CHANGE"


class ConfigurationDelivery(ContractModel):
    """One immutable bundle plus a digest of its complete canonical document."""

    status: Literal["BUNDLE"] = "BUNDLE"
    bundle: ConfigurationBundle
    bundle_digest: Sha256Digest

    @model_validator(mode="after")
    def _validate_bundle_digest(self) -> ConfigurationDelivery:
        if self.bundle_digest != canonical_sha256(self.bundle.as_json()):
            raise ValueError("bundle_digest does not match the canonical configuration bundle")
        return self


class ConfigurationUpgradeRequired(ContractModel):
    """A safe incompatibility result which cannot authorize replacement content."""

    status: Literal["UPGRADE_REQUIRED"] = "UPGRADE_REQUIRED"
    compatibility: UpgradeRequired

    @model_validator(mode="after")
    def _validate_contract(self) -> ConfigurationUpgradeRequired:
        if self.compatibility.contract_name != "configuration.bundle":
            raise ValueError("configuration upgrade result must refer to configuration.bundle")
        return self


type ConfigurationPollResult = (
    ConfigurationNoChange | ConfigurationDelivery | ConfigurationUpgradeRequired
)


class ConfigurationPollResponse(ContractModel):
    """Cloud-to-edge response bound to the exact polling request message."""

    request_message_id: MessageId
    result: Annotated[ConfigurationPollResult, Field(discriminator="status")]


class ConfigurationAcknowledgement(AuthenticatedAgentRequest):
    """One durable edge report for a delivered immutable configuration bundle."""

    request_kind: Literal["configuration_acknowledgement"] = "configuration_acknowledgement"
    outbox_item_id: OutboxItemId
    configuration_bundle_id: ConfigurationBundleId
    content_digest: Sha256Digest
    result: Literal["APPLIED", "REJECTED"]
    applied_at: UtcDateTime
    active_configuration: ActiveConfiguration | None
    prior_active_configuration: ActiveConfiguration | None = None
    error: SafeContractError | None = None

    @model_validator(mode="after")
    def _validate_result(self) -> ConfigurationAcknowledgement:
        if self.result == "APPLIED":
            if self.error is not None:
                raise ValueError("an applied acknowledgement cannot carry an error")
            if (
                self.active_configuration is None
                or self.active_configuration.configuration_bundle_id != self.configuration_bundle_id
                or self.active_configuration.content_digest != self.content_digest
            ):
                raise ValueError("an applied acknowledgement must report the acknowledged bundle active")
        elif self.error is None:
            raise ValueError("a rejected acknowledgement requires a safe error")
        return self


class ConfigurationAcknowledgementResponse(ContractModel):
    """Cloud's stable receipt for one configuration acknowledgement outbox effect."""

    request_message_id: MessageId
    outbox_item_id: OutboxItemId
    status: Literal["ACCEPTED"] = "ACCEPTED"


CONFIGURATION_CONTRACT_CATALOGUE = ContractCatalogue(
    definitions=(
        ContractDefinition(
            contract_name="configuration.bundle",
            direction=ContractDirection.CLOUD_TO_EDGE,
            operation_kind="configuration_delivery",
            allowed_scope_kinds=(ScopeKind.AGENT_INSTALLATION,),
            representations=(ContractRepresentation(schema_version=CONFIGURATION_BUNDLE_SCHEMA_VERSION),),
        ),
    )
)


__all__ = [
    "CONFIGURATION_BUNDLE_SCHEMA_VERSION",
    "CONFIGURATION_CONTRACT_CATALOGUE",
    "ConfigurationAcknowledgement",
    "ConfigurationAcknowledgementResponse",
    "ConfigurationBundle",
    "ConfigurationCompatibility",
    "ConfigurationDraft",
]
