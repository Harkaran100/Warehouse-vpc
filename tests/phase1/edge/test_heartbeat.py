"""P1-033 bounded durable heartbeat production."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from warehouse_vpc.contracts.canonical import parse_json_strict
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.envelope import ContractEnvelope
from warehouse_vpc.contracts.health import (
    HeartbeatAccelerator,
    HeartbeatFacts,
    HeartbeatObservation,
)
from warehouse_vpc.edge.heartbeat import (
    EdgeHeartbeatError,
    EdgeHeartbeatService,
    HeartbeatPolicy,
    collect_local_heartbeat_facts,
)
from warehouse_vpc.edge.heartbeat_delivery import (
    EdgeHeartbeatDeliveryError,
    EdgeHeartbeatDeliveryService,
)
from warehouse_vpc.edge.installation import EdgeInstallation
from warehouse_vpc.edge.recovery import EdgeStoragePolicy
from warehouse_vpc.edge.store import EdgeOperationalStore

_ORG = "org_" + "1" * 32
_FACILITY = "fac_" + "2" * 32
_AGENT = "agent_" + "3" * 32


def _advertisement() -> AgentCapabilityAdvertisement:
    return AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="health.heartbeat", schema_versions=(2, 1)),
        ),
    )


def _paired(tmp_path: Path) -> EdgeInstallation:
    installation = EdgeInstallation.bootstrap(tmp_path / "state")
    with (
        EdgeOperationalStore(installation.paths.database_path) as store,
        store.transaction() as transaction,
    ):
        transaction.execute(
            """UPDATE agent_installations SET organization_id = ?, facility_id = ?, site_agent_id = ?,
                   pairing_state = 'PAIRED' WHERE agent_installation_id = ?""",
            (_ORG, _FACILITY, _AGENT, installation.record.installation_id),
        )
    return installation


def _facts(*, disk_free: int = 100) -> HeartbeatFacts:
    return HeartbeatFacts(
        configuration_status="NONE",
        outbox_pending_count=0,
        disk_free_bytes=disk_free,
        disk_total_bytes=1_000,
        process_state="RUNNING",
        accelerator=HeartbeatAccelerator(configured_device="MPS", execution_available=True),
    )


def test_heartbeat_buffers_first_periodic_and_material_change_but_not_noise(tmp_path: Path) -> None:
    now = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    installation = _paired(tmp_path)
    service = EdgeHeartbeatService(
        installation,
        _advertisement(),
        now=lambda: now,
        policy=HeartbeatPolicy(cadence=timedelta(seconds=60)),
    )

    first = service.publish(_facts())
    same = service.publish(_facts())
    changed = service.publish(_facts(disk_free=90))

    assert first.disposition == "BUFFERED"
    assert first.sequence == 1
    assert same.disposition == "NOT_DUE"
    assert changed.disposition == "BUFFERED"
    assert changed.sequence == 2
    assert changed.material_change is True
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM health_buffer") == (2,)
        raw = store.fetch_one("SELECT canonical_payload FROM health_buffer WHERE sequence = 1")
    assert raw is not None
    assert (
        HeartbeatObservation.model_validate(parse_json_strict(bytes(raw[0]))).observation_sequence
        == 1
    )


def test_heartbeat_restarts_with_durable_cadence_and_records_periodic_snapshot(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    installation = _paired(tmp_path)
    first = EdgeHeartbeatService(installation, _advertisement(), now=lambda: now)
    assert first.publish(_facts()).sequence == 1

    restarted = EdgeHeartbeatService(
        installation,
        _advertisement(),
        now=lambda: now + timedelta(seconds=60),
    )
    result = restarted.publish(_facts())

    assert result.disposition == "BUFFERED"
    assert result.sequence == 2
    assert result.material_change is False


def test_heartbeat_buffer_capacity_is_explicit_and_retains_existing_observation(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    installation = _paired(tmp_path)
    service = EdgeHeartbeatService(
        installation,
        _advertisement(),
        now=lambda: now,
        storage_policy=EdgeStoragePolicy(
            health_buffer_max_pending_entries=1, health_buffer_max_pending_bytes=4096
        ),
    )
    assert service.publish(_facts()).sequence == 1
    with pytest.raises(EdgeHeartbeatError, match="retained observations"):
        service.publish(_facts(disk_free=99))
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT COUNT(*) FROM health_buffer") == (1,)


def test_local_collection_uses_aggregates_and_never_an_inferred_cloud_state(tmp_path: Path) -> None:
    installation = _paired(tmp_path)
    facts = collect_local_heartbeat_facts(
        installation,
        process_state="DEGRADED",
        accelerator=HeartbeatAccelerator(
            configured_device="MPS", execution_available=False, reason_codes=("mps_unavailable",)
        ),
        issue_codes=("accelerator_unavailable",),
    )

    assert facts.process_state == "DEGRADED"
    assert facts.configuration_status == "NONE"
    assert facts.outbox_pending_count == 0
    assert facts.outbox_quarantine_count == 0
    assert facts.last_successful_sync_at is None
    assert facts.disk_total_bytes >= facts.disk_free_bytes > 0


def test_heartbeat_refuses_a_naive_clock_from_its_caller(tmp_path: Path) -> None:
    installation = _paired(tmp_path)
    service = EdgeHeartbeatService(
        installation,
        _advertisement(),
        now=lambda: datetime(2026, 8, 19, 12, 0, tzinfo=None),  # noqa: DTZ001 - test boundary
    )

    with pytest.raises(ValueError, match="timezone-aware"):
        service.publish(_facts())


def test_heartbeat_delivery_freezes_wire_identities_until_cloud_accepts(tmp_path: Path) -> None:
    now = datetime(2026, 8, 19, 12, 0, tzinfo=UTC)
    installation = _paired(tmp_path)
    assert (
        EdgeHeartbeatService(installation, _advertisement(), now=lambda: now)
        .publish(_facts())
        .sequence
        == 1
    )
    delivery_clock = [now]
    attempted: list[ContractEnvelope[HeartbeatObservation]] = []

    def fail_after_recording(envelope: ContractEnvelope[HeartbeatObservation]) -> None:
        attempted.append(envelope)
        raise OSError("synthetic network interruption")

    with pytest.raises(EdgeHeartbeatDeliveryError, match="remains retained"):
        EdgeHeartbeatDeliveryService(
            installation, fail_after_recording, now=lambda: delivery_clock[0]
        ).deliver_pending()
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one("SELECT delivered_at FROM health_buffer WHERE sequence = 1") == (
            None,
        )
        first_operation = store.fetch_one(
            "SELECT operation_id FROM heartbeat_delivery_operations WHERE sequence = 1"
        )
    delivered: list[ContractEnvelope[HeartbeatObservation]] = []
    delivery_clock[0] += timedelta(minutes=10)
    result = EdgeHeartbeatDeliveryService(
        installation, delivered.append, now=lambda: delivery_clock[0]
    ).deliver_pending()

    assert result.delivered == 1
    assert len(attempted) == len(delivered) == 1
    assert attempted[0].operation == delivered[0].operation
    assert attempted[0].schema_version == delivered[0].schema_version == 2
    assert attempted[0].message_id != delivered[0].message_id
    assert attempted[0].produced_at < delivered[0].produced_at == delivery_clock[0]
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert (
            store.fetch_one("SELECT delivered_at FROM health_buffer WHERE sequence = 1") is not None
        )
        assert (
            store.fetch_one(
                "SELECT operation_id FROM heartbeat_delivery_operations WHERE sequence = 1"
            )
            == first_operation
        )
