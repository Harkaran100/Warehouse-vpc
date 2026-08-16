"""P1-015 transactional adaptation from Phase 0 review data to edge outbox."""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from pathlib import Path

import pytest

from warehouse_vpc.edge.phase0_outbox import (
    Phase0ImportScope,
    Phase0OutboxAdaptationError,
    Phase0OutboxAdapter,
)
from warehouse_vpc.edge.store import EdgeOperationalStore, Phase0ReviewStoreSource
from warehouse_vpc.evidence import (
    DwellStatus,
    EventStatus,
    EvidenceEndReason,
    EvidenceRecord,
    EvidenceStatus,
    SourceKind,
    TerminationReason,
)
from warehouse_vpc.vpd.model import EventOutcome, ProcedureMode

_INSTALLATION_ID = "inst_" + "1" * 32
_ORGANIZATION_ID = "org_" + "2" * 32
_FACILITY_ID = "fac_" + "3" * 32
_SITE_AGENT_ID = "agent_" + "4" * 32
_CAMERA_ID = "cam_" + "5" * 32
_SOURCE_ASSET_ID = "asset_" + "6" * 64


def _scope() -> Phase0ImportScope:
    return Phase0ImportScope(
        agent_installation_id=_INSTALLATION_ID,
        organization_id=_ORGANIZATION_ID,
        facility_id=_FACILITY_ID,
        site_agent_id=_SITE_AGENT_ID,
        phase0_camera_id="legacy-camera",
        camera_id=_CAMERA_ID,
        software_version="v1-recorded",
        model_version="yolo11n",
        pipeline_version="v1",
    )


def _provision_scope(store: EdgeOperationalStore, *, paired: bool = True) -> None:
    with store.transaction() as transaction:
        transaction.execute(
            """INSERT INTO agent_installations(
                   agent_installation_id, organization_id, facility_id, site_agent_id,
                   pairing_state, schema_version, created_at, updated_at
               ) VALUES (?, ?, ?, ?, ?, 1, '2026-08-16T00:00:00Z', '2026-08-16T00:00:00Z')""",
            (
                _INSTALLATION_ID,
                _ORGANIZATION_ID if paired else None,
                _FACILITY_ID if paired else None,
                _SITE_AGENT_ID if paired else None,
                "PAIRED" if paired else "UNPAIRED",
            ),
        )
        if paired:
            transaction.execute(
                """INSERT INTO cameras(
                       camera_id, agent_installation_id, organization_id, facility_id,
                       schema_version, created_at
                   ) VALUES (?, ?, ?, ?, 1, '2026-08-16T00:00:00Z')""",
                (_CAMERA_ID, _INSTALLATION_ID, _ORGANIZATION_ID, _FACILITY_ID),
            )


def _record(root: Path, *, suffix: str = "a") -> EvidenceRecord:
    package = root / f"evt-{suffix}"
    package.mkdir(parents=True)
    clip = package / "clip.mp4"
    overlay = package / "overlay.jpg"
    profile = package / "location_profile.json"
    procedure = package / "procedure.json"
    clip.write_bytes(b"phase0 clip bytes " + suffix.encode())
    overlay.write_bytes(b"phase0 overlay bytes " + suffix.encode())
    profile.write_text('{"profile":"v1"}')
    procedure.write_text('{"procedure":"v1"}')
    return EvidenceRecord(
        event_id="evt_" + suffix * 32,
        occurrence_id="occ_" + suffix * 32,
        source_kind=SourceKind.UPLOAD,
        source_asset_id=_SOURCE_ASSET_ID,
        processing_run_id="run_" + suffix * 32,
        stream_session_id=None,
        camera_id="legacy-camera",
        procedure_id="w_saf_004",
        procedure_version=1,
        procedure_hash="a" * 64,
        location_profile_id="legacy-profile",
        location_profile_version=1,
        location_profile_hash="b" * 64,
        template_id="W-SAF-004",
        mode=ProcedureMode.SHADOW,
        outcome=EventOutcome.VIOLATED,
        track_id=7,
        zone_id="aisle",
        entity_category="person",
        rule_text="Person in restricted aisle",
        severity="safety",
        entry_timestamp_s=5.0,
        violation_timestamp_s=8.0,
        observed_through_timestamp_s=12.0,
        dwell_s=7.0,
        dwell_status=DwellStatus.EXACT,
        event_status=EventStatus.RESOLVED,
        event_status_timestamp_s=12.0,
        termination_reason=TerminationReason.OBSERVED_EXIT,
        wall_time_violation="2026-08-16T10:00:08+00:00",
        created_at="2026-08-16T10:00:12+00:00",
        updated_at="2026-08-16T10:00:12+00:00",
        evidence_status=EvidenceStatus.COMPLETE,
        evidence_end_reason=EvidenceEndReason.POLICY_COMPLETE,
        clip_start_timestamp_s=3.0,
        clip_end_timestamp_s=14.0,
        clip_path=str(clip),
        overlay_path=str(overlay),
        location_profile_snapshot_path=str(profile),
        procedure_snapshot_path=str(procedure),
    )


def _phase0_source(path: Path, records: list[EvidenceRecord]) -> Phase0ReviewStoreSource:
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """CREATE TABLE events (event_id TEXT PRIMARY KEY, record_json TEXT NOT NULL);
               CREATE TABLE event_transitions (
                   event_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                   recorded_at TEXT NOT NULL, record_json TEXT NOT NULL
               );
               CREATE TABLE review_labels (event_id TEXT NOT NULL);"""
        )
        for record in records:
            payload = json.dumps(record.to_dict(), sort_keys=True, separators=(",", ":"))
            connection.execute(
                "INSERT INTO events(event_id, record_json) VALUES (?, ?)",
                (record.event_id, payload),
            )
            connection.execute(
                """INSERT INTO event_transitions(event_id, sequence, recorded_at, record_json)
                   VALUES (?, 1, ?, ?)""",
                (record.event_id, record.updated_at, payload),
            )
        connection.commit()
    finally:
        connection.close()
    return Phase0ReviewStoreSource(path)


def _counts(store: EdgeOperationalStore) -> tuple[int, int, int, int]:
    def count(statement: str) -> int:
        row = store.fetch_one(statement)
        assert row is not None
        return int(row[0])

    return (
        count("SELECT COUNT(*) FROM processing_runs"),
        count("SELECT COUNT(*) FROM operational_events"),
        count("SELECT COUNT(*) FROM evidence_manifests"),
        count("SELECT COUNT(*) FROM outbox_operations"),
    )


def test_adaptation_creates_complete_event_evidence_and_outbox_set(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)
    source = _phase0_source(tmp_path / "phase0.db", [record])
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)

        result = adapter.adapt_source(source)

        assert result.events_created == 1
        assert result.evidence_created == 4
        assert result.outbox_created == 5
        assert _counts(store) == (1, 1, 4, 5)
        event = store.fetch_one(
            "SELECT lifecycle_status, transition_version, camera_id FROM operational_events"
        )
        assert event == ("RESOLVED", 1, _CAMERA_ID)
        paths = store.fetch_all("SELECT local_relative_path FROM evidence_manifests")
        assert {row[0] for row in paths} == {
            "evt-a/clip.mp4",
            "evt-a/overlay.jpg",
            "evt-a/location_profile.json",
            "evt-a/procedure.json",
        }
        assert store.fetch_one("SELECT COUNT(*) FROM outbox_operations WHERE state = 'PENDING'") == (5,)
        event_payload = store.fetch_one(
            """SELECT canonical_payload FROM outbox_operations
               WHERE operation_kind = 'event.lifecycle.v1'"""
        )
        assert event_payload is not None
        assert json.loads(bytes(event_payload[0]))["rule"] == {
            "entity_category": "person",
            "outcome": "VIOLATED",
            "rule_text": "Person in restricted aisle",
            "severity": "safety",
            "template_id": "W-SAF-004",
            "zone_id": "aisle",
        }
    source.close()


def test_exact_repeat_reuses_original_evidence_and_outbox_identities(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)

        first = adapter.adapt_record(record)
        identities = store.fetch_all("SELECT outbox_item_id FROM outbox_operations ORDER BY outbox_item_id")
        second = adapter.adapt_record(record)

        assert first.outbox_created == 5
        assert second.events_reused == 1
        assert second.evidence_reused == 4
        assert second.outbox_reused == 5
        assert _counts(store) == (1, 1, 4, 5)
        assert store.fetch_all("SELECT outbox_item_id FROM outbox_operations ORDER BY outbox_item_id") == identities


def test_independent_reprocessing_remains_a_distinct_event_and_outbox_set(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    first = _record(evidence_root, suffix="a")
    second = _record(evidence_root, suffix="c")
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)

        adapter.adapt_record(first)
        adapter.adapt_record(second)

        assert _counts(store) == (2, 2, 8, 10)
        source_assets = store.fetch_all("SELECT source_asset_id FROM processing_runs")
        assert source_assets == ((_SOURCE_ASSET_ID,), (_SOURCE_ASSET_ID,))


@pytest.mark.parametrize(
    "stage",
    (
        "after_processing_run",
        "after_event",
        "after_event_outbox",
        "after_evidence_overlay",
        "after_evidence_outbox_overlay",
        "after_evidence_location_profile",
        "after_evidence_outbox_location_profile",
        "after_evidence_procedure",
        "after_evidence_outbox_procedure",
        "after_evidence_clip",
        "after_evidence_outbox_clip",
    ),
)
def test_write_fault_at_every_boundary_rolls_back_the_whole_event_package(
    tmp_path: Path,
    stage: str,
) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)

    def fail_here(current: str) -> None:
        if current == stage:
            raise RuntimeError("injected write failure")

    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(
            store,
            _scope(),
            evidence_root=evidence_root,
            fault_hook=fail_here,
        )

        with pytest.raises(RuntimeError, match="injected write failure"):
            adapter.adapt_record(record)

        assert _counts(store) == (0, 0, 0, 0)


def test_lifecycle_advance_creates_only_new_required_outbox_work(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    terminal = _record(evidence_root)
    open_record = dataclasses.replace(
        terminal,
        event_status=EventStatus.OPEN,
        event_status_timestamp_s=None,
        termination_reason=None,
        evidence_status=EvidenceStatus.CAPTURING,
        evidence_end_reason=None,
        clip_start_timestamp_s=None,
        clip_end_timestamp_s=None,
        clip_path=None,
        updated_at="2026-08-16T10:00:08+00:00",
    )
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)

        first = adapter.adapt_record(open_record, transition_version=1)
        second = adapter.adapt_record(terminal, transition_version=2)

        assert first.events_created == 1
        assert first.evidence_created == 0
        assert first.outbox_created == 1
        assert second.events_advanced == 1
        assert second.evidence_created == 4
        assert second.outbox_created == 5
        assert _counts(store) == (1, 1, 4, 6)
        assert store.fetch_one("SELECT transition_version FROM operational_events") == (2,)
        assert store.fetch_one("SELECT status FROM processing_runs") == ("COMPLETED",)


def test_tampered_artifact_or_unpaired_scope_creates_no_sync_eligible_work(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)
    Path(record.clip_path or "").unlink()
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store, paired=False)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)

        with pytest.raises(Phase0OutboxAdaptationError, match="unavailable"):
            adapter.adapt_record(record)
        assert _counts(store) == (0, 0, 0, 0)

        repaired = _record(evidence_root, suffix="d")
        with pytest.raises(Phase0OutboxAdaptationError, match="not provisioned"):
            adapter.adapt_record(repaired)
        assert _counts(store) == (0, 0, 0, 0)


def test_evidence_symlink_is_rejected_without_writing_state(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)
    clip = Path(record.clip_path or "")
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"not trusted")
    clip.unlink()
    clip.symlink_to(outside)
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)

        with pytest.raises(Phase0OutboxAdaptationError, match="symlink"):
            adapter.adapt_record(record)

        assert _counts(store) == (0, 0, 0, 0)


def test_symlink_root_and_traversal_artifact_are_rejected(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)
    root_link = tmp_path / "evidence-link"
    root_link.symlink_to(evidence_root, target_is_directory=True)
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        with pytest.raises(ValueError, match="symlink"):
            Phase0OutboxAdapter(store, _scope(), evidence_root=root_link)

        outside = evidence_root.parent / "outside.mp4"
        outside.write_bytes(b"outside")
        traversal = dataclasses.replace(
            record,
            clip_path=str(evidence_root / "evt-a" / ".." / "outside.mp4"),
        )
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)
        with pytest.raises(Phase0OutboxAdaptationError, match="parent traversal"):
            adapter.adapt_record(traversal)
        assert _counts(store) == (0, 0, 0, 0)


def test_same_transition_with_changed_content_is_rejected_without_overwrite(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    record = _record(evidence_root)
    changed = dataclasses.replace(record, updated_at="2026-08-16T10:01:00+00:00")
    with EdgeOperationalStore(tmp_path / "edge.db") as store:
        _provision_scope(store)
        adapter = Phase0OutboxAdapter(store, _scope(), evidence_root=evidence_root)
        adapter.adapt_record(record)

        with pytest.raises(Phase0OutboxAdaptationError, match="transition collision"):
            adapter.adapt_record(changed)

        assert _counts(store) == (1, 1, 4, 5)
