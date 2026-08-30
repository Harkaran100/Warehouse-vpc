"""P2-017 materialization of the P2-012 journal into Phase 1 sync work."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.phase1.edge import test_outbox_sync as phase1
from tests.phase2.edge.test_live_evidence import _active_observation, _Encoder, _finalizer
from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.contracts.scope import AgentInstallationScope
from warehouse_vpc.edge.aws_iot_transport import AwsIotTransportRejected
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


def test_blocked_live_evidence_round_trips_bounded_failure_through_dispatcher(
    tmp_path: Path,
) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    root = tmp_path / "evidence"
    with store:
        blocked = _finalizer(
            store,
            state,
            bundle,
            root,
            _Encoder(fail=True),
        ).finalize(observation)
        assert blocked.block_code is not None
    paths = EdgeStatePaths(
        root=tmp_path,
        database_path=tmp_path / "edge.db",
        lock_path=tmp_path / "edge.lock",
    )
    installation = EdgeInstallation(
        paths,
        InstallationRecord(
            installation_id=observation.scope.agent_installation_id,
            pairing_state=InstallationPairingState.PAIRED,
            organization_id=observation.scope.organization_id,
            facility_id=observation.scope.facility_id,
            site_agent_id=observation.scope.site_agent_id,
            created_at="2026-08-23T00:00:00Z",
            updated_at="2026-08-23T00:00:00Z",
        ),
    )
    transport = phase1._Transport()
    dispatcher = EdgeOutboxDispatcher(
        installation,
        transport,
        phase1._advertisement(),
        evidence_root=root,
        now=phase1._Clock().now,
        jitter=lambda: 0.0,
    )

    result = dispatcher.dispatch_due()

    assert [item.disposition for item in result] == ["ACKNOWLEDGED"]
    assert len(transport.events) == 1
    assert transport.events[0].payload.evidence_status == "FAILED"
    assert transport.events[0].payload.evidence_failure_code is not None
    assert transport.events[0].payload.evidence_failure_code.value == "ENCODER_FAILED"
    assert transport.events[0].payload.live_provenance is not None
    assert transport.manifests == []


def test_safe_permanent_cloud_rejection_quarantines_with_exact_code(
    tmp_path: Path,
) -> None:
    installation, root, event_item, _evidence_item = phase1._seed(tmp_path)
    transport = phase1._Transport()
    transport.event_error = AwsIotTransportRejected(
        SafeContractError.create(ErrorCode.FORBIDDEN, "corr_" + "8" * 32)
    )

    result = phase1._dispatcher(
        installation, root, transport, phase1._Clock()
    ).dispatch_due()[0]

    assert result.disposition == "QUARANTINED"
    assert result.code == "FORBIDDEN"
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT state, last_error_code FROM outbox_operations WHERE outbox_item_id = ?",
            (event_item,),
        ) == ("QUARANTINED", "FORBIDDEN")


def test_safe_transient_cloud_rejection_retries_with_exact_code(
    tmp_path: Path,
) -> None:
    installation, root, event_item, _evidence_item = phase1._seed(tmp_path)
    transport = phase1._Transport()
    transport.event_error = AwsIotTransportRejected(
        SafeContractError.create(
            ErrorCode.SERVICE_UNAVAILABLE,
            "corr_" + "9" * 32,
        )
    )

    result = phase1._dispatcher(
        installation, root, transport, phase1._Clock()
    ).dispatch_due()[0]

    assert result.disposition == "RETRYABLE_FAILURE"
    assert result.code == "SERVICE_UNAVAILABLE"
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT state, last_error_code FROM outbox_operations WHERE outbox_item_id = ?",
            (event_item,),
        ) == ("RETRYABLE_FAILURE", "SERVICE_UNAVAILABLE")


@pytest.mark.parametrize(
    ("safe_code", "expected_disposition", "expected_state"),
    [
        (ErrorCode.INTEGRITY_CONFLICT, "QUARANTINED", "QUARANTINED"),
        (ErrorCode.SERVICE_UNAVAILABLE, "RETRYABLE_FAILURE", "RETRYABLE_FAILURE"),
    ],
)
def test_evidence_completion_obeys_safe_cloud_retry_disposition(
    tmp_path: Path,
    safe_code: ErrorCode,
    expected_disposition: str,
    expected_state: str,
) -> None:
    class _CompletionRejectingTransport(phase1._Transport):
        def complete_evidence_upload(self, request):  # type: ignore[no-untyped-def]
            self.completions.append(request)
            raise AwsIotTransportRejected(
                SafeContractError.create(safe_code, "corr_" + "7" * 32)
            )

    installation, root, _event_item, _evidence_item = phase1._seed(tmp_path)
    transport = _CompletionRejectingTransport()
    dispatcher = phase1._dispatcher(
        installation, root, transport, phase1._Clock()
    )
    assert [item.disposition for item in dispatcher.dispatch_due()] == [
        "ACKNOWLEDGED",
        "ACKNOWLEDGED",
    ]

    result = dispatcher.dispatch_due()[0]

    assert result.disposition == expected_disposition
    assert result.code == safe_code.value
    with EdgeOperationalStore(installation.paths.database_path) as store:
        completion = store.fetch_one(
            "SELECT outbox_item_id, state, last_error_code FROM outbox_operations "
            "WHERE operation_kind = 'evidence.upload_completion'"
        )
        assert completion is not None
        assert completion[1:] == (expected_state, safe_code.value)
        if safe_code is ErrorCode.INTEGRITY_CONFLICT:
            assert store.fetch_one(
                "SELECT reason_code FROM quarantine_entries WHERE outbox_item_id = ?",
                (completion[0],),
            ) == (ErrorCode.INTEGRITY_CONFLICT.value,)
            assert dispatcher.dispatch_due() == ()


def test_untrusted_exception_attributes_cannot_inject_code_or_force_quarantine(
    tmp_path: Path,
) -> None:
    class _UntrustedProviderError(RuntimeError):
        failure_code = "provider-secret-detail"
        retryable = False

    installation, root, event_item, _evidence_item = phase1._seed(tmp_path)
    transport = phase1._Transport()
    transport.event_error = _UntrustedProviderError("sensitive provider text")

    result = phase1._dispatcher(
        installation, root, transport, phase1._Clock()
    ).dispatch_due()[0]

    assert result.disposition == "RETRYABLE_FAILURE"
    assert result.code == "TRANSPORT_UNAVAILABLE"
    with EdgeOperationalStore(installation.paths.database_path) as store:
        assert store.fetch_one(
            "SELECT state, last_error_code FROM outbox_operations WHERE outbox_item_id = ?",
            (event_item,),
        ) == ("RETRYABLE_FAILURE", "TRANSPORT_UNAVAILABLE")


def test_tampered_finalized_artifact_materializes_bounded_failure_without_manifest(
    tmp_path: Path,
) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    root = tmp_path / "evidence"
    with store:
        finalized = _finalizer(store, state, bundle, root, _Encoder()).finalize(observation)
        assert finalized.event_id is not None
    (root / finalized.event_id / "event.mp4").write_bytes(b"tampered")

    result = LiveEvidenceSyncAdapter(
        database_path=tmp_path / "edge.db", evidence_root=root
    ).materialize_due(_scope(observation))

    assert result[0].disposition == "MATERIALIZED_FAILED"
    assert not (root / finalized.event_id).exists()
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        assert store.fetch_one(
            "SELECT state, block_code FROM live_event_evidence_finalizations"
        ) == ("BLOCKED", "ARTIFACT_INVALID")
        assert set(store.fetch_all(
            "SELECT operation_kind, state FROM outbox_operations"
        )) == {
            ("live.evidence.finalized.v1", "ACKNOWLEDGED"),
            ("event.lifecycle.v1", "PENDING"),
        }
        assert store.fetch_one("SELECT failure_code FROM live_event_evidence_failure_delivery_links") == (
            "ARTIFACT_INVALID",
        )
        assert store.fetch_one("SELECT COUNT(*) FROM operational_events") == (1,)


def test_local_cleanup_failure_cannot_erase_blocked_candidate_denominator(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, state, bundle, observation = _active_observation(tmp_path / "edge.db")
    root = tmp_path / "evidence"
    with store:
        finalized = _finalizer(store, state, bundle, root, _Encoder()).finalize(observation)
        assert finalized.event_id is not None
    (root / finalized.event_id / "event.mp4").write_bytes(b"tampered")

    def fail_cleanup(*_args: object, **_kwargs: object) -> None:
        raise OSError("synthetic cleanup failure")

    monkeypatch.setattr(
        "warehouse_vpc.edge.live_evidence_sync.remove_invalid_final_directory",
        fail_cleanup,
    )

    result = LiveEvidenceSyncAdapter(
        database_path=tmp_path / "edge.db", evidence_root=root
    ).materialize_due(_scope(observation))

    assert result[0].disposition == "MATERIALIZED_FAILED"
    assert (root / finalized.event_id / "event.mp4").exists()
    with EdgeOperationalStore(tmp_path / "edge.db") as recovered:
        assert recovered.fetch_one(
            "SELECT state, block_code FROM live_event_evidence_finalizations"
        ) == ("BLOCKED", "ARTIFACT_INVALID")
        assert recovered.fetch_one(
            "SELECT COUNT(*) FROM live_event_evidence_failure_delivery_links"
        ) == (1,)
