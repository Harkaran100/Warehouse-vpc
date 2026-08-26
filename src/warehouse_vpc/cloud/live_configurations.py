"""P2-007 confirmed immutable live-shadow configuration publication."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.repositories import (
    CloudRepositoryStore,
    CloudRepositoryTransaction,
    RepositoryNotFoundError,
)
from warehouse_vpc.cloud.schema import (
    agent_installations,
    camera_credentials,
    camera_location_profiles,
    cameras,
    live_shadow_configuration_bundles,
    live_shadow_configuration_confirmations,
    live_shadow_configuration_current_selections,
)
from warehouse_vpc.contracts.canonical import JsonValue, canonical_sha256
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.live import (
    APPROVED_LIVE_THRESHOLD_POLICY,
    DesiredLiveState,
    ExecutableLocationProfileContent,
    LiveShadowCompatibility,
    LiveShadowConfigurationBundle,
    LiveShadowSemanticConfiguration,
    ProcedureConfirmationReference,
)
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime


class LiveShadowConfigurationError(RuntimeError):
    """A safe live-shadow configuration validation or publication failure."""


# Phase 2 has exactly one approved live semantic set.  These values are owned
# and enforced by the server; the browser merely submits a candidate document.
_APPROVED_PROCEDURE = ("w-saf-004-shadow", 1, "1" * 64)
_APPROVED_EVIDENCE_POLICY = ("phase2-triggered-evidence", 1, "2" * 64)
_APPROVED_MODEL_PIPELINE = (
    "yolo-base",
    "11.0.0",
    "warehouse-shadow",
    "1.0.0",
)
_APPROVED_THRESHOLD_POLICY = (
    "person-presence-threshold",
    1,
    APPROVED_LIVE_THRESHOLD_POLICY.content_hash,
)


@dataclass(frozen=True, slots=True)
class LiveShadowPreview:
    semantic_digest: str
    text: str


@dataclass(frozen=True, slots=True)
class ConfirmedLiveShadowConfiguration:
    confirmation: ProcedureConfirmationReference
    semantic_configuration: LiveShadowSemanticConfiguration
    preview_text: str
    duplicate: bool


@dataclass(frozen=True, slots=True)
class PublishedLiveShadowConfiguration:
    bundle: LiveShadowConfigurationBundle
    published_at: datetime
    duplicate: bool


def _confirmation_record(
    row: sa.RowMapping, *, duplicate: bool
) -> ConfirmedLiveShadowConfiguration:
    try:
        semantic = LiveShadowSemanticConfiguration.model_validate(row["semantic_document"])
    except ValueError as exc:
        raise LiveShadowConfigurationError("live configuration confirmation is invalid") from exc
    digest = str(row["semantic_digest"])
    if semantic.semantic_digest != digest:
        raise LiveShadowConfigurationError("live configuration confirmation is invalid")
    return ConfirmedLiveShadowConfiguration(
        confirmation=ProcedureConfirmationReference(
            confirmation_operation_id=str(row["confirmation_operation_id"]),
            semantic_digest=digest,
            confirmed_at=require_utc_datetime(row["confirmed_at"]),
        ),
        semantic_configuration=semantic,
        preview_text=str(row["preview_text"]),
        duplicate=duplicate,
    )


def _bundle_record(row: sa.RowMapping, *, duplicate: bool) -> PublishedLiveShadowConfiguration:
    try:
        bundle = LiveShadowConfigurationBundle.model_validate(row["bundle_document"])
    except ValueError as exc:
        raise LiveShadowConfigurationError("live configuration bundle is invalid") from exc
    if (
        bundle.content_digest != row["content_digest"]
        or bundle.semantic_digest != row["semantic_digest"]
        or canonical_sha256(bundle.model_dump(mode="json")) != row["bundle_digest"]
    ):
        raise LiveShadowConfigurationError("live configuration bundle is invalid")
    return PublishedLiveShadowConfiguration(
        bundle=bundle,
        published_at=require_utc_datetime(row["published_at"]),
        duplicate=duplicate,
    )


class LiveShadowConfigurationService:
    """Confirmation-gated, append-only live desired-state history.

    This service intentionally does not write Phase 1 ``configuration_bundles``:
    P1's only representation is ``NON_LIVE`` and its polling route must retain
    that meaning. P2-015 will deliver these live bundles over its own
    authenticated compatibility path.
    """

    def __init__(
        self, store: CloudRepositoryStore, *, now: Callable[[], datetime] | None = None
    ) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def preview(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        semantic_configuration: LiveShadowSemanticConfiguration,
    ) -> LiveShadowPreview:
        self._require_semantic(semantic_configuration, scope)

        def mutation(transaction: CloudRepositoryTransaction) -> LiveShadowPreview:
            profile = self._validate_semantic(transaction, scope, semantic_configuration)
            return LiveShadowPreview(
                semantic_digest=semantic_configuration.semantic_digest,
                text=self._render_preview(profile),
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_SHADOW_CONFIGURATION_PREVIEW,
            target=AuditTarget("camera", semantic_configuration.scope.camera_id),
            payload=AuditPayload.create({"camera_id": semantic_configuration.scope.camera_id}),
            mutation=mutation,
        )

    def confirm(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        semantic_configuration: LiveShadowSemanticConfiguration,
    ) -> ConfirmedLiveShadowConfiguration:
        self._require_semantic(semantic_configuration, scope)
        confirmed_at = self._aware_now()
        semantic_digest = semantic_configuration.semantic_digest

        def mutation(transaction: CloudRepositoryTransaction) -> ConfirmedLiveShadowConfiguration:
            profile = self._validate_semantic(transaction, scope, semantic_configuration)
            existing = (
                transaction._execute(
                    sa.select(live_shadow_configuration_confirmations)
                    .where(
                        live_shadow_configuration_confirmations.c.agent_installation_id
                        == semantic_configuration.scope.agent_installation_id,
                        live_shadow_configuration_confirmations.c.camera_id
                        == semantic_configuration.scope.camera_id,
                        live_shadow_configuration_confirmations.c.semantic_digest
                        == semantic_digest,
                    )
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                return _confirmation_record(existing, duplicate=True)
            preview = self._render_preview(profile)
            row = (
                transaction._execute(
                    sa.insert(live_shadow_configuration_confirmations)
                    .values(
                        confirmation_operation_id=new_identity(IdentityKind.OPERATION),
                        organization_id=scope.organization_id,
                        facility_id=scope.facility_id,
                        site_agent_id=semantic_configuration.scope.site_agent_id,
                        agent_installation_id=semantic_configuration.scope.agent_installation_id,
                        camera_id=semantic_configuration.scope.camera_id,
                        semantic_digest=semantic_digest,
                        semantic_document=semantic_configuration.model_dump(mode="json"),
                        preview_text=preview,
                        confirmed_by_user_id=require_identity(session.user_id, IdentityKind.USER),
                        confirmed_at=confirmed_at,
                        created_at=confirmed_at,
                    )
                    .returning(live_shadow_configuration_confirmations)
                )
                .mappings()
                .one()
            )
            return _confirmation_record(row, duplicate=False)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_SHADOW_CONFIGURATION_CONFIRM,
            target=AuditTarget("camera", semantic_configuration.scope.camera_id),
            payload=AuditPayload.create({"camera_id": semantic_configuration.scope.camera_id}),
            mutation=mutation,
        )

    def publish(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        request_operation_id: str,
        confirmation_operation_id: str,
    ) -> PublishedLiveShadowConfiguration:
        """Publish confirmed semantics in PAUSED state; start remains separate."""

        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        request = require_identity(request_operation_id, IdentityKind.OPERATION)
        confirmation = require_identity(confirmation_operation_id, IdentityKind.OPERATION)
        return self._publish_from_confirmation(
            session=session,
            scope=scope,
            installation_id=installation,
            request_operation_id=request,
            confirmation_operation_id=confirmation,
            desired_state=DesiredLiveState.PAUSED,
            request_kind="PUBLISH",
            action=HumanAction.LIVE_SHADOW_CONFIGURATION_PUBLISH,
        )

    def request_start(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        request_operation_id: str,
    ) -> PublishedLiveShadowConfiguration:
        return self._request_control(
            session=session,
            scope=scope,
            agent_installation_id=agent_installation_id,
            request_operation_id=request_operation_id,
            desired_state=DesiredLiveState.SHADOW,
            request_kind="START",
            action=HumanAction.LIVE_SHADOW_CONFIGURATION_START,
        )

    def request_pause(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        request_operation_id: str,
    ) -> PublishedLiveShadowConfiguration:
        return self._request_control(
            session=session,
            scope=scope,
            agent_installation_id=agent_installation_id,
            request_operation_id=request_operation_id,
            desired_state=DesiredLiveState.PAUSED,
            request_kind="PAUSE",
            action=HumanAction.LIVE_SHADOW_CONFIGURATION_PAUSE,
        )

    def list_for_installation(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        limit: int = 100,
    ) -> tuple[PublishedLiveShadowConfiguration, ...]:
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        if type(limit) is not int or not 1 <= limit <= 200:
            raise LiveShadowConfigurationError("live configuration list limit is invalid")

        def mutation(
            transaction: CloudRepositoryTransaction,
        ) -> tuple[PublishedLiveShadowConfiguration, ...]:
            self._installation_row(transaction, scope, installation)
            rows = transaction._execute(
                sa.select(live_shadow_configuration_bundles)
                .where(
                    live_shadow_configuration_bundles.c.organization_id == scope.organization_id,
                    live_shadow_configuration_bundles.c.facility_id == scope.facility_id,
                    live_shadow_configuration_bundles.c.agent_installation_id == installation,
                )
                .order_by(live_shadow_configuration_bundles.c.configuration_version.desc())
                .limit(limit)
            ).mappings()
            return tuple(_bundle_record(row, duplicate=False) for row in rows)

        return self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.LIVE_SHADOW_CONFIGURATION_READ,
            target=AuditTarget("agent-installation", installation),
            payload=AuditPayload.create({"agent_installation_id": installation}),
            mutation=mutation,
        )

    def _request_control(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        request_operation_id: str,
        desired_state: DesiredLiveState,
        request_kind: str,
        action: HumanAction,
    ) -> PublishedLiveShadowConfiguration:
        installation = require_identity(agent_installation_id, IdentityKind.AGENT_INSTALLATION)
        request = require_identity(request_operation_id, IdentityKind.OPERATION)

        def mutation(transaction: CloudRepositoryTransaction) -> PublishedLiveShadowConfiguration:
            require_paired = desired_state is DesiredLiveState.SHADOW
            self._installation_row(
                transaction,
                scope,
                installation,
                lock=True,
                require_paired=require_paired,
            )
            existing = self._existing_request(
                transaction,
                installation_id=installation,
                request_operation_id=request,
                request_kind=request_kind,
                desired_state=desired_state,
            )
            if existing is not None:
                return existing
            selected = self._selected_bundle_row(transaction, scope, installation)
            bundle = _bundle_record(selected, duplicate=False).bundle
            location_profile_content = bundle.location_profile_content
            if desired_state is DesiredLiveState.SHADOW:
                location_profile_content = self._validate_semantic(
                    transaction, scope, bundle.semantic_configuration
                )
                self._confirmation_row(
                    transaction,
                    scope,
                    installation,
                    bundle.semantic_configuration.scope.camera_id,
                    bundle.confirmation.confirmation_operation_id,
                    bundle.semantic_digest,
                )
            return self._write_bundle(
                transaction,
                session=session,
                scope=scope,
                semantic=bundle.semantic_configuration,
                location_profile_content=location_profile_content,
                confirmation=bundle.confirmation,
                request_operation_id=request,
                request_kind=request_kind,
                desired_state=desired_state,
                require_paired=require_paired,
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=action,
            target=AuditTarget("agent-installation", installation),
            payload=AuditPayload.create({"agent_installation_id": installation}),
            mutation=mutation,
        )

    def _publish_from_confirmation(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        installation_id: str,
        request_operation_id: str,
        confirmation_operation_id: str,
        desired_state: DesiredLiveState,
        request_kind: str,
        action: HumanAction,
    ) -> PublishedLiveShadowConfiguration:
        def mutation(transaction: CloudRepositoryTransaction) -> PublishedLiveShadowConfiguration:
            self._installation_row(transaction, scope, installation_id, lock=True)
            existing = self._existing_request(
                transaction,
                installation_id=installation_id,
                request_operation_id=request_operation_id,
                request_kind=request_kind,
                desired_state=desired_state,
                confirmation_operation_id=confirmation_operation_id,
            )
            if existing is not None:
                return existing
            confirmation = self._confirmation_row(
                transaction,
                scope,
                installation_id,
                camera_id=None,
                confirmation_operation_id=confirmation_operation_id,
                semantic_digest=None,
            )
            semantic = confirmation.semantic_configuration
            location_profile_content = self._validate_semantic(
                transaction, scope, semantic
            )
            return self._write_bundle(
                transaction,
                session=session,
                scope=scope,
                semantic=semantic,
                location_profile_content=location_profile_content,
                confirmation=confirmation.confirmation,
                request_operation_id=request_operation_id,
                request_kind=request_kind,
                desired_state=desired_state,
            )

        return self._executor.execute(
            session=session,
            scope=scope,
            action=action,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}),
            mutation=mutation,
        )

    def _write_bundle(
        self,
        transaction: CloudRepositoryTransaction,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        semantic: LiveShadowSemanticConfiguration,
        location_profile_content: ExecutableLocationProfileContent,
        confirmation: ProcedureConfirmationReference,
        request_operation_id: str,
        request_kind: str,
        desired_state: DesiredLiveState,
        require_paired: bool = True,
    ) -> PublishedLiveShadowConfiguration:
        installation = semantic.scope.agent_installation_id
        self._installation_row(
            transaction,
            scope,
            installation,
            lock=True,
            require_paired=require_paired,
        )
        request_document: dict[str, str] = {
            "request_kind": request_kind,
            "confirmation_operation_id": confirmation.confirmation_operation_id,
            "desired_state": desired_state.value,
        }
        request_digest = canonical_sha256(cast(JsonValue, request_document))
        existing = (
            transaction._execute(
                sa.select(live_shadow_configuration_bundles)
                .where(
                    live_shadow_configuration_bundles.c.agent_installation_id == installation,
                    live_shadow_configuration_bundles.c.request_operation_id
                    == request_operation_id,
                )
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if existing is not None:
            if str(existing["request_digest"]) != request_digest:
                raise LiveShadowConfigurationError("live configuration request conflicts")
            return _bundle_record(existing, duplicate=True)
        version = (
            int(
                transaction._execute(
                    sa.select(
                        sa.func.coalesce(
                            sa.func.max(live_shadow_configuration_bundles.c.configuration_version),
                            0,
                        )
                    ).where(
                        live_shadow_configuration_bundles.c.agent_installation_id == installation
                    )
                ).scalar_one()
            )
            + 1
        )
        compatibility = LiveShadowCompatibility()
        content_digest = canonical_sha256(
            cast(
                JsonValue,
                {
                    "semantic_configuration": semantic.model_dump(mode="json"),
                    "semantic_digest": semantic.semantic_digest,
                    "confirmation": confirmation.model_dump(mode="json"),
                    "desired_state": desired_state.value,
                    "location_profile_content": location_profile_content.model_dump(
                        mode="json"
                    ),
                    "threshold_policy_content": APPROVED_LIVE_THRESHOLD_POLICY.model_dump(
                        mode="json"
                    ),
                    "compatibility": compatibility.model_dump(mode="json"),
                },
            )
        )
        bundle = LiveShadowConfigurationBundle(
            configuration_bundle_id=new_identity(IdentityKind.CONFIGURATION_BUNDLE),
            configuration_version=version,
            content_digest=content_digest,
            semantic_configuration=semantic,
            semantic_digest=semantic.semantic_digest,
            confirmation=confirmation,
            desired_state=desired_state,
            location_profile_content=location_profile_content,
            threshold_policy_content=APPROVED_LIVE_THRESHOLD_POLICY,
            compatibility=compatibility,
        )
        now = self._aware_now()
        row = (
            transaction._execute(
                sa.insert(live_shadow_configuration_bundles)
                .values(
                    configuration_bundle_id=bundle.configuration_bundle_id,
                    request_operation_id=request_operation_id,
                    request_kind=request_kind,
                    request_digest=request_digest,
                    organization_id=scope.organization_id,
                    facility_id=scope.facility_id,
                    site_agent_id=semantic.scope.site_agent_id,
                    agent_installation_id=installation,
                    camera_id=semantic.scope.camera_id,
                    configuration_version=version,
                    desired_state=desired_state.value,
                    semantic_digest=bundle.semantic_digest,
                    confirmation_operation_id=confirmation.confirmation_operation_id,
                    content_digest=bundle.content_digest,
                    bundle_digest=canonical_sha256(bundle.model_dump(mode="json")),
                    bundle_document=bundle.model_dump(mode="json"),
                    published_by_user_id=require_identity(session.user_id, IdentityKind.USER),
                    published_at=now,
                    created_at=now,
                )
                .returning(live_shadow_configuration_bundles)
            )
            .mappings()
            .one()
        )
        self._select_bundle(transaction, bundle, selected_at=now, reason=request_kind)
        return _bundle_record(row, duplicate=False)

    @staticmethod
    def _select_bundle(
        transaction: CloudRepositoryTransaction,
        bundle: LiveShadowConfigurationBundle,
        *,
        selected_at: datetime,
        reason: str,
    ) -> None:
        installation = bundle.semantic_configuration.scope.agent_installation_id
        current = transaction._execute(
            sa.select(
                live_shadow_configuration_current_selections.c.selected_configuration_bundle_id
            )
            .where(
                live_shadow_configuration_current_selections.c.agent_installation_id == installation
            )
            .with_for_update()
        ).one_or_none()
        values = {
            "organization_id": bundle.semantic_configuration.scope.organization_id,
            "facility_id": bundle.semantic_configuration.scope.facility_id,
            "site_agent_id": bundle.semantic_configuration.scope.site_agent_id,
            "selected_configuration_bundle_id": bundle.configuration_bundle_id,
            "previous_configuration_bundle_id": None if current is None else str(current[0]),
            "selected_at": selected_at,
            "selection_reason": reason,
            "updated_at": selected_at,
        }
        if current is None:
            transaction._execute(
                sa.insert(live_shadow_configuration_current_selections).values(
                    agent_installation_id=installation, created_at=selected_at, **values
                )
            )
        else:
            transaction._execute(
                sa.update(live_shadow_configuration_current_selections)
                .where(
                    live_shadow_configuration_current_selections.c.agent_installation_id
                    == installation
                )
                .values(**values)
            )

    def _validate_semantic(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        semantic: LiveShadowSemanticConfiguration,
    ) -> ExecutableLocationProfileContent:
        self._require_semantic(semantic, scope)
        self._require_approved_semantics(semantic)
        installation = self._installation_row(
            transaction, scope, semantic.scope.agent_installation_id, lock=True
        )
        if str(installation["site_agent_id"]) != semantic.scope.site_agent_id:
            raise LiveShadowConfigurationError("live configuration references are unavailable")
        camera_exists = transaction._execute(
            sa.select(cameras.c.camera_id).where(
                cameras.c.organization_id == scope.organization_id,
                cameras.c.facility_id == scope.facility_id,
                cameras.c.camera_id == semantic.scope.camera_id,
            )
        ).scalar_one_or_none()
        if camera_exists is None:
            raise LiveShadowConfigurationError("live configuration references are unavailable")
        credential = transaction._execute(
            sa.select(camera_credentials.c.credential_id).where(
                camera_credentials.c.organization_id == scope.organization_id,
                camera_credentials.c.facility_id == scope.facility_id,
                camera_credentials.c.camera_id == semantic.scope.camera_id,
                camera_credentials.c.credential_id == semantic.credential.credential_id,
                camera_credentials.c.credential_version == semantic.credential.credential_version,
                camera_credentials.c.status == "ACTIVE",
            )
        ).scalar_one_or_none()
        if credential is None:
            raise LiveShadowConfigurationError("live configuration references are unavailable")
        profile = (
            transaction._execute(
                sa.select(camera_location_profiles).where(
                    camera_location_profiles.c.organization_id == scope.organization_id,
                    camera_location_profiles.c.facility_id == scope.facility_id,
                    camera_location_profiles.c.camera_id == semantic.scope.camera_id,
                    camera_location_profiles.c.location_profile_id
                    == semantic.location_profile.location_profile_id,
                    camera_location_profiles.c.version == semantic.location_profile.version,
                )
            )
            .mappings()
            .one_or_none()
        )
        if profile is None or (
            str(profile["content_digest"]) != semantic.location_profile.content_hash
            or int(profile["frame_width"]) != semantic.frame_space.width
            or int(profile["frame_height"]) != semantic.frame_space.height
        ):
            raise LiveShadowConfigurationError("live configuration references are unavailable")
        latest_version = transaction._execute(
            sa.select(sa.func.max(camera_location_profiles.c.version)).where(
                camera_location_profiles.c.organization_id == scope.organization_id,
                camera_location_profiles.c.facility_id == scope.facility_id,
                camera_location_profiles.c.camera_id == semantic.scope.camera_id,
            )
        ).scalar_one()
        if int(latest_version) != semantic.location_profile.version:
            raise LiveShadowConfigurationError("live configuration profile is stale")
        try:
            document = profile["profile_document"]
            content = ExecutableLocationProfileContent.model_validate(document)
        except (TypeError, ValueError) as exc:
            raise LiveShadowConfigurationError(
                "live configuration references are unavailable"
            ) from exc
        if content.content_hash != semantic.location_profile.content_hash:
            raise LiveShadowConfigurationError(
                "live configuration references are unavailable"
            )
        return content

    @staticmethod
    def _require_approved_semantics(semantic: LiveShadowSemanticConfiguration) -> None:
        procedure = semantic.procedure
        evidence = semantic.evidence_policy
        model = semantic.model_pipeline
        threshold = semantic.threshold_policy
        if (
            (procedure.procedure_id, procedure.version, procedure.content_hash)
            != _APPROVED_PROCEDURE
            or (evidence.policy_id, evidence.version, evidence.content_hash)
            != _APPROVED_EVIDENCE_POLICY
            or (
                model.model_id,
                model.model_version,
                model.pipeline_id,
                model.pipeline_version,
            )
            != _APPROVED_MODEL_PIPELINE
            or (threshold.policy_id, threshold.version, threshold.content_hash)
            != _APPROVED_THRESHOLD_POLICY
        ):
            raise LiveShadowConfigurationError(
                "live configuration semantics are not server-approved"
            )

    @staticmethod
    def _require_semantic(
        semantic: LiveShadowSemanticConfiguration,
        scope: FacilityScope,
    ) -> None:
        if type(semantic) is not LiveShadowSemanticConfiguration:
            raise TypeError("semantic_configuration must be a LiveShadowSemanticConfiguration")
        if (
            semantic.scope.organization_id != scope.organization_id
            or semantic.scope.facility_id != scope.facility_id
        ):
            raise LiveShadowConfigurationError("live configuration scope is invalid")

    @staticmethod
    def _render_preview(profile: ExecutableLocationProfileContent) -> str:
        zone_names = tuple(zone.name for zone in profile.content.zones)
        displayed_zones = ", ".join(zone_names[:10])
        omitted = len(zone_names) - 10
        suffix = "" if omitted <= 0 else f", plus {omitted} additional configured zone(s)"
        return (
            "W-SAF-004 shadow monitoring will detect a person in the configured "
            f"zone(s): {displayed_zones}{suffix}. It records candidate evidence for human review only; "
            "it does not identify people, take external action, or activate a procedure."
        )

    @staticmethod
    def _installation_row(
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        installation_id: str,
        *,
        lock: bool = False,
        require_paired: bool = True,
    ) -> sa.RowMapping:
        conditions: list[sa.ColumnElement[bool]] = [
            agent_installations.c.agent_installation_id == installation_id,
            agent_installations.c.organization_id == scope.organization_id,
            agent_installations.c.facility_id == scope.facility_id,
        ]
        if require_paired:
            conditions.append(agent_installations.c.pairing_state == "PAIRED")
        statement = sa.select(agent_installations).where(*conditions)
        if lock:
            statement = statement.with_for_update()
        row = transaction._execute(statement).mappings().one_or_none()
        if row is None:
            raise LiveShadowConfigurationError("live configuration installation is unavailable")
        return row

    def _confirmation_row(
        self,
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        installation_id: str,
        camera_id: str | None,
        confirmation_operation_id: str,
        semantic_digest: str | None,
    ) -> ConfirmedLiveShadowConfiguration:
        conditions: list[sa.ColumnElement[bool]] = [
            live_shadow_configuration_confirmations.c.organization_id == scope.organization_id,
            live_shadow_configuration_confirmations.c.facility_id == scope.facility_id,
            live_shadow_configuration_confirmations.c.agent_installation_id == installation_id,
            live_shadow_configuration_confirmations.c.confirmation_operation_id
            == confirmation_operation_id,
        ]
        if camera_id is not None:
            conditions.append(live_shadow_configuration_confirmations.c.camera_id == camera_id)
        if semantic_digest is not None:
            conditions.append(
                live_shadow_configuration_confirmations.c.semantic_digest == semantic_digest
            )
        row = (
            transaction._execute(
                sa.select(live_shadow_configuration_confirmations)
                .where(*conditions)
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise LiveShadowConfigurationError("live configuration confirmation is unavailable")
        return _confirmation_record(row, duplicate=False)

    @staticmethod
    def _existing_request(
        transaction: CloudRepositoryTransaction,
        *,
        installation_id: str,
        request_operation_id: str,
        request_kind: str,
        desired_state: DesiredLiveState,
        confirmation_operation_id: str | None = None,
    ) -> PublishedLiveShadowConfiguration | None:
        row = (
            transaction._execute(
                sa.select(live_shadow_configuration_bundles)
                .where(
                    live_shadow_configuration_bundles.c.agent_installation_id == installation_id,
                    live_shadow_configuration_bundles.c.request_operation_id
                    == request_operation_id,
                )
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None
        if (
            str(row["request_kind"]) != request_kind
            or str(row["desired_state"]) != desired_state.value
            or (
                confirmation_operation_id is not None
                and str(row["confirmation_operation_id"]) != confirmation_operation_id
            )
        ):
            raise LiveShadowConfigurationError("live configuration request conflicts")
        return _bundle_record(row, duplicate=True)

    @staticmethod
    def _selected_bundle_row(
        transaction: CloudRepositoryTransaction,
        scope: FacilityScope,
        installation_id: str,
    ) -> sa.RowMapping:
        row = (
            transaction._execute(
                sa.select(live_shadow_configuration_bundles)
                .join(
                    live_shadow_configuration_current_selections,
                    live_shadow_configuration_current_selections.c.selected_configuration_bundle_id
                    == live_shadow_configuration_bundles.c.configuration_bundle_id,
                )
                .where(
                    live_shadow_configuration_current_selections.c.organization_id
                    == scope.organization_id,
                    live_shadow_configuration_current_selections.c.facility_id == scope.facility_id,
                    live_shadow_configuration_current_selections.c.agent_installation_id
                    == installation_id,
                )
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise RepositoryNotFoundError("The requested repository resource was not found.")
        return row

    def _aware_now(self) -> datetime:
        return require_utc_datetime(self._now())


__all__ = [
    "ConfirmedLiveShadowConfiguration",
    "LiveShadowConfigurationError",
    "LiveShadowConfigurationService",
    "LiveShadowPreview",
    "PublishedLiveShadowConfiguration",
]
