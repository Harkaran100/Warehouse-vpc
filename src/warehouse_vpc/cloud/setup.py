"""Human-authorized setup projections for paired agents and camera credentials."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import AuthorizationPolicy, HumanAction
from warehouse_vpc.cloud.pairing import (
    ConfirmedPairing,
    CreatedPairingChallenge,
    DeviceCertificateIssuer,
    PairingChallengeService,
)
from warehouse_vpc.cloud.repositories import (
    AgentInstallationRecord,
    CameraRecord,
    CloudRepositoryStore,
    SiteAgentRecord,
)
from warehouse_vpc.cloud.schema import pairing_challenges
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.contracts.timestamps import require_utc_datetime


class SetupInputError(ValueError):
    """A bounded invalid human setup request."""


@dataclass(frozen=True, slots=True)
class PairingChallengeStatus:
    """Safe durable challenge state; the one-time challenge is never retained here."""

    site_agent_id: str
    status: str
    expires_at: datetime
    confirmation_expires_at: datetime | None
    agent_installation_id: str | None


@dataclass(frozen=True, slots=True)
class FacilitySetup:
    cameras: tuple[CameraRecord, ...]
    site_agents: tuple[SiteAgentRecord, ...]
    installations: tuple[AgentInstallationRecord, ...]
    pairing_challenges: tuple[PairingChallengeStatus, ...]


class FacilitySetupService:
    """Use established domain services through one browser-safe setup boundary.

    This layer never reads Secrets Manager or pairing CSR/certificate columns.  It
    only permits current facility-authorized humans to create/read setup records
    and delegates challenge issuance/confirmation to the established P1-019
    lifecycle service.
    """

    def __init__(
        self,
        store: CloudRepositoryStore,
        pairing_service: PairingChallengeService,
        certificate_issuer: DeviceCertificateIssuer,
    ) -> None:
        self._store = store
        self._pairing = pairing_service
        self._issuer = certificate_issuer
        self._executor = ProtectedActionExecutor(store)
        self._policy = AuthorizationPolicy()

    def overview(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        limit: int = 100,
    ) -> FacilitySetup:
        if type(limit) is not int or not 1 <= limit <= 200:
            raise SetupInputError("The setup request is invalid.")
        with self._store.transaction(scope) as transaction:
            self._policy.require(transaction, session, HumanAction.CAMERA_READ)
            cameras = transaction.cameras.list(limit=limit)
            self._policy.require(transaction, session, HumanAction.SITE_AGENT_READ)
            site_agents = transaction.site_agents.list(limit=limit)
            installations: list[AgentInstallationRecord] = []
            remaining = limit
            for site_agent in site_agents:
                if remaining == 0:
                    break
                current = transaction.agent_installations.list_for_site_agent(
                    site_agent.site_agent_id, limit=remaining
                )
                installations.extend(current)
                remaining -= len(current)
            challenge_rows = transaction._execute(
                sa.select(
                    pairing_challenges.c.site_agent_id,
                    pairing_challenges.c.status,
                    pairing_challenges.c.expires_at,
                    pairing_challenges.c.confirmation_expires_at,
                    pairing_challenges.c.agent_installation_id,
                )
                .where(
                    pairing_challenges.c.organization_id == scope.organization_id,
                    pairing_challenges.c.facility_id == scope.facility_id,
                )
                .order_by(pairing_challenges.c.created_at.desc())
                .limit(limit)
            ).mappings()
            challenges = tuple(
                PairingChallengeStatus(
                    site_agent_id=str(row["site_agent_id"]),
                    status=str(row["status"]),
                    expires_at=require_utc_datetime(row["expires_at"]),
                    confirmation_expires_at=(
                        None
                        if row["confirmation_expires_at"] is None
                        else require_utc_datetime(row["confirmation_expires_at"])
                    ),
                    agent_installation_id=(
                        None if row["agent_installation_id"] is None else str(row["agent_installation_id"])
                    ),
                )
                for row in challenge_rows
            )
        return FacilitySetup(
            cameras=cameras,
            site_agents=site_agents,
            installations=tuple(installations),
            pairing_challenges=challenges,
        )

    def create_camera(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        display_name: str,
        time_zone: str,
        frame_width: int | None,
        frame_height: int | None,
    ) -> CameraRecord:
        camera_id = new_identity(IdentityKind.CAMERA)
        try:
            return self._executor.execute(
                session=session,
                scope=scope,
                action=HumanAction.CAMERA_CREATE,
                target=AuditTarget("camera", camera_id),
                payload=AuditPayload.create({"camera_id": camera_id}),
                mutation=lambda transaction: transaction.cameras.create(
                    display_name,
                    time_zone,
                    camera_id=camera_id,
                    frame_width=frame_width,
                    frame_height=frame_height,
                ),
            )
        except (TypeError, ValueError) as error:
            raise SetupInputError("The setup request is invalid.") from error

    def create_site_agent(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        display_name: str,
    ) -> SiteAgentRecord:
        site_agent_id = new_identity(IdentityKind.SITE_AGENT)
        try:
            return self._executor.execute(
                session=session,
                scope=scope,
                action=HumanAction.SITE_AGENT_CREATE,
                target=AuditTarget("site-agent", site_agent_id),
                payload=AuditPayload.create({"site_agent_id": site_agent_id}),
                mutation=lambda transaction: transaction.site_agents.create(
                    display_name, site_agent_id=site_agent_id
                ),
            )
        except (TypeError, ValueError) as error:
            raise SetupInputError("The setup request is invalid.") from error

    def create_pairing_challenge(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        site_agent_id: str,
    ) -> CreatedPairingChallenge:
        return self._pairing.create(
            session=session,
            scope=scope,
            site_agent_id=require_identity(site_agent_id, IdentityKind.SITE_AGENT),
        )

    def confirm_pairing(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
    ) -> ConfirmedPairing:
        return self._pairing.confirm(
            session=session,
            scope=scope,
            agent_installation_id=require_identity(
                agent_installation_id, IdentityKind.AGENT_INSTALLATION
            ),
            issuer=self._issuer,
        )


__all__ = [
    "FacilitySetup",
    "FacilitySetupService",
    "PairingChallengeStatus",
    "SetupInputError",
]
