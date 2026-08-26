from __future__ import annotations

from datetime import datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from tests.phase2.cloud.test_location_profiles import (
    CAMERA,
    CREDENTIAL,
    FAC,
    INSTALLATION,
    NOW,
    ORG,
    SNAPSHOT_OPERATION,
    SOURCE_OPERATION,
    TEST_TOKEN,
    _Authenticator,
    _completed_setup,
    _content,
    _scope,
    _session,
)
from warehouse_vpc.cloud.api import create_human_api
from warehouse_vpc.cloud.live_configurations import (
    LiveShadowConfigurationError,
    LiveShadowConfigurationService,
)
from warehouse_vpc.cloud.location_profiles import (
    CameraLocationProfileService,
    LocationProfileRecord,
)
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, RepositoryConflictError
from warehouse_vpc.cloud.schema import audit_records, metadata
from warehouse_vpc.contracts.live import (
    APPROVED_LIVE_THRESHOLD_POLICY,
    CredentialReference,
    EvidencePolicyReference,
    FrameSpace,
    LiveShadowSemanticConfiguration,
    ModelPipelineReference,
    ProcedureReference,
    ThresholdPolicyReference,
)
from warehouse_vpc.contracts.scope import CameraScope

PUBLISH_OPERATION = f"op_{'c' * 32}"
START_OPERATION = f"op_{'d' * 32}"
PAUSE_OPERATION = f"op_{'e' * 32}"

pytest_plugins = ("tests.phase2.cloud.test_location_profiles",)


def _semantic(profile: LocationProfileRecord) -> LiveShadowSemanticConfiguration:
    return LiveShadowSemanticConfiguration(
        scope=CameraScope(
            organization_id=ORG,
            facility_id=FAC,
            site_agent_id="agent_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            agent_installation_id=INSTALLATION,
            camera_id=CAMERA,
        ),
        credential=CredentialReference(credential_id=CREDENTIAL, credential_version=1),
        frame_space=FrameSpace(width=1920, height=1080),
        location_profile=profile.reference(),
        procedure=ProcedureReference(
            procedure_id="w-saf-004-shadow",
            version=1,
            content_hash="1" * 64,
        ),
        evidence_policy=EvidencePolicyReference(
            policy_id="phase2-triggered-evidence",
            version=1,
            content_hash="2" * 64,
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


def _profile(store: CloudRepositoryStore, clock: list[datetime]) -> LocationProfileRecord:
    _, source, snapshot = _completed_setup(store, clock=clock)
    return CameraLocationProfileService(store, now=lambda: clock[0]).create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=source,
        setup_snapshot_operation_id=snapshot,
        content=_content(),
    )


def test_confirmed_live_history_has_distinct_publish_start_pause_audit(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    profile = _profile(store, clock)
    service = LiveShadowConfigurationService(store, now=lambda: clock[0])
    semantic = _semantic(profile)

    preview = service.preview(session=_session(), scope=_scope(), semantic_configuration=semantic)
    assert preview.semantic_digest == semantic.semantic_digest
    assert "human review only" in preview.text
    wrong_installation_agent = semantic.model_copy(
        update={"scope": semantic.scope.model_copy(update={"site_agent_id": f"agent_{'b' * 32}"})}
    )
    with pytest.raises(LiveShadowConfigurationError, match="references are unavailable"):
        service.preview(
            session=_session(),
            scope=_scope(),
            semantic_configuration=wrong_installation_agent,
        )
    confirmed = service.confirm(session=_session(), scope=_scope(), semantic_configuration=semantic)
    assert not confirmed.duplicate
    assert service.confirm(
        session=_session(), scope=_scope(), semantic_configuration=semantic
    ).duplicate
    published = service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmed.confirmation.confirmation_operation_id,
    )
    assert published.bundle.desired_state.value == "PAUSED"
    assert service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmed.confirmation.confirmation_operation_id,
    ).duplicate
    started = service.request_start(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=START_OPERATION,
    )
    paused = service.request_pause(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PAUSE_OPERATION,
    )
    assert started.bundle.desired_state.value == "SHADOW"
    assert paused.bundle.desired_state.value == "PAUSED"
    assert [
        item.bundle.configuration_version
        for item in service.list_for_installation(
            session=_session(), scope=_scope(), agent_installation_id=INSTALLATION
        )
    ] == [3, 2, 1]

    with store.transaction(_scope()) as transaction:
        audit = transaction._execute(sa.select(audit_records.c.action)).scalars().all()
    assert {
        "live-shadow-configuration.confirm",
        "live-shadow-configuration.publish",
        "live-shadow-configuration.start",
        "live-shadow-configuration.pause",
    } <= set(audit)


def test_live_configuration_fails_closed_for_stale_profile_and_revoked_credential(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    profile = _profile(store, clock)
    service = LiveShadowConfigurationService(store, now=lambda: clock[0])
    confirmed = service.confirm(
        session=_session(), scope=_scope(), semantic_configuration=_semantic(profile)
    )
    service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmed.confirmation.confirmation_operation_id,
    )
    profiles = CameraLocationProfileService(store, now=lambda: clock[0])
    profiles.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=SOURCE_OPERATION,
        setup_snapshot_operation_id=SNAPSHOT_OPERATION,
        content=_content(zone_name="Updated dock"),
    )
    with pytest.raises(LiveShadowConfigurationError, match="profile is stale"):
        service.request_start(
            session=_session(),
            scope=_scope(),
            agent_installation_id=INSTALLATION,
            request_operation_id=START_OPERATION,
        )
    assert service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmed.confirmation.confirmation_operation_id,
    ).duplicate
    updated_profile = profiles.create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=SOURCE_OPERATION,
        setup_snapshot_operation_id=SNAPSHOT_OPERATION,
        content=_content(zone_name="Second updated dock"),
    )
    with store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.update(metadata.tables["camera_credentials"])
            .where(metadata.tables["camera_credentials"].c.credential_id == CREDENTIAL)
            .values(status="REVOKED")
        )
    with pytest.raises(LiveShadowConfigurationError, match="references are unavailable"):
        service.confirm(
            session=_session(), scope=_scope(), semantic_configuration=_semantic(updated_profile)
        )


def test_pause_remains_available_after_profile_credential_and_pairing_invalidation(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    profile = _profile(store, clock)
    service = LiveShadowConfigurationService(store, now=lambda: clock[0])
    confirmed = service.confirm(
        session=_session(), scope=_scope(), semantic_configuration=_semantic(profile)
    )
    service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmed.confirmation.confirmation_operation_id,
    )
    service.request_start(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=START_OPERATION,
    )
    CameraLocationProfileService(store, now=lambda: clock[0]).create(
        session=_session(),
        scope=_scope(),
        camera_id=CAMERA,
        source_test_operation_id=SOURCE_OPERATION,
        setup_snapshot_operation_id=SNAPSHOT_OPERATION,
        content=_content(zone_name="Replacement dock"),
    )
    with store.transaction(_scope()) as transaction:
        transaction._execute(
            sa.update(metadata.tables["camera_credentials"])
            .where(metadata.tables["camera_credentials"].c.credential_id == CREDENTIAL)
            .values(status="REVOKED")
        )
        transaction._execute(
            sa.update(metadata.tables["agent_installations"])
            .where(
                metadata.tables["agent_installations"].c.agent_installation_id
                == INSTALLATION
            )
            .values(pairing_state="REVOKED")
        )

    paused = service.request_pause(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PAUSE_OPERATION,
    )

    assert paused.bundle.desired_state.value == "PAUSED"


def test_server_rejects_browser_substitution_of_approved_live_semantics(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    profile = _profile(store, clock)
    service = LiveShadowConfigurationService(store, now=lambda: clock[0])
    semantic = _semantic(profile)
    substituted = semantic.model_copy(
        update={
            "procedure": semantic.procedure.model_copy(update={"content_hash": "f" * 64})
        }
    )

    with pytest.raises(LiveShadowConfigurationError, match="server-approved"):
        service.confirm(
            session=_session(), scope=_scope(), semantic_configuration=substituted
        )


def test_phase2_profile_confirmation_and_bundle_ledgers_reject_row_changes(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    profile = _profile(store, clock)
    service = LiveShadowConfigurationService(store, now=lambda: clock[0])
    confirmed = service.confirm(
        session=_session(), scope=_scope(), semantic_configuration=_semantic(profile)
    )
    published = service.publish(
        session=_session(),
        scope=_scope(),
        agent_installation_id=INSTALLATION,
        request_operation_id=PUBLISH_OPERATION,
        confirmation_operation_id=confirmed.confirmation.confirmation_operation_id,
    )
    attempts = (
        sa.update(metadata.tables["camera_location_profiles"])
        .where(
            metadata.tables["camera_location_profiles"].c.location_profile_id
            == profile.location_profile_id
        )
        .values(content_digest="f" * 64),
        sa.update(metadata.tables["live_shadow_configuration_confirmations"])
        .where(
            metadata.tables["live_shadow_configuration_confirmations"].c.confirmation_operation_id
            == confirmed.confirmation.confirmation_operation_id
        )
        .values(semantic_digest="f" * 64),
        sa.delete(metadata.tables["live_shadow_configuration_bundles"]).where(
            metadata.tables["live_shadow_configuration_bundles"].c.configuration_bundle_id
            == published.bundle.configuration_bundle_id
        ),
    )

    for statement in attempts:
        with pytest.raises(RepositoryConflictError), store.transaction(_scope()) as transaction:
            transaction._execute(statement)


def test_human_api_has_confirmation_then_paused_publish_and_control_only(
    store: CloudRepositoryStore,
) -> None:
    clock = [NOW]
    profile = _profile(store, clock)
    profiles = CameraLocationProfileService(store, now=lambda: clock[0])
    service = LiveShadowConfigurationService(store, now=lambda: clock[0])
    client = TestClient(
        create_human_api(
            _Authenticator(),
            location_profile_service=profiles,
            live_shadow_configuration_service=service,
        )
    )
    base = f"/api/v1/organizations/{ORG}/facilities/{FAC}"
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    semantic = _semantic(profile).model_dump(mode="json")
    preview = client.post(
        f"{base}/live-shadow/preview", headers=headers, json={"semantic_configuration": semantic}
    )
    assert preview.status_code == 200
    confirmation = client.post(
        f"{base}/live-shadow/confirmations",
        headers=headers,
        json={"semantic_configuration": semantic},
    )
    assert confirmation.status_code == 200
    configurations = f"{base}/agent-installations/{INSTALLATION}/live-shadow/configurations"
    published = client.post(
        configurations,
        headers=headers,
        json={
            "operation_id": PUBLISH_OPERATION,
            "confirmation_operation_id": confirmation.json()["confirmation_operation_id"],
        },
    )
    assert published.status_code == 200
    assert published.json()["bundle"]["desired_state"] == "PAUSED"
    control = client.post(
        f"{base}/agent-installations/{INSTALLATION}/live-shadow/control",
        headers=headers,
        json={"operation_id": START_OPERATION, "desired_state": "SHADOW"},
    )
    assert control.status_code == 200
    assert "secret" not in control.text.lower()
