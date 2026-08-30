from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tests.phase2.cloud.test_live_shadow_configurations import (
    PUBLISH_OPERATION,
    START_OPERATION,
    _profile,
    _semantic,
)
from tests.phase2.cloud.test_location_profiles import (
    AGENT,
    CAMERA,
    FAC,
    INSTALLATION,
    NOW,
    ORG,
    TEST_TOKEN,
    _Authenticator,
    _scope,
    _session,
)
from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.camera_operations import (
    CameraOperationError,
    CameraOperationProjectionService,
)
from warehouse_vpc.cloud.live_configurations import LiveShadowConfigurationService
from warehouse_vpc.cloud.repositories import CloudRepositoryStore
from warehouse_vpc.cloud.schema import (
    audit_records,
    camera_coverage_gaps,
    camera_operation_current,
    camera_operation_transitions,
)
from warehouse_vpc.contracts.live import (
    CameraObservedState,
    CameraOperationalObservation,
    ClockSafetyCondition,
    CoverageGap,
    CoverageGapReason,
    DesiredLiveState,
    LiveShadowConfigurationBundle,
)
from warehouse_vpc.contracts.scope import AgentInstallationScope

REPORT_INITIAL = f"op_{'1' * 32}"
REPORT_HEARTBEAT = f"op_{'2' * 32}"
REPORT_FAILURE = f"op_{'3' * 32}"
REPORT_STALE = f"op_{'4' * 32}"
GAP_OPERATION = f"op_{'5' * 32}"
SECOND_GAP_OPERATION = f"op_{'6' * 32}"
STREAM_SESSION = f"stream_{'a' * 32}"

pytest_plugins = ("tests.phase2.cloud.test_location_profiles",)


def _agent_scope() -> AgentInstallationScope:
    return AgentInstallationScope(
        organization_id=ORG,
        facility_id=FAC,
        site_agent_id=AGENT,
        agent_installation_id=INSTALLATION,
    )


def _started_bundle(
    store: CloudRepositoryStore, clock: list[datetime]
) -> LiveShadowConfigurationBundle:
    profile = _profile(store, clock)
    configurations = LiveShadowConfigurationService(store, now=lambda: clock[0])
    confirmation = configurations.confirm(
        session=_session(), scope=_scope(), semantic_configuration=_semantic(profile)
    )
    configurations.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmation.confirmation.confirmation_operation_id,
    )
    return configurations.request_start(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=START_OPERATION,
    ).bundle


def _observation(
    bundle: LiveShadowConfigurationBundle,
    *,
    observed_at: datetime,
    state: CameraObservedState = CameraObservedState.MONITORING,
) -> CameraOperationalObservation:
    return CameraOperationalObservation(
        scope=bundle.semantic_configuration.scope,
        configuration_bundle_id=bundle.configuration_bundle_id,
        configuration_content_digest=bundle.content_digest,
        requested_state=DesiredLiveState.SHADOW,
        acknowledged_state=DesiredLiveState.SHADOW,
        observed_state=state,
        observed_at=observed_at,
        stream_session_id=STREAM_SESSION if state is CameraObservedState.MONITORING else None,
    )


def test_operation_current_state_is_monotonic_and_records_only_material_transitions(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    bundle = _started_bundle(store, clock)
    service = CameraOperationProjectionService(store, now=lambda: clock[0])
    initial = _observation(bundle, observed_at=NOW)

    accepted = service.record_observation(
        trusted_scope=_agent_scope(), report_operation_id=REPORT_INITIAL, observation=initial
    )
    assert accepted.accepted_new and not accepted.duplicate
    assert accepted.projection.location_profile == bundle.semantic_configuration.location_profile
    assert accepted.projection.freshness == "CURRENT"
    assert service.record_observation(
        trusted_scope=_agent_scope(), report_operation_id=REPORT_INITIAL, observation=initial
    ).duplicate

    clock[0] = NOW + timedelta(minutes=1)
    heartbeat = _observation(bundle, observed_at=clock[0])
    assert service.record_observation(
        trusted_scope=_agent_scope(), report_operation_id=REPORT_HEARTBEAT, observation=heartbeat
    ).accepted_new
    older = service.record_observation(
        trusted_scope=_agent_scope(),
        report_operation_id=REPORT_STALE,
        observation=_observation(bundle, observed_at=NOW + timedelta(seconds=30)),
    )
    assert not older.accepted_new and not older.duplicate
    assert older.projection.observation.observed_at == heartbeat.observed_at

    clock[0] = NOW + timedelta(minutes=2)
    failure = _observation(
        bundle,
        observed_at=clock[0],
        state=CameraObservedState.SOURCE_UNAVAILABLE,
    )
    assert service.record_observation(
        trusted_scope=_agent_scope(), report_operation_id=REPORT_FAILURE, observation=failure
    ).accepted_new

    with store.transaction(_scope()) as transaction:
        current = transaction._execute(sa.select(camera_operation_current)).mappings().one()
        transitions = transaction._execute(
            sa.select(camera_operation_transitions.c.observed_state).order_by(
                camera_operation_transitions.c.occurred_at
            )
        ).scalars().all()
    assert current["last_observed_at"] == failure.observed_at
    assert transitions == ["MONITORING", "SOURCE_UNAVAILABLE"]


def test_operation_freshness_is_server_derived_and_audited_for_scoped_reads(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    bundle = _started_bundle(store, clock)
    service = CameraOperationProjectionService(store, now=lambda: clock[0])
    service.record_observation(
        trusted_scope=_agent_scope(),
        report_operation_id=REPORT_INITIAL,
        observation=_observation(bundle, observed_at=NOW),
    )

    clock[0] = NOW + timedelta(minutes=2)
    assert (
        service.get(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
        ).freshness
        == "STALE"
    )
    clock[0] = NOW + timedelta(minutes=5)
    assert (
        service.get(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
        ).freshness
        == "OFFLINE"
    )
    with store.transaction(_scope()) as transaction:
        actions = transaction._execute(sa.select(audit_records.c.action)).scalars().all()
    assert "camera-operation.read" in actions


def test_processing_failure_observation_is_persisted_as_exact_bounded_state(
    store: CloudRepositoryStore,
) -> None:
    bundle = _started_bundle(store, [NOW])
    service = CameraOperationProjectionService(store, now=lambda: NOW)
    failure = _observation(
        bundle,
        observed_at=NOW,
        state=CameraObservedState.EVIDENCE_UNAVAILABLE,
    ).model_copy(update={"acknowledged_state": None})

    service.record_observation(
        trusted_scope=_agent_scope(),
        report_operation_id=REPORT_FAILURE,
        observation=failure,
    )

    projection = service.get(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        camera_id=CAMERA,
    )
    assert projection.observation.observed_state is CameraObservedState.EVIDENCE_UNAVAILABLE
    assert projection.observation.acknowledged_state is None


def test_operation_reports_fail_closed_before_any_projection_write(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    bundle = _started_bundle(store, clock)
    service = CameraOperationProjectionService(store, now=lambda: clock[0])
    observation = _observation(bundle, observed_at=NOW)

    with pytest.raises(CameraOperationError, match="scope is unavailable"):
        service.record_observation(
            trusted_scope=_agent_scope(),
            report_operation_id=REPORT_INITIAL,
            observation=observation.model_copy(
                update={
                    "scope": observation.scope.model_copy(
                        update={"site_agent_id": f"agent_{'b' * 32}"}
                    )
                }
            ),
        )
    with pytest.raises(CameraOperationError, match="configuration is unavailable"):
        service.record_observation(
            trusted_scope=_agent_scope(),
            report_operation_id=REPORT_INITIAL,
            observation=observation.model_copy(
                update={"configuration_content_digest": "f" * 64}
            ),
        )
    with store.transaction(_scope()) as transaction:
        assert transaction._execute(sa.select(camera_operation_current)).mappings().all() == []
        assert transaction._execute(sa.select(camera_operation_transitions)).mappings().all() == []


def test_coverage_gaps_are_explicit_idempotent_and_cannot_overlap(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    bundle = _started_bundle(store, clock)
    service = CameraOperationProjectionService(store, now=lambda: clock[0])
    service.record_observation(
        trusted_scope=_agent_scope(),
        report_operation_id=REPORT_INITIAL,
        observation=_observation(bundle, observed_at=NOW),
    )
    open_gap = CoverageGap(
        scope=bundle.semantic_configuration.scope,
        prior_stream_session_id=STREAM_SESSION,
        started_at=NOW + timedelta(minutes=1),
        reason=CoverageGapReason.SOURCE_UNAVAILABLE,
    )
    opened = service.record_coverage_gap(
        trusted_scope=_agent_scope(), gap_operation_id=GAP_OPERATION, gap=open_gap
    )
    assert not opened.duplicate
    assert service.record_coverage_gap(
        trusted_scope=_agent_scope(), gap_operation_id=GAP_OPERATION, gap=open_gap
    ).duplicate
    with pytest.raises(CameraOperationError, match="already open"):
        service.record_coverage_gap(
            trusted_scope=_agent_scope(),
            gap_operation_id=SECOND_GAP_OPERATION,
            gap=open_gap.model_copy(update={"started_at": NOW + timedelta(minutes=2)}),
        )
    closed_gap = open_gap.model_copy(update={"ended_at": NOW + timedelta(minutes=3)})
    closed = service.record_coverage_gap(
        trusted_scope=_agent_scope(), gap_operation_id=GAP_OPERATION, gap=closed_gap
    )
    assert closed.gap.ended_at == closed_gap.ended_at

    with store.transaction(_scope()) as transaction:
        rows = transaction._execute(sa.select(camera_coverage_gaps)).mappings().all()
    assert len(rows) == 1
    assert rows[0]["reason"] == "SOURCE_UNAVAILABLE"


def test_human_api_exposes_only_scoped_secret_free_operation_reads(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    bundle = _started_bundle(store, clock)
    service = CameraOperationProjectionService(store, now=lambda: clock[0])
    service.record_observation(
        trusted_scope=_agent_scope(),
        report_operation_id=REPORT_INITIAL,
        observation=_observation(bundle, observed_at=NOW),
        clock_safety=ClockSafetyCondition.UNTRUSTED,
    )
    gap = CoverageGap(
        scope=bundle.semantic_configuration.scope,
        started_at=NOW,
        reason=CoverageGapReason.AGENT_OFFLINE,
    )
    service.record_coverage_gap(
        trusted_scope=_agent_scope(), gap_operation_id=GAP_OPERATION, gap=gap
    )

    app = create_human_api(_Authenticator(), camera_operation_service=service)
    client = TestClient(app)
    base = (
        f"/api/v1/organizations/{ORG}/facilities/{FAC}/agent-installations/"
        f"{INSTALLATION}/cameras/{CAMERA}"
    )
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    operation = client.get(f"{base}/operation", headers=headers)
    gaps = client.get(f"{base}/coverage-gaps", headers=headers)
    assert operation.status_code == 200
    assert gaps.status_code == 200
    assert operation.json()["freshness"] == "CURRENT"
    assert operation.json()["clock_safety"] == "UNTRUSTED"
    assert gaps.json()[0]["gap"]["reason"] == "AGENT_OFFLINE"
    response_text = operation.text.lower() + gaps.text.lower()
    assert "rtsp" not in response_text
    assert "secret" not in response_text
    assert "credential" not in response_text
    camera_routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and "/cameras/{camera_id}/" in route.path
        and ("operation" in route.path or "coverage-gaps" in route.path)
    ]
    assert {
        method for route in camera_routes for method in (route.methods or set())
    } == {"GET"}
