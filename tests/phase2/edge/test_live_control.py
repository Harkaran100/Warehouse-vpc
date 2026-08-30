"""P2-015 outbound live-control composition tests using no real source."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from tests.phase2.edge.test_live_state import _bundle as _fixture_bundle
from tests.phase2.edge.test_setup_operations import (
    _CAMERA,
    _CREDENTIAL,
    _NOW,
    _installation_scope,
    _paired_installation,
    _scope,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.live import (
    LIVE_SHADOW_SCHEMA_VERSION,
    DesiredLiveState,
    LiveShadowConfigurationBundle,
    LiveShadowConfigurationPollRequest,
    LiveShadowConfigurationPollResponse,
)
from warehouse_vpc.edge.live_control import LiveShadowControlService
from warehouse_vpc.edge.live_state import (
    LiveBlockCode,
    LiveEdgeState,
    LiveStateConflictError,
)


def _bundle(
    *,
    desired: DesiredLiveState = DesiredLiveState.SHADOW,
    version: int = 1,
    configuration_bundle_id: str | None = None,
) -> LiveShadowConfigurationBundle:
    base = _fixture_bundle(
        desired_state=desired,
        configuration_bundle_id=configuration_bundle_id,
        configuration_version=version,
    )
    semantic = base.semantic_configuration.model_copy(
        update={
            "scope": _scope(),
            "location_profile": base.semantic_configuration.location_profile.model_copy(
                update={"camera_id": _CAMERA}
            ),
            "credential": base.semantic_configuration.credential.model_copy(
                update={"credential_id": _CREDENTIAL, "credential_version": 1}
            ),
        }
    )
    confirmation = base.confirmation.model_copy(update={"semantic_digest": semantic.semantic_digest})
    content = {
        "semantic_configuration": semantic.model_dump(mode="json"),
        "semantic_digest": semantic.semantic_digest,
        "confirmation": confirmation.model_dump(mode="json"),
        "desired_state": desired.value,
        "location_profile_content": base.location_profile_content.model_dump(
            mode="json"
        ),
        "threshold_policy_content": base.threshold_policy_content.model_dump(
            mode="json"
        ),
        "compatibility": base.compatibility.model_dump(mode="json"),
    }
    return LiveShadowConfigurationBundle(
        configuration_bundle_id=base.configuration_bundle_id,
        configuration_version=version,
        content_digest=canonical_sha256(cast(JsonValue, content)),
        semantic_configuration=semantic,
        semantic_digest=semantic.semantic_digest,
        confirmation=confirmation,
        desired_state=desired,
        location_profile_content=base.location_profile_content,
        threshold_policy_content=base.threshold_policy_content,
        compatibility=base.compatibility,
    )


@dataclass
class _Credential:
    current: bool = True

    def credential_is_current_for(self, bundle: LiveShadowConfigurationBundle) -> bool:
        return self.current and bundle.semantic_configuration.scope == _scope()


@dataclass
class _Mps:
    available: bool = True

    def require_mps(self) -> None:
        if not self.available:
            raise RuntimeError("synthetic MPS admission failure")


@dataclass
class _Storage:
    ready: bool = True

    def require_live_reserve(self) -> None:
        if not self.ready:
            raise RuntimeError("synthetic low disk")


@dataclass
class _Synchronizer:
    calls: int = 0

    def synchronize_live(self, bundle: LiveShadowConfigurationBundle) -> bool:
        del bundle
        self.calls += 1
        return True


class _Transport:
    def __init__(
        self,
        bundle: LiveShadowConfigurationBundle | None,
        *,
        suppress_matching: bool = True,
    ) -> None:
        self.bundle = bundle
        self.suppress_matching = suppress_matching
        self.requests: list[ContractEnvelope[LiveShadowConfigurationPollRequest]] = []

    def poll(
        self, request: ContractEnvelope[LiveShadowConfigurationPollRequest]
    ) -> ContractEnvelope[LiveShadowConfigurationPollResponse]:
        self.requests.append(request)
        bundle = self.bundle
        if self.suppress_matching and bundle is not None and (
            request.payload.active_configuration_bundle_id == bundle.configuration_bundle_id
            and request.payload.active_configuration_content_digest == bundle.content_digest
        ):
            bundle = None
        return ContractEnvelope[LiveShadowConfigurationPollResponse].create(
            contract_name="live-shadow.configuration",
            schema_version=LIVE_SHADOW_SCHEMA_VERSION,
            operation=OperationReference(
                kind="live_shadow_configuration_delivery",
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=_installation_scope() if bundle is None else bundle.semantic_configuration.scope,
            payload=LiveShadowConfigurationPollResponse(
                request_message_id=request.message_id, bundle=bundle
            ),
            produced_at=_NOW,
        )


def _service(
    tmp_path: Path,
    transport: _Transport,
    credential: _Credential,
    mps: _Mps,
    storage: _Storage,
    synchronizer: _Synchronizer | None = None,
) -> tuple[LiveShadowControlService, LiveEdgeState]:
    installation, state = _paired_installation(tmp_path)
    return LiveShadowControlService(
        installation,
        state,
        transport,
        credential,
        mps,
        storage,
        credential_synchronizer=synchronizer,
        now=lambda: _NOW,
    ), state


def test_shadow_bundle_is_durably_acknowledged_before_monitoring_admission(tmp_path: Path) -> None:
    bundle = _bundle()
    service, state = _service(tmp_path, _Transport(bundle), _Credential(), _Mps(), _Storage())

    result = service.poll_and_apply()

    assert result.disposition == "ACKNOWLEDGED"
    assert service.monitoring_bundle(_scope()) == bundle
    snapshot = state.snapshot(_scope())
    assert snapshot is not None
    assert snapshot.acknowledged_state is DesiredLiveState.SHADOW
    assert snapshot.observed_state == "SHADOW_STARTING"
    assert state.configuration_bundle(_scope()) == bundle


def test_credential_or_storage_failure_blocks_without_monitoring(tmp_path: Path) -> None:
    bundle = _bundle()
    credential = _Credential(current=False)
    service, state = _service(tmp_path, _Transport(bundle), credential, _Mps(), _Storage())

    result = service.poll_and_apply()

    assert result.disposition == "BLOCKED"
    assert result.block_code is LiveBlockCode.CREDENTIAL_UNAVAILABLE
    assert service.monitoring_bundle(_scope()) is None
    snapshot = state.snapshot(_scope())
    assert snapshot is not None and snapshot.observed_state == "BLOCKED_CONFIGURATION"

    # A blocked bundle is deliberately not advertised as active. Once its
    # protected credential is current again, the cloud redelivers the exact
    # same immutable bundle and the edge can acknowledge it afresh.
    credential.current = True
    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"


def test_explicit_pause_is_acknowledged_but_cannot_admit_restart_recovery(tmp_path: Path) -> None:
    bundle = _bundle(desired=DesiredLiveState.PAUSED)
    service, state = _service(tmp_path, _Transport(bundle), _Credential(), _Mps(), _Storage())

    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"
    assert service.monitoring_bundle(_scope()) is None
    snapshot = state.snapshot(_scope())
    assert snapshot is not None
    assert snapshot.requested_state is DesiredLiveState.PAUSED
    assert snapshot.observed_state == "PAUSED"


def test_explicit_pause_bypasses_start_only_credential_host_and_storage_gates(
    tmp_path: Path,
) -> None:
    bundle = _bundle(desired=DesiredLiveState.PAUSED)
    service, state = _service(
        tmp_path,
        _Transport(bundle),
        _Credential(current=False),
        _Mps(available=False),
        _Storage(ready=False),
    )

    result = service.poll_and_apply()

    assert result.disposition == "ACKNOWLEDGED"
    snapshot = state.snapshot(_scope())
    assert snapshot is not None
    assert snapshot.requested_state is DesiredLiveState.PAUSED
    assert snapshot.observed_state == "PAUSED"


def test_acknowledged_bundle_reports_no_change_on_next_outbound_poll(tmp_path: Path) -> None:
    bundle = _bundle()
    transport = _Transport(bundle)
    service, _ = _service(tmp_path, transport, _Credential(), _Mps(), _Storage())

    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"
    assert service.poll_and_apply().disposition == "NO_CHANGE"
    assert transport.requests[-1].payload.active_configuration_bundle_id == bundle.configuration_bundle_id


def test_known_old_bundle_replay_is_rejected_before_credential_synchronization(
    tmp_path: Path,
) -> None:
    original = _bundle()
    replacement = _bundle(
        version=2,
        configuration_bundle_id="cfg_" + "9" * 32,
    )
    transport = _Transport(original)
    synchronizer = _Synchronizer()
    service, state = _service(
        tmp_path,
        transport,
        _Credential(),
        _Mps(),
        _Storage(),
        synchronizer,
    )
    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"
    transport.bundle = replacement
    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"
    calls_before_replay = synchronizer.calls

    transport.bundle = original
    with pytest.raises(LiveStateConflictError, match="superseded"):
        service.poll_and_apply()

    snapshot = state.snapshot(_scope())
    assert synchronizer.calls == calls_before_replay
    assert snapshot is not None
    assert snapshot.configuration_bundle_id == replacement.configuration_bundle_id
    assert snapshot.acknowledged_state is DesiredLiveState.SHADOW


def test_exact_current_bundle_redelivery_remains_idempotent(tmp_path: Path) -> None:
    bundle = _bundle()
    transport = _Transport(bundle, suppress_matching=False)
    service, state = _service(
        tmp_path,
        transport,
        _Credential(),
        _Mps(),
        _Storage(),
    )

    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"
    state.start_processing_run(_scope(), "run_" + "8" * 32)
    state.open_stream_session(_scope(), "stream_" + "7" * 32)
    before = state.snapshot(_scope())
    assert service.poll_and_apply().disposition == "ACKNOWLEDGED"

    snapshot = state.snapshot(_scope())
    assert snapshot == before
    assert state._store.fetch_one(
        "SELECT status, finished_at FROM live_processing_runs"
    ) == ("STARTED", None)
    assert state._store.fetch_one(
        "SELECT ended_at, end_reason FROM live_stream_sessions"
    ) == (None, None)
