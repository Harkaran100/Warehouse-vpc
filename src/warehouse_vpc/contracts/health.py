"""Bounded, secret-free edge heartbeat contracts for Phase 1."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from warehouse_vpc.contracts.catalogue import CapabilityName
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.identity import ConfigurationBundleId, MessageId
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.trust import AuthenticatedAgentRequest


class HeartbeatAccelerator(ContractModel):
    """A bounded fact about the selected inference accelerator, never a secret."""

    configured_device: Literal["MPS", "CUDA", "UNAVAILABLE"]
    execution_available: bool
    reason_codes: tuple[CapabilityName, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def _validate_reason_codes(self) -> HeartbeatAccelerator:
        if tuple(sorted(set(self.reason_codes))) != self.reason_codes:
            raise ValueError("accelerator reason_codes must be sorted and unique")
        if self.execution_available and self.reason_codes:
            raise ValueError("available accelerators cannot carry failure reason codes")
        if self.configured_device == "UNAVAILABLE" and self.execution_available:
            raise ValueError("an unavailable accelerator cannot report execution availability")
        return self


class HeartbeatFacts(ContractModel):
    """Measurements from the edge; cloud state is intentionally absent."""

    active_configuration_bundle_id: ConfigurationBundleId | None = None
    active_configuration_content_digest: Sha256Digest | None = None
    configuration_status: Literal["NONE", "APPLIED", "REJECTED", "UNAVAILABLE"]
    last_successful_control_contact_at: UtcDateTime | None = None
    outbox_pending_count: int = Field(ge=0, le=1_000_000)
    outbox_oldest_age_seconds: int | None = Field(default=None, ge=0, le=31_536_000)
    # Added by the v2 heartbeat representation.  They remain optional while
    # paired v1 agents drain/upgrade; the cloud must report absence rather than
    # inventing a quarantine or successful-sync fact.
    outbox_quarantine_count: int | None = Field(default=None, ge=0, le=1_000_000)
    last_successful_sync_at: UtcDateTime | None = None
    disk_free_bytes: int = Field(ge=0)
    disk_total_bytes: int = Field(gt=0)
    process_state: Literal["RUNNING", "DEGRADED", "BLOCKED"]
    accelerator: HeartbeatAccelerator
    clock_offset_milliseconds: int | None = Field(default=None, ge=-86_400_000, le=86_400_000)
    issue_codes: tuple[CapabilityName, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def _validate_facts(self) -> HeartbeatFacts:
        if self.disk_free_bytes > self.disk_total_bytes:
            raise ValueError("disk_free_bytes must not exceed disk_total_bytes")
        if (self.active_configuration_bundle_id is None) != (
            self.active_configuration_content_digest is None
        ):
            raise ValueError("active configuration must contain both ID and digest or neither")
        if self.configuration_status == "APPLIED" and self.active_configuration_bundle_id is None:
            raise ValueError("APPLIED configuration status requires active configuration identity")
        if self.outbox_oldest_age_seconds is not None and self.outbox_pending_count == 0:
            raise ValueError("outbox age requires pending outbox work")
        if tuple(sorted(set(self.issue_codes))) != self.issue_codes:
            raise ValueError("heartbeat issue_codes must be sorted and unique")
        return self


class HeartbeatObservation(AuthenticatedAgentRequest):
    """One immutable edge-produced observation; it does not choose a UI state."""

    request_kind: Literal["heartbeat"] = "heartbeat"
    observation_id: MessageId
    observation_sequence: int = Field(ge=1)
    observed_at: UtcDateTime
    facts: HeartbeatFacts


__all__ = ["HeartbeatAccelerator", "HeartbeatFacts", "HeartbeatObservation"]
