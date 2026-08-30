"""Bounded foreground P2-028 lab workflow on the approved MPS host.

This is deliberately an operator-controlled integration runner, not the
production background service. It composes the already-reviewed pairing,
outbound control, credential, RTSP, inference, evidence, retry, and status
boundaries for one camera. The P2-013 process-local overlay remains default-off
and may be explicitly enabled only on the development host.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import signal
import stat
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from warehouse_vpc.common.config import DetectorConfig, load_detector_config
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.health import HeartbeatAccelerator
from warehouse_vpc.contracts.identity import IdentityKind, require_identity
from warehouse_vpc.contracts.live import LiveShadowConfigurationBundle
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.edge.aws_iot_transport import (
    AwsIotRequestReplyChannel,
    MqttEdgeOutboxTransport,
    MqttHeartbeatTransport,
    MqttLiveConfigurationTransport,
    MqttLiveStatusTransport,
    MqttSetupOperationTransport,
    MqttSetupSnapshotTransport,
)
from warehouse_vpc.edge.aws_mtls_transport import (
    AwsIotCredentialTransport,
    CrtIotCredentialProvider,
    SigV4AgentCredentialJsonClient,
    aws_iot_certificate_principal,
)
from warehouse_vpc.edge.credential_delivery import EdgeCredentialDeliveryService
from warehouse_vpc.edge.credential_lifecycle import EdgeCredentialLifecycleService
from warehouse_vpc.edge.credential_sync import DesiredCredentialSynchronizer
from warehouse_vpc.edge.heartbeat import (
    EdgeHeartbeatService,
    collect_local_heartbeat_facts,
)
from warehouse_vpc.edge.heartbeat_delivery import EdgeHeartbeatDeliveryService
from warehouse_vpc.edge.installation import EdgeInstallation, InstallationPairingState
from warehouse_vpc.edge.lease import EdgeLease, EdgeLeaseError
from warehouse_vpc.edge.live_control import LiveShadowControlService
from warehouse_vpc.edge.live_evaluator import (
    ConfirmedLiveShadowEvaluator,
    confirmed_live_zones,
)
from warehouse_vpc.edge.live_evidence import (
    ConfirmedLiveClipEncoder,
    LiveEvidenceFinalizer,
    LiveEvidenceObserver,
)
from warehouse_vpc.edge.live_execution import (
    ContinuousLiveShadowAdapter,
    LiveExecutionSummary,
    RuntimeMpsAdmission,
)
from warehouse_vpc.edge.live_overlay import (
    LocalDevelopmentOverlay,
    LocalDevelopmentOverlaySettings,
)
from warehouse_vpc.edge.live_source import (
    ProtectedLiveSource,
    SystemAddressResolver,
)
from warehouse_vpc.edge.live_state import LiveBlockCode, LiveEdgeState
from warehouse_vpc.edge.live_status import LiveCameraStatusReporter
from warehouse_vpc.edge.local_secrets import (
    LocalSecretPurpose,
    LocalSecretRef,
    MacOSKeychainSecretStore,
)
from warehouse_vpc.edge.outbox_sync import EdgeOutboxDispatcher
from warehouse_vpc.edge.pairing import (
    EdgeEnrollmentService,
    EnrollmentRetryableError,
    HttpsEnrollmentClient,
    PairingCompleted,
    PairingPending,
    load_pairing_receipt,
)
from warehouse_vpc.edge.recovery import DEFAULT_EDGE_STORAGE_POLICY
from warehouse_vpc.edge.rtsp_connector import (
    OpenCvRtspConnector,
    ProtectedContinuousRtspSource,
)
from warehouse_vpc.edge.runtime import (
    DEFAULT_DETECTOR_CONFIG,
    RuntimePaths,
    uninstall_runtime,
)
from warehouse_vpc.edge.setup_operations import LiveSetupOperationExecutor
from warehouse_vpc.edge.setup_snapshot import ProtectedSetupSnapshotCapture
from warehouse_vpc.edge.store import EdgeOperationalStore
from warehouse_vpc.edge.supervisor import (
    AdapterResult,
    EdgeSupervisor,
    ServiceState,
    SupervisorResult,
)
from warehouse_vpc.edge.trust_lifecycle import apply_cloud_confirmed_revocation
from warehouse_vpc.inference.yolo_tracker import YoloTracker

DEFAULT_LAB_MAX_SECONDS: Final = 3_600.0
DEFAULT_LAB_POLL_SECONDS: Final = 2.0
DEFAULT_LAB_PAIR_POLL_SECONDS: Final = 3.0
MAX_LAB_SECONDS: Final = 14_400.0
_LOCAL_OVERLAY_PUMP_SECONDS: Final = 1.0 / 30.0
_LAB_OPERATION_LOCK_NAME: Final = "p2-028-lab-operation.lock"


class LabRuntimeError(RuntimeError):
    """The lab workflow failed without exposing a source or credential detail."""


@dataclass(slots=True)
class _LabCounts:
    setup_polls: int = 0
    live_control_polls: int = 0
    live_runs_started: int = 0
    frames_inferred: int = 0
    candidates_emitted: int = 0
    evidence_finalized: int = 0
    evidence_blocked: int = 0
    evidence_deferred: int = 0
    deferred_operations: int = 0


@dataclass(slots=True)
class _LiveRun:
    bundle_id: str
    supervisor: EdgeSupervisor[LiveExecutionSummary]
    observer: LiveEvidenceObserver
    outcomes: list[SupervisorResult[LiveExecutionSummary]]
    thread: threading.Thread
    developer_overlay: LocalDevelopmentOverlay | None


class _StorageReadiness:
    def __init__(self, root: Path) -> None:
        self._root = root

    def require_live_reserve(self) -> None:
        if shutil.disk_usage(self._root).free < DEFAULT_EDGE_STORAGE_POLICY.disk_reserve_bytes:
            raise LabRuntimeError("live storage reserve is unavailable")


def lab_advertisement() -> AgentCapabilityAdvertisement:
    """Advertise only the contracts and capabilities composed by this runner."""

    versions: tuple[tuple[str, tuple[int, ...]], ...] = (
        ("credential.delivery", (1,)),
        ("credential.lifecycle", (1,)),
        ("event.lifecycle", (1,)),
        ("event.lifecycle_result", (1,)),
        ("evidence.manifest", (1,)),
        ("evidence.manifest_result", (1,)),
        ("evidence.upload_completion", (1,)),
        ("evidence.upload_completion_result", (1,)),
        ("health.heartbeat", (2, 1)),
        ("live-shadow.configuration", (1,)),
        ("live-shadow.configuration-poll", (1,)),
        ("live-shadow.setup-operation", (1,)),
        ("live-shadow.setup-poll", (1,)),
        ("live-shadow.setup-result", (1,)),
        ("live-shadow.setup-snapshot-manifest", (1,)),
        ("live-shadow.setup-snapshot-manifest-result", (1,)),
        ("live-shadow.setup-snapshot-upload-completion", (1,)),
        ("live-shadow.setup-snapshot-upload-result", (1,)),
        ("live-shadow.status", (1,)),
        ("trust.enrollment_claim", (1,)),
        ("trust.enrollment_result", (1,)),
    )
    return AgentCapabilityAdvertisement(
        agent_software_version="0.2.0",
        supported_contracts=tuple(
            AdvertisedContractSupport(
                contract_name=name,
                schema_versions=schema_versions,
            )
            for name, schema_versions in versions
        ),
        capabilities=(
            "evidence.recorded-upload",
            "live-shadow.h264-no-audio",
            "live-shadow.mps",
            "live-shadow.rtsp-tcp",
        ),
    )


def pair_lab_installation(
    *,
    root: str | Path,
    administration_endpoint: str,
    challenge: str,
) -> PairingPending | PairingCompleted:
    """Submit one no-echo enrollment challenge for the installed lab identity."""

    paths = RuntimePaths.open(root)
    installation = EdgeInstallation.inspect(paths.state_root)
    secrets = MacOSKeychainSecretStore()
    client = HttpsEnrollmentClient(administration_endpoint)
    try:
        return EdgeEnrollmentService(
            installation,
            secrets,
            client,
            lab_advertisement(),
        ).pair(challenge)
    finally:
        client.close()


def pair_lab_installation_until_confirmed(
    *,
    root: str | Path,
    administration_endpoint: str,
    challenge: str,
    poll_seconds: float = DEFAULT_LAB_PAIR_POLL_SECONDS,
    now: Callable[[], datetime] | None = None,
    sleep: Callable[[float], None] | None = None,
    on_pending: Callable[[], None] | None = None,
) -> PairingCompleted:
    """Hold one challenge in memory until web confirmation completes pairing."""

    if not 0.25 <= poll_seconds <= 30:
        raise ValueError("lab pairing poll cadence is invalid")
    current_time = now or (lambda: datetime.now(UTC))
    wait = sleep or time.sleep
    pending_coordinate: tuple[str, datetime] | None = None
    while True:
        if (
            pending_coordinate is not None
            and (pending_coordinate[1] - current_time()).total_seconds() <= 0
        ):
            raise LabRuntimeError("lab pairing confirmation expired")
        try:
            result = pair_lab_installation(
                root=root,
                administration_endpoint=administration_endpoint,
                challenge=challenge,
            )
        except EnrollmentRetryableError:
            if pending_coordinate is None:
                raise
            remaining = (pending_coordinate[1] - current_time()).total_seconds()
            if remaining <= 0:
                raise LabRuntimeError("lab pairing confirmation expired") from None
            wait(min(poll_seconds, remaining))
            continue
        if isinstance(result, PairingCompleted):
            return result
        coordinate = (result.installation_id, result.confirmation_expires_at)
        first_pending = pending_coordinate is None
        if first_pending:
            pending_coordinate = coordinate
        elif coordinate != pending_coordinate:
            raise LabRuntimeError("lab pairing confirmation coordinate changed")
        remaining = (result.confirmation_expires_at - current_time()).total_seconds()
        if remaining <= 0:
            raise LabRuntimeError("lab pairing confirmation expired")
        if first_pending and on_pending is not None:
            on_pending()
        wait(min(poll_seconds, remaining))


def run_lab(
    *,
    root: str | Path,
    credential_endpoint: str,
    credential_provider_endpoint: str,
    credential_role_alias: str,
    detector_config_path: str | Path = DEFAULT_DETECTOR_CONFIG,
    maximum_seconds: float = DEFAULT_LAB_MAX_SECONDS,
    poll_seconds: float = DEFAULT_LAB_POLL_SECONDS,
) -> dict[str, object]:
    """Own the lab-operation lock while running the one-camera bridge."""

    paths = RuntimePaths.open(root)
    try:
        with EdgeLease(paths.run_root / _LAB_OPERATION_LOCK_NAME):
            return _run_lab_owned(
                root=root,
                credential_endpoint=credential_endpoint,
                credential_provider_endpoint=credential_provider_endpoint,
                credential_role_alias=credential_role_alias,
                detector_config_path=detector_config_path,
                maximum_seconds=maximum_seconds,
                poll_seconds=poll_seconds,
            )
    except EdgeLeaseError as exc:
        raise LabRuntimeError("another P2-028 lab operation is active") from exc


def _run_lab_owned(
    *,
    root: str | Path,
    credential_endpoint: str,
    credential_provider_endpoint: str,
    credential_role_alias: str,
    detector_config_path: str | Path = DEFAULT_DETECTOR_CONFIG,
    maximum_seconds: float = DEFAULT_LAB_MAX_SECONDS,
    poll_seconds: float = DEFAULT_LAB_POLL_SECONDS,
) -> dict[str, object]:
    """Run the one-camera UI-to-edge lab bridge until pause, signal, or limit."""

    if (
        not 1 <= maximum_seconds <= MAX_LAB_SECONDS
        or not 0.25 <= poll_seconds <= 30
    ):
        raise ValueError("lab duration or poll cadence is invalid")
    mps_admission = RuntimeMpsAdmission(str(detector_config_path))
    mps_admission.require_mps()
    detector_config = load_detector_config(detector_config_path)
    paths = RuntimePaths.open(root)
    installation = EdgeInstallation.inspect(paths.state_root)
    if installation.record.pairing_state is not InstallationPairingState.PAIRED:
        raise LabRuntimeError("lab installation is not paired")
    secrets = MacOSKeychainSecretStore()
    receipt = load_pairing_receipt(installation, secrets)
    certificate = secrets.read(
        LocalSecretRef(
            installation.record.installation_id,
            LocalSecretPurpose.DEVICE_CERTIFICATE,
        )
    )
    private_key = secrets.read(
        LocalSecretRef(
            installation.record.installation_id,
            LocalSecretPurpose.DEVICE_PRIVATE_KEY,
        )
    )
    if certificate is None or private_key is None:
        raise LabRuntimeError("lab device credential is unavailable")

    evidence_root = paths.state_root / "live-evidence"
    _prepare_private_directory(evidence_root)
    channel = AwsIotRequestReplyChannel.from_mtls_credentials(
        endpoint=receipt.control_endpoint,
        installation_id=installation.record.installation_id,
        client_id=installation.record.installation_id,
        device_certificate=certificate,
        device_private_key=private_key,
    )
    channel.connect()
    stop = threading.Event()
    signal_handlers = _install_signal_handlers(stop)
    counts = _LabCounts()
    started = time.monotonic()
    active: _LiveRun | None = None
    last_control_contact: datetime | None = None
    next_lifecycle = 0.0
    next_heartbeat = 0.0
    live_recovery_required = False
    pending_live_block: LiveBlockCode | None = None
    failed_live_bundle_id: str | None = None

    try:
        certificate_principal = aws_iot_certificate_principal(certificate)
        temporary_credentials = CrtIotCredentialProvider(
            credential_provider_endpoint,
            role_alias=credential_role_alias,
            device_certificate=certificate,
            device_private_key=private_key,
            region="us-east-1",
        )
        signed_client = SigV4AgentCredentialJsonClient(
            credential_endpoint,
            certificate_principal=certificate_principal,
            credential_provider=temporary_credentials,
            region="us-east-1",
        )
        credential_transport = AwsIotCredentialTransport(signed_client)
        credential_delivery = EdgeCredentialDeliveryService(
            installation,
            credential_transport,
            secrets,
            lab_advertisement(),
        )
        credential_lifecycle = EdgeCredentialLifecycleService(
            installation,
            credential_transport,
            credential_delivery,
            secrets,
            lab_advertisement(),
        )
        credential_sync = DesiredCredentialSynchronizer(credential_delivery)
        with EdgeOperationalStore(installation.paths.database_path) as store:
            state = LiveEdgeState(store)
            state.recover_after_restart()
            protected_source = ProtectedLiveSource(
                store,
                secrets,
                SystemAddressResolver(),
                OpenCvRtspConnector(),
            )
            setup_transport = MqttSetupOperationTransport(channel)
            setup_executor = LiveSetupOperationExecutor(
                installation,
                state,
                protected_source,
                ProtectedSetupSnapshotCapture(
                    protected_source,
                    MqttSetupSnapshotTransport(channel),
                ),
                setup_transport,
                credential_synchronizer=credential_sync,
            )
            live_control = LiveShadowControlService(
                installation,
                state,
                MqttLiveConfigurationTransport(channel),
                protected_source,
                mps_admission,
                _StorageReadiness(paths.state_root),
                credential_synchronizer=credential_sync,
                advertisement=lab_advertisement(),
            )
            status = LiveCameraStatusReporter(
                installation,
                state,
                MqttLiveStatusTransport(channel),
                advertisement=lab_advertisement(),
            )
            heartbeat = EdgeHeartbeatService(installation, lab_advertisement())
            heartbeat_delivery = EdgeHeartbeatDeliveryService(
                installation, MqttHeartbeatTransport(channel)
            )
            outbox = EdgeOutboxDispatcher(
                installation,
                MqttEdgeOutboxTransport(channel),
                lab_advertisement(),
                evidence_root=evidence_root,
            )
            _emit("lab.started", {})

            while not stop.is_set() and time.monotonic() - started < maximum_seconds:
                loop_degraded = False
                if active is not None and not active.thread.is_alive():
                    succeeded, failure_block = _collect_live_run(active, counts)
                    if not succeeded:
                        live_recovery_required = True
                        pending_live_block = failure_block
                        if failure_block is not None:
                            failed_live_bundle_id = active.bundle_id
                    _close_local_development_overlay(active)
                    active = None
                try:
                    setup_executor.poll_once()
                    counts.setup_polls += 1
                    last_control_contact = datetime.now(UTC)
                except Exception:  # noqa: BLE001 - the next bounded poll retries safely.
                    counts.deferred_operations += 1
                    loop_degraded = True
                if not live_recovery_required:
                    try:
                        live_control.poll_and_apply()
                        counts.live_control_polls += 1
                        last_control_contact = datetime.now(UTC)
                    except Exception:  # noqa: BLE001 - retained state remains authoritative.
                        counts.deferred_operations += 1
                        loop_degraded = True

                scope = _single_camera_scope(installation)
                now_monotonic = time.monotonic()
                if scope is not None and now_monotonic >= next_lifecycle:
                    coordinate = _current_credential_coordinate(installation, scope)
                    if coordinate is not None:
                        try:
                            credential_lifecycle.reconcile(
                                credential_id=coordinate[0], camera_id=coordinate[1]
                            )
                        except Exception:  # noqa: BLE001 - current local revision is preserved.
                            counts.deferred_operations += 1
                            loop_degraded = True
                    next_lifecycle = now_monotonic + 10

                bundle = (
                    None if scope is None else live_control.monitoring_bundle(scope)
                )
                if active is not None and (
                    bundle is None
                    or bundle.configuration_bundle_id != active.bundle_id
                ):
                    active.supervisor.request_shutdown()
                if active is None and live_recovery_required:
                    try:
                        if pending_live_block is not None:
                            if scope is None:
                                raise LabRuntimeError("live recovery scope is unavailable")
                            if failed_live_bundle_id is None:
                                raise LabRuntimeError("live recovery configuration is unavailable")
                            blocked = _recover_failed_live_run(
                                state,
                                scope,
                                failed_live_bundle_id,
                                pending_live_block,
                            )
                            if not blocked:
                                failed_live_bundle_id = None
                        else:
                            state.recover_after_restart()
                    except Exception:  # noqa: BLE001 - never restart over an unclosed journal.
                        loop_degraded = True
                        counts.deferred_operations += 1
                    else:
                        live_recovery_required = False
                        pending_live_block = None
                if active is None and not live_recovery_required:
                    bundle = _eligible_live_restart_bundle(
                        live_control,
                        scope,
                        failed_bundle_id=failed_live_bundle_id,
                    )
                if active is None and bundle is not None and not live_recovery_required:
                    active = _start_live_run(
                        bundle=bundle,
                        state=state,
                        store=store,
                        protected_source=protected_source,
                        evidence_root=evidence_root,
                        detector_config=detector_config,
                        mps_admission=mps_admission,
                    )
                    counts.live_runs_started += 1
                    failed_live_bundle_id = None
                    _emit("lab.live_started", {})

                if scope is not None:
                    try:
                        status.publish(scope)
                    except Exception:  # noqa: BLE001 - retained report retries next loop.
                        counts.deferred_operations += 1
                        loop_degraded = True
                try:
                    outbox.dispatch_due()
                except Exception:  # noqa: BLE001 - durable outbox retains exact work.
                    counts.deferred_operations += 1
                    loop_degraded = True
                if now_monotonic >= next_heartbeat:
                    try:
                        facts = collect_local_heartbeat_facts(
                            installation,
                            process_state=(
                                "DEGRADED"
                                if loop_degraded or live_recovery_required
                                else "RUNNING"
                            ),
                            accelerator=HeartbeatAccelerator(
                                configured_device="MPS", execution_available=True
                            ),
                            last_successful_control_contact_at=last_control_contact,
                        )
                        heartbeat.publish(facts)
                        heartbeat_delivery.deliver_pending()
                    except Exception:  # noqa: BLE001 - retained heartbeat retries safely.
                        counts.deferred_operations += 1
                    next_heartbeat = now_monotonic + 10
                _wait_for_next_poll(stop, poll_seconds, active)

            if active is not None:
                active.supervisor.request_shutdown()
                active.thread.join(timeout=35)
                if active.thread.is_alive():
                    raise LabRuntimeError("live adapter did not stop before its deadline")
                _collect_live_run(active, counts)
                _close_local_development_overlay(active)
    finally:
        if active is not None and active.thread.is_alive():
            active.supervisor.request_shutdown()
            active.thread.join(timeout=35)
        if active is not None:
            _close_local_development_overlay(active)
        _restore_signal_handlers(signal_handlers)
        try:
            channel.close()
        except Exception:  # noqa: BLE001, S110 - preserve the primary lab outcome.
            pass

    result = {
        "status": "completed",
        "duration_seconds": round(time.monotonic() - started, 3),
        "setup_polls": counts.setup_polls,
        "live_control_polls": counts.live_control_polls,
        "live_runs_started": counts.live_runs_started,
        "frames_inferred": counts.frames_inferred,
        "candidates_emitted": counts.candidates_emitted,
        "evidence_finalized": counts.evidence_finalized,
        "evidence_blocked": counts.evidence_blocked,
        "evidence_deferred": counts.evidence_deferred,
        "deferred_operations": counts.deferred_operations,
    }
    _emit("lab.completed", result)
    return result


def cleanup_cloud_revoked_lab_installation(
    *,
    root: str | Path,
    expected_installation_id: str,
    confirmed_cloud_revocation: bool,
) -> None:
    """Remove one exact stopped lab runtime only after cloud revocation."""

    if not confirmed_cloud_revocation:
        raise LabRuntimeError("cloud revocation confirmation is required")
    installation_id = require_identity(
        expected_installation_id,
        IdentityKind.AGENT_INSTALLATION,
    )
    paths = RuntimePaths.open(root)
    try:
        with EdgeLease(paths.run_root / _LAB_OPERATION_LOCK_NAME):
            installation = EdgeInstallation.inspect(paths.state_root)
            if installation.record.installation_id != installation_id:
                raise LabRuntimeError("lab cleanup installation identity does not match")
            if installation.record.pairing_state not in {
                InstallationPairingState.PAIRED,
                InstallationPairingState.ROTATION_REQUIRED,
                InstallationPairingState.REVOKED,
            }:
                raise LabRuntimeError("lab cleanup requires a cloud-revoked installation")
            secrets = MacOSKeychainSecretStore()
            apply_cloud_confirmed_revocation(installation)
            installation.factory_reset(confirmed=True, secret_store=secrets)
            uninstall_runtime(paths.root, confirmed=True)
    except EdgeLeaseError as exc:
        raise LabRuntimeError("another P2-028 lab operation is active") from exc


def _start_live_run(
    *,
    bundle: LiveShadowConfigurationBundle,
    state: LiveEdgeState,
    store: EdgeOperationalStore,
    protected_source: ProtectedLiveSource,
    evidence_root: Path,
    detector_config: DetectorConfig,
    mps_admission: RuntimeMpsAdmission,
) -> _LiveRun:
    finalizer = LiveEvidenceFinalizer(
        store=store,
        state=state,
        configuration=bundle,
        evidence_root=evidence_root,
        encoder=ConfirmedLiveClipEncoder(bundle),
    )
    finalizer.recover()
    observer = LiveEvidenceObserver(finalizer)
    tracker = YoloTracker(
        weights_path=detector_config.weights_path,
        device=detector_config.device,
        confidence_floor=detector_config.confidence_floor,
        class_filter=detector_config.class_filter,
    )
    developer_overlay = _configured_local_development_overlay(bundle)
    adapter = ContinuousLiveShadowAdapter(
        state=state,
        scope=bundle.semantic_configuration.scope,
        configuration_bundle_id=bundle.configuration_bundle_id,
        expected_frame_space=bundle.semantic_configuration.frame_space,
        source=ProtectedContinuousRtspSource(protected_source, state, bundle),
        tracker=tracker,
        evaluator_factory=lambda: ConfirmedLiveShadowEvaluator(bundle),
        mps_admission=mps_admission,
        observer=observer,
        developer_overlay=developer_overlay,
    )
    supervisor = EdgeSupervisor(adapter)
    outcomes: list[SupervisorResult[LiveExecutionSummary]] = []
    thread = threading.Thread(
        target=lambda: outcomes.append(supervisor.run()),
        name="warehouse-vpc-p2-028-live",
        daemon=True,
    )
    run = _LiveRun(
        bundle.configuration_bundle_id,
        supervisor,
        observer,
        outcomes,
        thread,
        developer_overlay,
    )
    thread.start()
    return run


def _configured_local_development_overlay(
    bundle: LiveShadowConfigurationBundle,
    *,
    environ: Mapping[str, str] | None = None,
) -> LocalDevelopmentOverlay | None:
    """Construct P2-013 only for the exact host-local opt-in."""

    settings = LocalDevelopmentOverlaySettings.from_environment(environ)
    if not settings.enabled:
        return None
    return LocalDevelopmentOverlay(
        settings=settings,
        zones=confirmed_live_zones(bundle),
        present_on_calling_thread=True,
    )


def _wait_for_next_poll(
    stop: threading.Event,
    poll_seconds: float,
    active: _LiveRun | None,
) -> None:
    """Keep the macOS presenter responsive without delaying live inference."""

    deadline = time.monotonic() + poll_seconds
    while not stop.is_set():
        if active is not None and active.developer_overlay is not None:
            active.developer_overlay.present_latest()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        stop.wait(min(_LOCAL_OVERLAY_PUMP_SECONDS, remaining))


def _close_local_development_overlay(run: _LiveRun) -> None:
    if run.developer_overlay is not None:
        run.developer_overlay.close_presenter()


def _collect_live_run(
    run: _LiveRun, counts: _LabCounts
) -> tuple[bool, LiveBlockCode | None]:
    if len(run.outcomes) != 1:
        raise LabRuntimeError("live supervisor outcome is unavailable")
    outcome = run.outcomes[0]
    if outcome.state not in {ServiceState.STOPPED, ServiceState.FAILED}:
        raise LabRuntimeError("live supervisor outcome is invalid")
    adapter_result = outcome.adapter_result
    if adapter_result is not None:
        counts.frames_inferred += adapter_result.payload.frames_inferred
        counts.candidates_emitted += adapter_result.payload.candidates_emitted
    counts.evidence_finalized += sum(
        result.state.value in {"FINALIZED", "REUSED"}
        for result in run.observer.results
    )
    counts.evidence_blocked += sum(
        result.state.value == "BLOCKED" for result in run.observer.results
    )
    counts.evidence_deferred += sum(
        result.state.value == "DEFERRED" for result in run.observer.results
    )
    _emit(
        "lab.live_stopped",
        {
            "succeeded": outcome.succeeded,
            "frames_inferred": (
                0 if adapter_result is None else adapter_result.payload.frames_inferred
            ),
            "candidates_emitted": (
                0 if adapter_result is None else adapter_result.payload.candidates_emitted
            ),
            "evidence_blocked": sum(
                result.state.value == "BLOCKED" for result in run.observer.results
            ),
            "evidence_deferred": sum(
                result.state.value == "DEFERRED" for result in run.observer.results
            ),
            "failure_code": (
                None if adapter_result is None else adapter_result.failure_code
            ),
        },
    )
    failure_block = None
    if not outcome.succeeded:
        failure_block = _failed_live_block(adapter_result)
    return outcome.succeeded, failure_block


def _failed_live_block(
    adapter_result: AdapterResult[LiveExecutionSummary] | None,
) -> LiveBlockCode | None:
    """Map only bounded processing failures; an absent outcome is runtime failure."""

    if adapter_result is None:
        return LiveBlockCode.RUNTIME_UNAVAILABLE
    if adapter_result.failure_code is None:
        return None
    return {
        "inference_unavailable": LiveBlockCode.INFERENCE_UNAVAILABLE,
        "evidence_unavailable": LiveBlockCode.EVIDENCE_UNAVAILABLE,
        "runtime_unavailable": LiveBlockCode.RUNTIME_UNAVAILABLE,
    }.get(adapter_result.failure_code)


def _recover_failed_live_run(
    state: LiveEdgeState,
    scope: CameraScope,
    failed_bundle_id: str,
    failure_block: LiveBlockCode,
) -> bool:
    """Recover the journal, then CAS-block only the run's exact configuration."""

    state.recover_after_restart()
    return state.block_configuration_if_current(
        scope,
        failed_bundle_id,
        safe_block_code=failure_block,
    )


def _eligible_live_restart_bundle(
    live_control: LiveShadowControlService,
    scope: CameraScope | None,
    *,
    failed_bundle_id: str | None,
) -> LiveShadowConfigurationBundle | None:
    """Re-read authority and never restart the exact processing-failed request."""

    if scope is None:
        return None
    bundle = live_control.monitoring_bundle(scope)
    if bundle is not None and bundle.configuration_bundle_id == failed_bundle_id:
        return None
    return bundle


def _single_camera_scope(installation: EdgeInstallation) -> CameraScope | None:
    record = installation.record
    if (
        record.organization_id is None
        or record.facility_id is None
        or record.site_agent_id is None
    ):
        raise LabRuntimeError("paired lab scope is unavailable")
    with EdgeOperationalStore(installation.paths.database_path) as store:
        rows = store.fetch_all(
            """SELECT camera_id FROM cameras
               WHERE agent_installation_id = ? AND organization_id = ? AND facility_id = ?
               ORDER BY camera_id LIMIT 2""",
            (
                record.installation_id,
                record.organization_id,
                record.facility_id,
            ),
        )
    if not rows:
        return None
    if len(rows) != 1:
        raise LabRuntimeError("lab runner supports exactly one camera")
    return CameraScope(
        organization_id=record.organization_id,
        facility_id=record.facility_id,
        site_agent_id=record.site_agent_id,
        agent_installation_id=record.installation_id,
        camera_id=str(rows[0][0]),
    )


def _current_credential_coordinate(
    installation: EdgeInstallation, scope: CameraScope
) -> tuple[str, str] | None:
    with EdgeOperationalStore(installation.paths.database_path) as store:
        rows = store.fetch_all(
            """SELECT credential_id, camera_id, MAX(credential_version)
               FROM credential_metadata
               WHERE agent_installation_id = ? AND organization_id = ? AND facility_id = ?
                 AND camera_id = ? AND status = 'RECEIVED'
               GROUP BY credential_id, camera_id
               ORDER BY MAX(credential_version) DESC LIMIT 2""",
            (
                scope.agent_installation_id,
                scope.organization_id,
                scope.facility_id,
                scope.camera_id,
            ),
        )
    if not rows:
        return None
    if any(str(row[0]) != str(rows[0][0]) for row in rows):
        raise LabRuntimeError("lab camera has conflicting active credentials")
    return str(rows[0][0]), str(rows[0][1])


def _prepare_private_directory(path: Path) -> None:
    if path.exists() or path.is_symlink():
        metadata = os.lstat(path)
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise LabRuntimeError("lab evidence root is unsafe")
    else:
        os.mkdir(path, mode=0o700)
    if stat.S_IMODE(os.lstat(path).st_mode) & 0o077:
        raise LabRuntimeError("lab evidence root must be private")


def _install_signal_handlers(
    stop: threading.Event,
) -> dict[int, Any]:
    previous: dict[int, Any] = {}
    for number in (signal.SIGINT, signal.SIGTERM):
        previous[number] = signal.getsignal(number)
        signal.signal(number, lambda _number, _frame: stop.set())
    return previous


def _restore_signal_handlers(previous: dict[int, Any]) -> None:
    for number, handler in previous.items():
        signal.signal(number, handler)


def _emit(event: str, fields: dict[str, object]) -> None:
    print(json.dumps({"event": event, **fields}, sort_keys=True), flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P2-028 controlled lab bridge")
    parser.add_argument("--root", required=True, help="installed private runtime root")
    commands = parser.add_subparsers(dest="command", required=True)
    pair = commands.add_parser("pair", help="submit an enrollment challenge")
    pair.add_argument("--administration-endpoint", required=True)
    run = commands.add_parser("run", help="run the bounded one-camera lab bridge")
    run.add_argument("--credential-endpoint", required=True)
    run.add_argument("--credential-provider-endpoint", required=True)
    run.add_argument("--credential-role-alias", required=True)
    run.add_argument("--detector-config", default=str(DEFAULT_DETECTOR_CONFIG))
    run.add_argument("--maximum-seconds", type=float, default=DEFAULT_LAB_MAX_SECONDS)
    run.add_argument("--poll-seconds", type=float, default=DEFAULT_LAB_POLL_SECONDS)
    cleanup = commands.add_parser(
        "cleanup-revoked",
        help="remove one exact stopped lab installation after cloud revocation",
    )
    cleanup.add_argument("--installation-id", required=True)
    cleanup.add_argument("--confirm-cloud-revocation", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "pair":
            challenge = getpass.getpass("Enrollment challenge (hidden): ")
            try:
                pair_lab_installation_until_confirmed(
                    root=args.root,
                    administration_endpoint=args.administration_endpoint,
                    challenge=challenge,
                    on_pending=lambda: _emit("lab.pairing_pending", {}),
                )
            finally:
                challenge = ""
            _emit("lab.paired", {})
            return 0
        if args.command == "run":
            run_lab(
                root=args.root,
                credential_endpoint=args.credential_endpoint,
                credential_provider_endpoint=args.credential_provider_endpoint,
                credential_role_alias=args.credential_role_alias,
                detector_config_path=args.detector_config,
                maximum_seconds=args.maximum_seconds,
                poll_seconds=args.poll_seconds,
            )
            return 0
        if args.command == "cleanup-revoked":
            cleanup_cloud_revoked_lab_installation(
                root=args.root,
                expected_installation_id=args.installation_id,
                confirmed_cloud_revocation=args.confirm_cloud_revocation,
            )
            _emit("lab.cleaned", {})
            return 0
        raise LabRuntimeError("lab command is unsupported")
    except (LabRuntimeError, ValueError):
        print("P2-028 lab operation did not complete safely.", flush=True)
        return 1
    except Exception:  # noqa: BLE001 - never print a secret-bearing provider exception.
        print("P2-028 lab operation is unavailable.", flush=True)
        return 1


if __name__ == "__main__":  # pragma: no cover - exercised through the CLI entry point.
    raise SystemExit(main())


__all__ = [
    "DEFAULT_LAB_MAX_SECONDS",
    "DEFAULT_LAB_PAIR_POLL_SECONDS",
    "DEFAULT_LAB_POLL_SECONDS",
    "LabRuntimeError",
    "cleanup_cloud_revoked_lab_installation",
    "lab_advertisement",
    "main",
    "pair_lab_installation",
    "pair_lab_installation_until_confirmed",
    "run_lab",
]
