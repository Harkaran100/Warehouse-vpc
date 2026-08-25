"""P2-017 materialization of the P2-012 journal into Phase 1 sync work."""

from __future__ import annotations

from pathlib import Path

from tests.phase1.edge import test_outbox_sync as phase1
from tests.phase2.edge.test_live_evidence import _active_observation, _Encoder, _finalizer
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge.installation import (
    EdgeInstallation,
    EdgeStatePaths,
    InstallationPairingState,
    InstallationRecord,
)
from warehouse_vpc.edge.live_evidence_sync import LiveEvidenceSyncAdapter
from warehouse_vpc.edge.live_execution import LiveCandidateObservation
from warehouse_vpc.edge.outbox_sync import EdgeOutboxDispatcher
from warehouse_vpc.edge.store import EdgeOperationalStore


def _scope(observation: LiveCandidateObservation) -> AgentInstallationScope:
    raw = observation.scope
    return AgentInstallationScope(
        organization_id=raw.organization_id,
        facility_id=raw.facility_id,
        site_agent_id=raw.site_agent_id,
        agent_installation_id=raw.agent_installation_id,
    )


def test_finalized_live_journal_becomes_one_existing_event_and_manifest_lane(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    root = tmp_path / "evidence"
    with store:
        finalized = _finalizer(store, state, bundle, root, _Encoder()).finalize(observation)
        assert finalized.outbox_item_id is not None

    result = LiveEvidenceSyncAdapter(
        database_path=tmp_path / "edge.db", evidence_root=root
    ).materialize_due(_scope(observation))

    assert len(result) == 1
    assert result[0].disposition == "MATERIALIZED"
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        assert set(store.fetch_all(
            "SELECT operation_kind, referenced_resource_kind, state FROM outbox_operations "
            "ORDER BY created_at, outbox_item_id"
        )) == {
            ("live.evidence.finalized.v1", "live_evidence", "ACKNOWLEDGED"),
            ("event.lifecycle.v1", "event", "PENDING"),
            ("evidence.manifest.v1", "evidence", "PENDING"),
        }
        assert store.fetch_one(
            "SELECT source_kind, source_asset_id, stream_session_id FROM processing_runs"
        ) == ("STREAM", None, observation.stream_session_id)
        assert store.fetch_one(
            "SELECT COUNT(*) FROM live_event_evidence_delivery_links"
        ) == (1,)

    assert LiveEvidenceSyncAdapter(
        database_path=tmp_path / "edge.db", evidence_root=root
    ).materialize_due(_scope(observation)) == ()


def test_existing_dispatcher_delivers_live_event_then_manifest_without_a_live_uploader(
    tmp_path: Path,
) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    root = tmp_path / "evidence"
    with store:
        _finalizer(store, state, bundle, root, _Encoder()).finalize(observation)
    paths = EdgeStatePaths(root=tmp_path, database_path=tmp_path / "edge.db", lock_path=tmp_path / "edge.lock")
    installation = EdgeInstallation(
        paths,
        InstallationRecord(
            installation_id=observation.scope.agent_installation_id,
            pairing_state=InstallationPairingState.PAIRED,
            organization_id=observation.scope.organization_id,
            facility_id=observation.scope.facility_id,
            site_agent_id=observation.scope.site_agent_id,
            created_at="2026-08-23T00:00:00Z", updated_at="2026-08-23T00:00:00Z",
        ),
    )
    clock = phase1._Clock()
    transport = phase1._Transport()
    dispatcher = EdgeOutboxDispatcher(
        installation, transport, phase1._advertisement(), evidence_root=root,
        now=clock.now, jitter=lambda: 0.0,
    )

    first = dispatcher.dispatch_due()
    second = dispatcher.dispatch_due()

    assert [result.disposition for result in first] == ["ACKNOWLEDGED", "ACKNOWLEDGED"]
    assert [result.disposition for result in second] == ["ACKNOWLEDGED"]
    assert transport.events[0].payload.stream_session_id == observation.stream_session_id
    assert transport.events[0].payload.live_provenance is not None
    assert transport.manifests[0].payload.live_provenance == transport.events[0].payload.live_provenance


def test_tampered_finalized_artifact_is_quarantined_before_sync(tmp_path: Path) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    root = tmp_path / "evidence"
    with store:
        finalized = _finalizer(store, state, bundle, root, _Encoder()).finalize(observation)
        assert finalized.event_id is not None
    (root / finalized.event_id / "event.mp4").write_bytes(b"tampered")

    result = LiveEvidenceSyncAdapter(
        database_path=tmp_path / "edge.db", evidence_root=root
    ).materialize_due(_scope(observation))

    assert result[0].disposition == "QUARANTINED"
    assert not (root / finalized.event_id).exists()
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        assert store.fetch_one(
            "SELECT state, block_code FROM live_event_evidence_finalizations"
        ) == ("BLOCKED", "RECOVERY_FAILED")
        assert store.fetch_one(
            "SELECT state, last_error_code FROM outbox_operations"
        ) == ("QUARANTINED", "LIVE_EVIDENCE_ARTIFACT_INVALID")
        assert store.fetch_one("SELECT COUNT(*) FROM operational_events") == (0,)
