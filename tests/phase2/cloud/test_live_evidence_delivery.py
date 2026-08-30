"""P2-017 cloud convergence through the unchanged P1 sync services."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, cast

import pytest
import sqlalchemy as sa

from tests.phase1.cloud import test_event_ingest as phase1
from warehouse_vpc.cloud.event_ingest import EventIngestionError
from warehouse_vpc.cloud.evidence_delivery import EvidenceDeliveryError
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    event_lifecycle_events,
    evidence_delivery_receipts,
    evidence_manifests,
    live_event_evidence_provenance,
    live_shadow_configuration_bundles,
    live_shadow_configuration_confirmations,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.live import (
    APPROVED_LIVE_THRESHOLD_POLICY,
    CredentialReference,
    DesiredLiveState,
    EvidencePolicyReference,
    ExecutableLocationProfileContent,
    FrameSpace,
    LiveShadowConfigurationBundle,
    LiveShadowSemanticConfiguration,
    LocationProfileContent,
    LocationProfileReference,
    LocationProfileZone,
    ModelPipelineReference,
    PixelPoint,
    ProcedureConfirmationReference,
    ProcedureReference,
    ThresholdPolicyReference,
)
from warehouse_vpc.contracts.scope import CameraScope, FacilityScope
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EvidenceManifest,
    EvidenceObjectKind,
    LiveEventProvenance,
    LiveEvidenceFailureCode,
)


@pytest.fixture()
def cloud_store(isolated_phase2_cloud_database_url: str) -> Iterator[CloudRepositoryStore]:
    """Reuse the established P1 trust/evidence seed in a P2 Docker schema."""

    factory = cast(
        Callable[[str], Iterator[CloudRepositoryStore]], cast(Any, phase1.store).__wrapped__
    )
    generator = factory(isolated_phase2_cloud_database_url)
    store = next(generator)
    _seed_live_authority(store)
    try:
        yield store
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def _provenance() -> LiveEventProvenance:
    bundle = _authoritative_bundle()
    return LiveEventProvenance(
        occurrence_id="occ_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        stream_session_id="stream_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_bundle_id="cfg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_content_digest=bundle.content_digest,
        semantic_digest=bundle.semantic_digest,
        confirmation_operation_id="op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        procedure_id="w-saf-004-shadow", procedure_version=1, procedure_hash="1" * 64,
        location_profile_id="dock-profile", location_profile_version=1,
        location_profile_hash=_executable_profile().content_hash,
        model_id="yolo-base", model_version="11.0.0", pipeline_id="warehouse-shadow",
        pipeline_version="1.0.0", template_id="W-SAF-004", zone_id="dock-zone",
        entity_category="person", rule_text="person remained in the restricted dock zone",
        severity="medium",
    )


def _authoritative_bundle() -> LiveShadowConfigurationBundle:
    frame = FrameSpace(width=1920, height=1080)
    profile_content = _executable_profile()
    profile_hash = profile_content.content_hash
    semantic = LiveShadowSemanticConfiguration(
        scope=CameraScope(
            organization_id=phase1.ORG,
            facility_id=phase1.FAC,
            site_agent_id=phase1.AGENT,
            agent_installation_id=phase1.INSTALLATION,
            camera_id=phase1.CAMERA,
        ),
        credential=CredentialReference(
            credential_id="cred_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            credential_version=1,
        ),
        frame_space=frame,
        location_profile=LocationProfileReference(
            location_profile_id="dock-profile",
            camera_id=phase1.CAMERA,
            version=1,
            content_hash=profile_hash,
            frame_space=frame,
        ),
        procedure=ProcedureReference(
            procedure_id="w-saf-004-shadow", version=1, content_hash="1" * 64
        ),
        evidence_policy=EvidencePolicyReference(
            policy_id="phase2-triggered-evidence", version=1, content_hash="2" * 64
        ),
        model_pipeline=ModelPipelineReference(
            model_id="yolo-base",
            model_version="11.0.0",
            pipeline_id="warehouse-shadow",
            pipeline_version="1.0.0",
        ),
        threshold_policy=ThresholdPolicyReference(
            policy_id="person-presence-threshold",
            version=1,
            content_hash=APPROVED_LIVE_THRESHOLD_POLICY.content_hash,
        ),
    )
    confirmation = ProcedureConfirmationReference(
        confirmation_operation_id="op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        semantic_digest=semantic.semantic_digest,
        confirmed_at=phase1.NOW,
    )
    content = {
        "semantic_configuration": semantic.model_dump(mode="json"),
        "semantic_digest": semantic.semantic_digest,
        "confirmation": confirmation.model_dump(mode="json"),
        "desired_state": DesiredLiveState.SHADOW.value,
        "location_profile_content": profile_content.model_dump(mode="json"),
        "threshold_policy_content": APPROVED_LIVE_THRESHOLD_POLICY.model_dump(
            mode="json"
        ),
        "compatibility": {
            "minimum_schema_version": 1,
            "maximum_schema_version": 1,
            "required_capabilities": [
                "live-shadow.h264-no-audio",
                "live-shadow.mps",
                "live-shadow.rtsp-tcp",
            ],
        },
    }
    return LiveShadowConfigurationBundle(
        configuration_bundle_id="cfg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_version=1,
        content_digest=canonical_sha256(cast(JsonValue, content)),
        semantic_configuration=semantic,
        semantic_digest=semantic.semantic_digest,
        confirmation=confirmation,
        desired_state=DesiredLiveState.SHADOW,
        location_profile_content=profile_content,
        threshold_policy_content=APPROVED_LIVE_THRESHOLD_POLICY,
    )


def _profile_content() -> LocationProfileContent:
    return LocationProfileContent(
        location_profile_id="dock-profile",
        zones=(
            LocationProfileZone(
                zone_id="dock-zone",
                name="Dock zone",
                purpose="dock",
                polygon=(
                    PixelPoint(x=100, y=100),
                    PixelPoint(x=900, y=100),
                    PixelPoint(x=900, y=700),
                    PixelPoint(x=100, y=700),
                ),
            ),
        ),
    )


def _executable_profile() -> ExecutableLocationProfileContent:
    return ExecutableLocationProfileContent(
        content=_profile_content(),
        frame_space=FrameSpace(width=1920, height=1080),
        source_test_operation_id="op_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        setup_snapshot_operation_id="op_cccccccccccccccccccccccccccccccc",
        setup_snapshot_evidence_id="evd_dddddddddddddddddddddddddddddddd",
    )


def _seed_live_authority(store: CloudRepositoryStore) -> None:
    bundle = _authoritative_bundle()
    semantic = bundle.semantic_configuration
    with store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        transaction._execute(
            sa.insert(live_shadow_configuration_confirmations).values(
                confirmation_operation_id=bundle.confirmation.confirmation_operation_id,
                organization_id=phase1.ORG,
                facility_id=phase1.FAC,
                site_agent_id=phase1.AGENT,
                agent_installation_id=phase1.INSTALLATION,
                camera_id=phase1.CAMERA,
                semantic_digest=bundle.semantic_digest,
                semantic_document=semantic.model_dump(mode="json"),
                preview_text="Approved synthetic W-SAF-004 preview",
                confirmed_by_user_id=phase1.ADMIN,
                confirmed_at=phase1.NOW,
                created_at=phase1.NOW,
            )
        )
        transaction._execute(
            sa.insert(live_shadow_configuration_bundles).values(
                configuration_bundle_id=bundle.configuration_bundle_id,
                request_operation_id="op_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                request_kind="START",
                request_digest="e" * 64,
                organization_id=phase1.ORG,
                facility_id=phase1.FAC,
                site_agent_id=phase1.AGENT,
                agent_installation_id=phase1.INSTALLATION,
                camera_id=phase1.CAMERA,
                configuration_version=1,
                desired_state=DesiredLiveState.SHADOW.value,
                semantic_digest=bundle.semantic_digest,
                confirmation_operation_id=bundle.confirmation.confirmation_operation_id,
                content_digest=bundle.content_digest,
                bundle_digest=canonical_sha256(bundle.model_dump(mode="json")),
                bundle_document=bundle.model_dump(mode="json"),
                published_by_user_id=phase1.ADMIN,
                published_at=phase1.NOW,
                created_at=phase1.NOW,
            )
        )


def _live_event() -> ContractEnvelope[EventLifecycle]:
    base = phase1._request()
    payload = base.payload.model_copy(
        update={
            "source_asset_id": None,
            "stream_session_id": "stream_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "live_provenance": _provenance(),
        }
    )
    return ContractEnvelope[EventLifecycle].create(
        contract_name=base.contract_name, schema_version=base.schema_version,
        operation=base.operation, scope=base.scope, payload=payload, produced_at=base.produced_at,
    )


def _live_manifest() -> ContractEnvelope[EvidenceManifest]:
    base = phase1._manifest_request()
    payload = base.payload.model_copy(
        update={
            "source_asset_id": None,
            "stream_session_id": "stream_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "live_provenance": _provenance(),
        }
    )
    return ContractEnvelope[EvidenceManifest].create(
        contract_name=base.contract_name, schema_version=base.schema_version,
        operation=base.operation, scope=base.scope, payload=payload, produced_at=base.produced_at,
    )


def test_live_manifest_persists_one_exact_provenance_join_after_p1_event_ingest(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(certificate_principal=phase1.PRINCIPAL, request=event)
    client = phase1._EvidenceObjectClient()
    delivery = phase1._delivery_service(cloud_store, client)

    first = delivery.authorize_manifest(certificate_principal=phase1.PRINCIPAL, request=_live_manifest())
    second = delivery.authorize_manifest(certificate_principal=phase1.PRINCIPAL, request=_live_manifest())

    assert first.acknowledgement.payload.model_dump(exclude={"request_message_id"}) == (
        second.acknowledgement.payload.model_dump(exclude={"request_message_id"})
    )
    with cloud_store.transaction(FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)) as tx:
        row = tx._execute(sa.select(live_event_evidence_provenance)).mappings().one()
    assert row["event_id"] == event.payload.event_id
    assert row["evidence_id"] == first.acknowledgement.payload.evidence_id
    assert row["stream_session_id"] == event.payload.stream_session_id
    assert row["configuration_bundle_id"] == _provenance().configuration_bundle_id
    assert row["rule_text"] == _provenance().rule_text
    assert client.grant_count == 2


def test_edge_declared_evidence_failure_cannot_receive_manifest_or_upload_grant(
    cloud_store: CloudRepositoryStore,
) -> None:
    base = _live_event()
    failed_event = ContractEnvelope[EventLifecycle].create(
        contract_name=base.contract_name,
        schema_version=base.schema_version,
        operation=base.operation,
        scope=base.scope,
        payload=base.payload.model_copy(
            update={
                "evidence_status": "FAILED",
                "evidence_failure_code": LiveEvidenceFailureCode.ENCODER_FAILED,
            }
        ),
        produced_at=base.produced_at,
    )
    phase1._service(cloud_store).ingest(
        certificate_principal=phase1.PRINCIPAL, request=failed_event
    )
    client = phase1._EvidenceObjectClient()

    with pytest.raises(EvidenceDeliveryError, match="manifest conflicts"):
        phase1._delivery_service(cloud_store, client).authorize_manifest(
            certificate_principal=phase1.PRINCIPAL, request=_live_manifest()
        )

    assert client.grant_count == 0
    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        manifest_count = transaction._execute(
            sa.select(sa.func.count()).select_from(evidence_manifests)
        ).scalar_one()
        delivery_receipt_count = transaction._execute(
            sa.select(sa.func.count()).select_from(evidence_delivery_receipts)
        ).scalar_one()
    assert (int(manifest_count), int(delivery_receipt_count)) == (0, 0)


def test_exact_manifest_retry_cannot_mint_a_grant_after_terminal_failure(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(
        certificate_principal=phase1.PRINCIPAL, request=event
    )
    client = phase1._EvidenceObjectClient()
    delivery = phase1._delivery_service(cloud_store, client)
    manifest = _live_manifest()
    delivery.authorize_manifest(
        certificate_principal=phase1.PRINCIPAL, request=manifest
    )
    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        transaction._execute(
            sa.update(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == event.payload.event_id)
            .values(
                evidence_status="FAILED",
                evidence_failure_code=LiveEvidenceFailureCode.ENCODER_FAILED.value,
            )
        )

    with pytest.raises(EvidenceDeliveryError, match="manifest conflicts"):
        delivery.authorize_manifest(
            certificate_principal=phase1.PRINCIPAL, request=manifest
        )

    assert client.grant_count == 1
    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        manifest_count = transaction._execute(
            sa.select(sa.func.count()).select_from(evidence_manifests)
        ).scalar_one()
        delivery_receipt_count = transaction._execute(
            sa.select(sa.func.count()).select_from(evidence_delivery_receipts)
        ).scalar_one()
    assert (int(manifest_count), int(delivery_receipt_count)) == (1, 1)


def test_legacy_failed_event_without_reason_retains_manifest_retry_compatibility(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(
        certificate_principal=phase1.PRINCIPAL, request=event
    )
    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        transaction._execute(
            sa.update(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == event.payload.event_id)
            .values(evidence_status="FAILED", evidence_failure_code=None)
        )
    client = phase1._EvidenceObjectClient()

    authorization = phase1._delivery_service(
        cloud_store, client
    ).authorize_manifest(
        certificate_principal=phase1.PRINCIPAL, request=_live_manifest()
    )

    assert authorization.acknowledgement.payload.verification_state == "PENDING"
    assert client.grant_count == 1
    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        object_key = transaction._execute(
            sa.select(evidence_manifests.c.object_key)
        ).scalar_one()
    assert object_key.endswith(f"/{_live_manifest().payload.evidence_id}")


@pytest.mark.parametrize("valid_object", [True, False])
def test_completion_cannot_overwrite_a_terminal_edge_failure(
    cloud_store: CloudRepositoryStore,
    valid_object: bool,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(
        certificate_principal=phase1.PRINCIPAL, request=event
    )
    client = phase1._EvidenceObjectClient()
    delivery = phase1._delivery_service(cloud_store, client)
    delivery.authorize_manifest(
        certificate_principal=phase1.PRINCIPAL, request=_live_manifest()
    )
    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        transaction._execute(
            sa.update(event_lifecycle_events)
            .where(event_lifecycle_events.c.event_id == event.payload.event_id)
            .values(
                evidence_status="FAILED",
                evidence_failure_code=LiveEvidenceFailureCode.ENCODER_FAILED.value,
            )
        )
    client.head_response = phase1._head_response()
    if not valid_object:
        client.head_response["ContentLength"] = len(phase1.EVIDENCE_BYTES) + 1

    with pytest.raises(EvidenceDeliveryError, match="upload conflicts"):
        delivery.complete_upload(
            certificate_principal=phase1.PRINCIPAL,
            request=phase1._completion_request(),
        )

    with cloud_store.transaction(
        FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)
    ) as transaction:
        manifest_state = transaction._execute(
            sa.select(evidence_manifests.c.verification_state)
        ).scalar_one()
        event_row = transaction._execute(
            sa.select(
                event_lifecycle_events.c.evidence_status,
                event_lifecycle_events.c.evidence_failure_code,
            )
        ).mappings().one()
        delivery_receipt_count = transaction._execute(
            sa.select(sa.func.count()).select_from(evidence_delivery_receipts)
        ).scalar_one()
    assert manifest_state == "PENDING"
    assert event_row["evidence_status"] == "FAILED"
    assert event_row["evidence_failure_code"] == LiveEvidenceFailureCode.ENCODER_FAILED.value
    assert int(delivery_receipt_count) == 1


def test_manifest_with_distinct_live_provenance_cannot_merge_into_the_event(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(certificate_principal=phase1.PRINCIPAL, request=event)
    manifest = _live_manifest()
    assert manifest.payload.live_provenance is not None
    conflicting = manifest.payload.live_provenance.model_copy(update={"rule_text": "different rule"})
    request = ContractEnvelope[EvidenceManifest].create(
        contract_name=manifest.contract_name, schema_version=manifest.schema_version,
        operation=manifest.operation, scope=manifest.scope,
        payload=manifest.payload.model_copy(update={"live_provenance": conflicting}),
        produced_at=manifest.produced_at,
    )

    with pytest.raises(EvidenceDeliveryError, match="conflicts"):
        phase1._delivery_service(cloud_store, phase1._EvidenceObjectClient()).authorize_manifest(
            certificate_principal=phase1.PRINCIPAL, request=request
        )
    with cloud_store.transaction(FacilityScope(organization_id=phase1.ORG, facility_id=phase1.FAC)) as tx:
        assert int(tx._execute(sa.select(sa.func.count()).select_from(live_event_evidence_provenance)).scalar_one()) == 1


def test_live_event_rejects_a_manifest_that_omits_its_provenance(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(certificate_principal=phase1.PRINCIPAL, request=event)
    manifest = _live_manifest()
    request = ContractEnvelope[EvidenceManifest].create(
        contract_name=manifest.contract_name, schema_version=manifest.schema_version,
        operation=manifest.operation, scope=manifest.scope,
        payload=manifest.payload.model_copy(update={"live_provenance": None}),
        produced_at=manifest.produced_at,
    )

    with pytest.raises(EvidenceDeliveryError, match="conflicts"):
        phase1._delivery_service(cloud_store, phase1._EvidenceObjectClient()).authorize_manifest(
            certificate_principal=phase1.PRINCIPAL, request=request
        )


def test_live_event_rejects_provenance_not_resolved_by_cloud_authority(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    assert event.payload.live_provenance is not None
    forged = event.payload.live_provenance.model_copy(
        update={"configuration_bundle_id": "cfg_ffffffffffffffffffffffffffffffff"}
    )
    request = ContractEnvelope[EventLifecycle].create(
        contract_name=event.contract_name,
        schema_version=event.schema_version,
        operation=event.operation,
        scope=event.scope,
        payload=event.payload.model_copy(update={"live_provenance": forged}),
        produced_at=event.produced_at,
    )

    with pytest.raises(EventIngestionError, match="provenance"):
        phase1._service(cloud_store).ingest(
            certificate_principal=phase1.PRINCIPAL, request=request
        )


def test_live_event_rejects_setup_snapshot_as_review_evidence(
    cloud_store: CloudRepositoryStore,
) -> None:
    event = _live_event()
    phase1._service(cloud_store).ingest(
        certificate_principal=phase1.PRINCIPAL, request=event
    )
    manifest = _live_manifest()
    request = ContractEnvelope[EvidenceManifest].create(
        contract_name=manifest.contract_name,
        schema_version=manifest.schema_version,
        operation=manifest.operation,
        scope=manifest.scope,
        payload=manifest.payload.model_copy(
            update={
                "object_kind": EvidenceObjectKind.SETUP_SNAPSHOT,
                "media_type": "image/jpeg",
            }
        ),
        produced_at=manifest.produced_at,
    )

    with pytest.raises(EvidenceDeliveryError, match="conflicts"):
        phase1._delivery_service(
            cloud_store, phase1._EvidenceObjectClient()
        ).authorize_manifest(certificate_principal=phase1.PRINCIPAL, request=request)
