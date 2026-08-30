"""P1-030 authenticated, idempotent cloud event-lifecycle ingestion."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal, cast

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import RowMapping

from warehouse_vpc.cloud.agent_auth import AgentRequestAuthenticator
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryConflictError,
)
from warehouse_vpc.cloud.schema import (
    event_lifecycle_events,
    event_lifecycle_receipts,
    idempotency_receipts,
    live_event_evidence_provenance,
    live_shadow_configuration_bundles,
)
from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.live import DesiredLiveState, LiveShadowConfigurationBundle
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EventLifecycleAcknowledgement,
    LiveEvidenceFailureCode,
)
from warehouse_vpc.contracts.timestamps import require_utc_datetime
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE, validate_envelope_policy


class EventIngestionError(RuntimeError):
    """The cloud cannot safely ingest an event lifecycle operation."""


type ReceiptRow = RowMapping | Mapping[str, Any]


class EventLifecycleIngestionService:
    """Commit one event effect and durable receipt in a single cloud transaction."""

    def __init__(
        self,
        store: CloudRepositoryStore,
        authenticator: AgentRequestAuthenticator,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._now = now or (lambda: datetime.now(UTC))

    def ingest(
        self,
        *,
        certificate_principal: str,
        request: ContractEnvelope[EventLifecycle],
        mqtt_topic: str | None = None,
    ) -> ContractEnvelope[EventLifecycleAcknowledgement]:
        """Authenticate, persist, and return the original logical acknowledgement."""

        if not isinstance(request.payload, EventLifecycle):
            raise TypeError("event lifecycle ingestion requires its typed request")
        definition = TRUST_CONTRACT_CATALOGUE.definition("event.lifecycle")
        if definition is None:
            raise EventIngestionError("event lifecycle contract is not registered")
        try:
            validate_envelope_policy(
                request,
                definition,
                expected_direction=definition.direction,
                expected_payload_type=EventLifecycle,
            )
            if (
                require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
                != request.payload.outbox_item_id
            ):
                raise ValueError("event lifecycle operation identity does not match its outbox item")
        except (TypeError, ValueError) as exc:
            raise EventIngestionError("event lifecycle request is invalid") from exc

        decision = self._authenticator.authenticate(
            certificate_principal=certificate_principal,
            envelope=request,
            mqtt_topic=mqtt_topic,
        )
        try:
            receipt = self._persist(decision.scope, request)
        except RepositoryConflictError as exc:
            raise EventIngestionError("event lifecycle conflicts") from exc
        response_definition = TRUST_CONTRACT_CATALOGUE.definition("event.lifecycle_result")
        if response_definition is None:
            raise EventIngestionError("event lifecycle result contract is not registered")
        return ContractEnvelope[EventLifecycleAcknowledgement].create(
            contract_name=response_definition.contract_name,
            schema_version=response_definition.current_version,
            operation=OperationReference(
                kind=response_definition.operation_kind,
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=decision.scope,
            payload=EventLifecycleAcknowledgement(
                request_message_id=request.message_id,
                outbox_item_id=str(receipt["outbox_item_id"]),
                event_id=str(receipt["event_id"]),
                transition_version=int(receipt["transition_version"]),
                lifecycle_status=cast(
                    Literal["OPEN", "RESOLVED", "OBSERVATION_LOST"],
                    str(receipt["lifecycle_status"]),
                ),
                evidence_status=cast(
                    Literal["AWAITING_EVIDENCE", "VERIFIED", "FAILED"],
                    str(receipt["evidence_status"]),
                ),
                evidence_failure_code=cast(
                    LiveEvidenceFailureCode | None,
                    receipt["evidence_failure_code"],
                ),
                status=cast(Literal["ACCEPTED"], str(receipt["acknowledgement_status"])),
            ),
            produced_at=require_utc_datetime(self._now()),
        )

    def _persist(
        self,
        scope: AgentInstallationScope,
        request: ContractEnvelope[EventLifecycle],
    ) -> ReceiptRow:
        payload = request.payload
        outbox_item_id = require_identity(request.operation.identity, IdentityKind.OUTBOX_ITEM)
        received_at = require_utc_datetime(self._now())
        with self._store.transaction(
            FacilityScope(organization_id=scope.organization_id, facility_id=scope.facility_id)
        ) as transaction:
            transaction._execute(
                sa.text(
                    "SELECT pg_advisory_xact_lock("
                    "hashtext(:scope_key), hashtext(:outbox_item_id))"
                ).bindparams(
                    scope_key=f"{scope.organization_id}:{scope.facility_id}",
                    outbox_item_id=outbox_item_id,
                )
            )
            inserted = transaction._execute(
                pg_insert(idempotency_receipts)
                .values(
                    outbox_item_id=outbox_item_id,
                    scope_kind="camera",
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=scope.site_agent_id,
                    agent_installation_id=scope.agent_installation_id,
                    camera_id=payload.camera_id,
                    operation_kind=request.operation.kind,
                    operation_schema_version=request.schema_version,
                    payload_digest=request.payload_digest,
                )
                .on_conflict_do_nothing(index_elements=[idempotency_receipts.c.outbox_item_id])
                .returning(idempotency_receipts.c.outbox_item_id)
            ).scalar_one_or_none()
            if inserted is None:
                existing = transaction._execute(
                    sa.select(idempotency_receipts)
                    .where(idempotency_receipts.c.outbox_item_id == outbox_item_id)
                    .with_for_update()
                ).mappings().one_or_none()
                if existing is None or not self._matches_idempotency(scope, request, existing):
                    raise EventIngestionError("event lifecycle conflicts")
                receipt = transaction._execute(
                    sa.select(event_lifecycle_receipts)
                    .where(event_lifecycle_receipts.c.outbox_item_id == outbox_item_id)
                    .with_for_update()
                ).mappings().one_or_none()
                if receipt is None:
                    raise EventIngestionError("event lifecycle receipt is unavailable")
                return receipt

            current = self._lock_or_create_event(transaction, scope, payload, received_at)
            self._persist_live_provenance(transaction, scope, payload, received_at)
            transaction._execute(
                sa.insert(event_lifecycle_receipts).values(
                    outbox_item_id=outbox_item_id,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=scope.site_agent_id,
                    agent_installation_id=scope.agent_installation_id,
                    camera_id=payload.camera_id,
                    event_id=payload.event_id,
                    transition_version=payload.transition_version,
                    lifecycle_status=payload.lifecycle_status,
                    evidence_status=current["evidence_status"],
                    evidence_failure_code=current["evidence_failure_code"],
                    payload_digest=request.payload_digest,
                    acknowledged_at=received_at,
                )
            )
            return current

    @staticmethod
    def _persist_live_provenance(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        payload: EventLifecycle,
        received_at: datetime,
    ) -> None:
        provenance = payload.live_provenance
        if provenance is None:
            return
        if (
            payload.configuration_bundle_id is not None
            or payload.configuration_content_digest is not None
            or payload.source_asset_id is not None
            or payload.stream_session_id != provenance.stream_session_id
        ):
            raise EventIngestionError("live event provenance conflicts")
        EventLifecycleIngestionService._require_authoritative_live_provenance(
            transaction, scope, payload
        )
        values: dict[str, object] = {
            "event_id": payload.event_id,
            "evidence_id": provenance.evidence_id,
            "organization_id": scope.organization_id,
            "facility_id": scope.facility_id,
            "site_agent_id": scope.site_agent_id,
            "agent_installation_id": scope.agent_installation_id,
            "camera_id": payload.camera_id,
            "processing_run_id": payload.processing_run_id,
            "stream_session_id": provenance.stream_session_id,
            "configuration_bundle_id": provenance.configuration_bundle_id,
            "configuration_content_digest": provenance.configuration_content_digest,
            "semantic_digest": provenance.semantic_digest,
            "confirmation_operation_id": provenance.confirmation_operation_id,
            "occurrence_id": provenance.occurrence_id,
            "procedure_id": provenance.procedure_id,
            "procedure_version": provenance.procedure_version,
            "procedure_hash": provenance.procedure_hash,
            "location_profile_id": provenance.location_profile_id,
            "location_profile_version": provenance.location_profile_version,
            "location_profile_hash": provenance.location_profile_hash,
            "model_id": provenance.model_id,
            "model_version": provenance.model_version,
            "pipeline_id": provenance.pipeline_id,
            "pipeline_version": provenance.pipeline_version,
            "template_id": provenance.template_id,
            "zone_id": provenance.zone_id,
            "entity_category": provenance.entity_category,
            "rule_text": provenance.rule_text,
            "severity": provenance.severity,
            "created_at": received_at,
            "schema_version": 1,
        }
        inserted = transaction._execute(
            pg_insert(live_event_evidence_provenance)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[live_event_evidence_provenance.c.event_id])
            .returning(live_event_evidence_provenance.c.event_id)
        ).scalar_one_or_none()
        if inserted is not None:
            return
        existing = transaction._execute(
            sa.select(live_event_evidence_provenance)
            .where(live_event_evidence_provenance.c.event_id == payload.event_id)
            .with_for_update()
        ).mappings().one_or_none()
        if existing is None or any(existing[key] != value for key, value in values.items() if key != "created_at"):
            raise EventIngestionError("live event provenance conflicts")

    @staticmethod
    def _require_authoritative_live_provenance(
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        payload: EventLifecycle,
    ) -> None:
        provenance = payload.live_provenance
        assert provenance is not None
        row = (
            transaction._execute(
                sa.select(live_shadow_configuration_bundles).where(
                    live_shadow_configuration_bundles.c.configuration_bundle_id
                    == provenance.configuration_bundle_id,
                    live_shadow_configuration_bundles.c.organization_id
                    == scope.organization_id,
                    live_shadow_configuration_bundles.c.facility_id == scope.facility_id,
                    live_shadow_configuration_bundles.c.site_agent_id == scope.site_agent_id,
                    live_shadow_configuration_bundles.c.agent_installation_id
                    == scope.agent_installation_id,
                    live_shadow_configuration_bundles.c.camera_id == payload.camera_id,
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise EventIngestionError("live event provenance is unavailable")
        try:
            bundle = LiveShadowConfigurationBundle.model_validate(row["bundle_document"])
        except ValueError as exc:
            raise EventIngestionError("live event provenance is unavailable") from exc
        semantic = bundle.semantic_configuration
        model = semantic.model_pipeline
        if (
            bundle.desired_state is not DesiredLiveState.SHADOW
            or bundle.content_digest != str(row["content_digest"])
            or bundle.semantic_digest != str(row["semantic_digest"])
            or canonical_sha256(bundle.model_dump(mode="json")) != str(row["bundle_digest"])
            or provenance.configuration_content_digest != bundle.content_digest
            or provenance.semantic_digest != bundle.semantic_digest
            or provenance.confirmation_operation_id
            != bundle.confirmation.confirmation_operation_id
            or provenance.procedure_id != semantic.procedure.procedure_id
            or provenance.procedure_version != semantic.procedure.version
            or provenance.procedure_hash != semantic.procedure.content_hash
            or provenance.location_profile_id
            != semantic.location_profile.location_profile_id
            or provenance.location_profile_version != semantic.location_profile.version
            or provenance.location_profile_hash != semantic.location_profile.content_hash
            or provenance.model_id != model.model_id
            or provenance.model_version != model.model_version
            or provenance.pipeline_id != model.pipeline_id
            or provenance.pipeline_version != model.pipeline_version
            or provenance.template_id != semantic.procedure.template_id
        ):
            raise EventIngestionError("live event provenance conflicts")

    def _lock_or_create_event(
        self,
        transaction: CloudRepositoryTransaction,
        scope: AgentInstallationScope,
        payload: EventLifecycle,
        received_at: datetime,
    ) -> ReceiptRow:
        values = self._event_values(scope, payload)
        created = transaction._execute(
            pg_insert(event_lifecycle_events)
            .values(**values)
            .on_conflict_do_nothing(index_elements=[event_lifecycle_events.c.event_id])
            .returning(event_lifecycle_events.c.event_id)
        ).scalar_one_or_none()
        if created is not None:
            return {
                "outbox_item_id": payload.outbox_item_id,
                "event_id": payload.event_id,
                "transition_version": payload.transition_version,
                "lifecycle_status": payload.lifecycle_status,
                "evidence_status": payload.evidence_status,
                "evidence_failure_code": payload.evidence_failure_code,
                "acknowledgement_status": "ACCEPTED",
            }

        current = transaction._execute(
            sa.select(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == payload.event_id)
            .with_for_update()
        ).mappings().one_or_none()
        if current is None or not self._matches_event(scope, payload, current):
            raise EventIngestionError("event lifecycle conflicts")
        if payload.transition_version <= int(current["transition_version"]):
            raise EventIngestionError("event lifecycle transition conflicts")
        transaction._execute(
            sa.update(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == payload.event_id)
            .values(
                lifecycle_status=payload.lifecycle_status,
                transition_version=payload.transition_version,
                status_at=payload.status_at,
                updated_at=sa.func.clock_timestamp(),
            )
        )
        return {
            "outbox_item_id": payload.outbox_item_id,
            "event_id": payload.event_id,
            "transition_version": payload.transition_version,
            "lifecycle_status": payload.lifecycle_status,
            "evidence_status": str(current["evidence_status"]),
            "evidence_failure_code": current["evidence_failure_code"],
            "acknowledgement_status": "ACCEPTED",
        }

    @staticmethod
    def _event_values(scope: AgentInstallationScope, payload: EventLifecycle) -> dict[str, object]:
        return {
            "event_id": payload.event_id,
            "organization_id": scope.organization_id,
            "facility_id": scope.facility_id,
            "site_agent_id": scope.site_agent_id,
            "agent_installation_id": scope.agent_installation_id,
            "camera_id": payload.camera_id,
            "processing_run_id": payload.processing_run_id,
            "configuration_bundle_id": payload.configuration_bundle_id,
            "configuration_content_digest": payload.configuration_content_digest,
            "source_asset_id": payload.source_asset_id,
            "stream_session_id": payload.stream_session_id,
            "lifecycle_status": payload.lifecycle_status,
            "transition_version": payload.transition_version,
            "status_at": payload.status_at,
            "occurred_at": payload.occurred_at,
            "evidence_status": payload.evidence_status,
            "evidence_failure_code": payload.evidence_failure_code,
        }

    @staticmethod
    def _matches_idempotency(
        scope: AgentInstallationScope,
        request: ContractEnvelope[EventLifecycle],
        existing: ReceiptRow,
    ) -> bool:
        payload = request.payload
        return (
            str(existing["scope_kind"]) == "camera"
            and str(existing["organization_id"]) == scope.organization_id
            and str(existing["facility_id"]) == scope.facility_id
            and str(existing["site_agent_id"]) == scope.site_agent_id
            and str(existing["agent_installation_id"]) == scope.agent_installation_id
            and str(existing["camera_id"]) == payload.camera_id
            and str(existing["operation_kind"]) == request.operation.kind
            and int(existing["operation_schema_version"]) == request.schema_version
            and str(existing["payload_digest"]) == request.payload_digest
        )

    @staticmethod
    def _matches_event(
        scope: AgentInstallationScope,
        payload: EventLifecycle,
        current: ReceiptRow,
    ) -> bool:
        return (
            str(current["organization_id"]) == scope.organization_id
            and str(current["facility_id"]) == scope.facility_id
            and str(current["site_agent_id"]) == scope.site_agent_id
            and str(current["agent_installation_id"]) == scope.agent_installation_id
            and str(current["camera_id"]) == payload.camera_id
            and str(current["processing_run_id"]) == payload.processing_run_id
            and current["configuration_bundle_id"] == payload.configuration_bundle_id
            and current["configuration_content_digest"] == payload.configuration_content_digest
            and current["source_asset_id"] == payload.source_asset_id
            and current["stream_session_id"] == payload.stream_session_id
            and current["occurred_at"] == payload.occurred_at
        )


__all__ = ["EventIngestionError", "EventLifecycleIngestionService"]
