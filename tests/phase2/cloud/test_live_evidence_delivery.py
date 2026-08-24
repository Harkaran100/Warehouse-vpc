"""P2-017 cloud convergence through the unchanged P1 sync services."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, cast

import pytest
import sqlalchemy as sa

from tests.phase1.cloud import test_event_ingest as phase1
from warehouse_vpc.cloud.evidence_delivery import EvidenceDeliveryError
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import live_event_evidence_provenance
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.synchronization import (
    EventLifecycle,
    EvidenceManifest,
    LiveEventProvenance,
)


@pytest.fixture()
def cloud_store(isolated_phase2_cloud_database_url: str) -> Iterator[CloudRepositoryStore]:
    """Reuse the established P1 trust/evidence seed in a P2 Docker schema."""

    factory = cast(
        Callable[[str], Iterator[CloudRepositoryStore]], cast(Any, phase1.store).__wrapped__
    )
    generator = factory(isolated_phase2_cloud_database_url)
    store = next(generator)
    try:
        yield store
    finally:
        try:
            next(generator)
        except StopIteration:
            pass


def _provenance() -> LiveEventProvenance:
    return LiveEventProvenance(
        occurrence_id="occ_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        evidence_id="evd_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        stream_session_id="stream_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_bundle_id="cfg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        configuration_content_digest="a" * 64,
        semantic_digest="b" * 64,
        confirmation_operation_id="op_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        procedure_id="W-SAF-004", procedure_version=1, procedure_hash="c" * 64,
        location_profile_id="dock-profile", location_profile_version=1,
        location_profile_hash="d" * 64,
        model_id="yolo", model_version="synthetic", pipeline_id="live-shadow",
        pipeline_version="1", template_id="W-SAF-004", zone_id="dock-zone",
        entity_category="person", rule_text="person remained in the restricted dock zone",
        severity="medium",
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
    delivery = phase1._delivery_service(cloud_store, phase1._EvidenceObjectClient())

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
