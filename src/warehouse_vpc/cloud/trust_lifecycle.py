"""P1-022 certificate rotation, revocation, and durable provider reconciliation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import sqlalchemy as sa

from warehouse_vpc.cloud.access import ProtectedActionExecutor
from warehouse_vpc.cloud.audit import AuditPayload, AuditTarget
from warehouse_vpc.cloud.auth import AuthenticatedHumanSession
from warehouse_vpc.cloud.authorization import HumanAction
from warehouse_vpc.cloud.pairing import (
    DeviceCertificateIssuer,
    IssuedDeviceCertificate,
    PairingError,
    _certificate_arn,
    _certificate_principal,
    _validate_csr,
    certificate_fingerprint,
)
from warehouse_vpc.cloud.repositories import CloudRepositoryStore, CloudRepositoryTransaction
from warehouse_vpc.cloud.schema import (
    agent_device_certificates,
    agent_installations,
    agent_trust_operations,
    pairing_challenges,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import AgentInstallationScope, FacilityScope

ROTATION_CUTOVER_LIFETIME = timedelta(minutes=15)


class CertificateLifecycleProvider(DeviceCertificateIssuer, Protocol):
    """Provider behavior needed after P1-021 issuance."""

    def deactivate(self, *, certificate_principal: str, certificate_arn: str) -> None: ...


class TrustLifecycleError(RuntimeError):
    """A safe lifecycle failure that intentionally omits provider detail."""


class RotationCutoverExpiredError(TrustLifecycleError):
    """The replacement did not prove itself before its bounded cutover closed."""


@dataclass(frozen=True, slots=True)
class RotationOffer:
    operation_id: str
    device_certificate: str
    control_endpoint: str
    certificate_principal: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class RevocationResult:
    operation_id: str
    complete: bool


@dataclass(frozen=True, slots=True)
class _RotationPlan:
    operation_id: str
    scope: AgentInstallationScope
    certificate_signing_request: str
    old_certificate_principal: str


class AgentTrustLifecycleService:
    """Own the cloud side of one installation's credential lifecycle.

    Rotation is initiated by an audited administrator action.  Its CSR must be
    supplied by the already paired edge transport, which is authenticated by
    P1-021 before it reaches this service.  This domain service does not add a
    general HTTP agent route or trust a caller-supplied tenant scope.
    """

    def __init__(self, store: CloudRepositoryStore, *, now: Callable[[], datetime] | None = None) -> None:
        self._store = store
        self._executor = ProtectedActionExecutor(store)
        self._now = now or (lambda: datetime.now(UTC))

    def rotate(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        certificate_signing_request: str,
        issuer: CertificateLifecycleProvider,
    ) -> RotationOffer:
        """Issue an additional, short-lived cutover credential for one agent.

        The replacement is eligible for only the 15-minute cutover. The
        existing certificate remains current until a connection made with the
        replacement certificate acknowledges it.
        """

        installation_id = _installation_id(agent_installation_id)
        csr = _validated_csr(certificate_signing_request)
        now = self._aware_now()
        def reserve(transaction: CloudRepositoryTransaction) -> _RotationPlan | RotationOffer:
            installation = _paired_installation(transaction, scope, installation_id)
            existing = transaction._execute(
                sa.select(agent_trust_operations)
                .where(
                    agent_trust_operations.c.agent_installation_id == installation_id,
                    agent_trust_operations.c.operation_kind == "ROTATION",
                    agent_trust_operations.c.status.in_(("ISSUING", "ISSUED", "CUTOVER")),
                )
                .with_for_update()
            ).mappings().one_or_none()
            if existing is not None:
                if existing["status"] == "CUTOVER" and (
                    existing["expires_at"] is None or existing["expires_at"] <= now
                ):
                    if existing["new_certificate_principal"] is None:
                        raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
                    transaction._execute(
                        sa.update(agent_device_certificates)
                        .where(
                            agent_device_certificates.c.certificate_principal
                            == existing["new_certificate_principal"]
                        )
                        .values(status="EXPIRED", updated_at=sa.func.clock_timestamp())
                    )
                    transaction._execute(
                        sa.update(agent_trust_operations)
                        .where(agent_trust_operations.c.operation_id == existing["operation_id"])
                        .values(status="EXPIRED", updated_at=sa.func.clock_timestamp())
                    )
                elif existing["certificate_signing_request"] != csr:
                    raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
                else:
                    return _RotationPlan(
                        operation_id=str(existing["operation_id"]),
                        scope=installation,
                        certificate_signing_request=csr,
                        old_certificate_principal=str(existing["old_certificate_principal"]),
                    )
            old = transaction._execute(
                sa.select(agent_device_certificates.c.certificate_principal)
                .where(
                    agent_device_certificates.c.agent_installation_id == installation_id,
                    agent_device_certificates.c.status == "ACTIVE",
                )
                .with_for_update()
            ).scalar_one_or_none()
            if old is None:
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
            operation_id = new_identity(IdentityKind.OPERATION)
            transaction._execute(
                sa.insert(agent_trust_operations).values(
                    operation_id=operation_id,
                    agent_installation_id=installation_id,
                    operation_kind="ROTATION",
                    status="ISSUING",
                    certificate_signing_request=csr,
                    old_certificate_principal=old,
                )
            )
            return _RotationPlan(operation_id, installation, csr, str(old))

        reserved = self._executor.execute(
            session=session,
            scope=scope,
            action=HumanAction.PAIRING_ROTATE,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}),
            mutation=reserve,
        )
        if isinstance(reserved, RotationOffer):
            return reserved
        with self._store.pairing_provisioning_lock(installation_id):
            existing = self._rotation_offer(reserved.operation_id)
            if existing is not None:
                return existing
            durably_persisted = False
            try:
                issued = self._issued_for_rotation(reserved.operation_id)
                durably_persisted = issued is not None
                if issued is None:
                    issued = _validated_issued(
                        issuer.issue(reserved.certificate_signing_request, reserved.scope)
                    )
                    self._persist_cutover(
                        session=session,
                        scope=scope,
                        plan=reserved,
                        issued=issued,
                    )
                    durably_persisted = True
                issuer.activate(issued, reserved.scope)
                self._mark_cutover(reserved.operation_id)
            except Exception as exc:
                if "issued" in locals() and issued is not None and not durably_persisted:
                    try:
                        issuer.discard(issued)
                    except Exception:  # noqa: BLE001, S110 - original safe failure wins
                        pass
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.") from exc
            offer = self._rotation_offer(reserved.operation_id)
            if offer is None:
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
            return offer

    def confirm_rotation(
        self,
        *,
        operation_id: str,
        certificate_principal: str,
        issuer: CertificateLifecycleProvider,
    ) -> bool:
        """Promote the replacement only after P1-021 authenticated it.

        The caller must pass the broker-proven principal from the same mTLS
        request that proved the replacement can connect.  It never supplies an
        installation or tenant coordinate.
        """

        operation = _operation_id(operation_id)
        principal = _certificate_principal(certificate_principal)
        old_certificate: tuple[str, str] | None = None
        expired = False
        with self._store.pairing_transaction() as connection:
            row = connection.execute(
                sa.select(agent_trust_operations).where(
                    agent_trust_operations.c.operation_id == operation,
                    agent_trust_operations.c.operation_kind == "ROTATION",
                ).with_for_update()
            ).mappings().one_or_none()
            if row is None or row["new_certificate_principal"] != principal:
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
            if row["status"] == "COMPLETED":
                return True
            if row["status"] == "RETIRING":
                old = connection.execute(
                    sa.select(
                        agent_device_certificates.c.certificate_principal,
                        agent_device_certificates.c.certificate_arn,
                    )
                    .where(
                        agent_device_certificates.c.certificate_principal
                        == row["old_certificate_principal"]
                    )
                    .with_for_update()
                ).one_or_none()
                if old is None:
                    raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
                old_certificate = (str(old[0]), str(old[1]))
            elif row["status"] != "CUTOVER":
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
            elif row["expires_at"] is None or row["expires_at"] <= self._aware_now():
                connection.execute(
                    sa.update(agent_device_certificates)
                    .where(agent_device_certificates.c.certificate_principal == principal)
                    .values(status="EXPIRED", updated_at=sa.func.clock_timestamp())
                )
                connection.execute(
                    sa.update(agent_trust_operations)
                    .where(agent_trust_operations.c.operation_id == operation)
                    .values(status="EXPIRED", updated_at=sa.func.clock_timestamp())
                )
                expired = True
            else:
                old = connection.execute(
                    sa.select(
                        agent_device_certificates.c.certificate_principal,
                        agent_device_certificates.c.certificate_arn,
                    )
                    .where(
                        agent_device_certificates.c.certificate_principal
                        == row["old_certificate_principal"]
                    )
                    .with_for_update()
                ).one_or_none()
                if old is None:
                    raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
                connection.execute(
                    sa.update(agent_device_certificates)
                    .where(agent_device_certificates.c.certificate_principal == principal)
                    .values(status="ACTIVE", activated_at=sa.func.clock_timestamp(), updated_at=sa.func.clock_timestamp())
                )
                connection.execute(
                    sa.update(agent_device_certificates)
                    .where(agent_device_certificates.c.certificate_principal == old[0])
                    .values(status="RETIRING", updated_at=sa.func.clock_timestamp())
                )
                connection.execute(
                    sa.update(agent_trust_operations)
                    .where(agent_trust_operations.c.operation_id == operation)
                    .values(status="RETIRING", updated_at=sa.func.clock_timestamp())
                )
                old_certificate = (str(old[0]), str(old[1]))
        if expired:
            raise RotationCutoverExpiredError("The trust lifecycle operation could not be completed.")
        assert old_certificate is not None
        try:
            issuer.deactivate(
                certificate_principal=old_certificate[0], certificate_arn=old_certificate[1]
            )
        except Exception:  # noqa: BLE001 - durable RETIRING state is reconciled later
            return False
        self._complete_retirement(operation, old_certificate[0])
        return True

    def revoke(
        self,
        *,
        session: AuthenticatedHumanSession,
        scope: FacilityScope,
        agent_installation_id: str,
        issuer: CertificateLifecycleProvider,
    ) -> RevocationResult:
        """Fail closed in PostgreSQL before reconciling each AWS credential."""

        installation_id = _installation_id(agent_installation_id)

        def mark(transaction: CloudRepositoryTransaction) -> tuple[str, tuple[tuple[str, str], ...]]:
            _paired_or_revoked_installation(transaction, scope, installation_id)
            existing = transaction._execute(
                sa.select(agent_trust_operations.c.operation_id)
                .where(
                    agent_trust_operations.c.agent_installation_id == installation_id,
                    agent_trust_operations.c.operation_kind == "REVOCATION",
                )
                .with_for_update()
            ).scalar_one_or_none()
            operation_id = str(existing) if existing is not None else new_identity(IdentityKind.OPERATION)
            certificates = tuple(
                (str(row["certificate_principal"]), str(row["certificate_arn"]))
                for row in transaction._execute(
                    sa.select(agent_device_certificates.c.certificate_principal, agent_device_certificates.c.certificate_arn)
                    .where(
                        agent_device_certificates.c.agent_installation_id == installation_id,
                        agent_device_certificates.c.status.in_(("ACTIVE", "CUTOVER", "RETIRING", "REVOKING")),
                    ).with_for_update()
                ).mappings()
            )
            transaction._execute(
                sa.update(agent_installations)
                .where(agent_installations.c.agent_installation_id == installation_id)
                .values(pairing_state="REVOKED", updated_at=sa.func.clock_timestamp())
            )
            if existing is None:
                transaction._execute(
                    sa.insert(agent_trust_operations).values(
                        operation_id=operation_id, agent_installation_id=installation_id,
                        operation_kind="REVOCATION", status="REVOKING",
                    )
                )
            transaction._execute(
                sa.update(agent_device_certificates)
                .where(agent_device_certificates.c.agent_installation_id == installation_id)
                .where(agent_device_certificates.c.status.not_in(("RETIRED", "REVOKED")))
                .values(status="REVOKING", updated_at=sa.func.clock_timestamp())
            )
            return operation_id, certificates

        operation, certificates = self._executor.execute(
            session=session, scope=scope, action=HumanAction.PAIRING_REVOKE,
            target=AuditTarget("agent-installation", installation_id),
            payload=AuditPayload.create({"agent_installation_id": installation_id}), mutation=mark,
        )
        complete = self._reconcile_revocation(operation, certificates, issuer)
        return RevocationResult(operation, complete)

    def reconcile(self, *, operation_id: str, issuer: CertificateLifecycleProvider) -> bool:
        """Resume a durable provider action after interruption or AWS failure."""

        operation = _operation_id(operation_id)
        certificates: tuple[tuple[str, str], ...]
        expired_rotation = False
        with self._store.pairing_transaction() as connection:
            row = connection.execute(
                sa.select(agent_trust_operations).where(agent_trust_operations.c.operation_id == operation)
            ).mappings().one_or_none()
            if row is None:
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
            if row["operation_kind"] == "ROTATION":
                if row["status"] == "COMPLETED":
                    return True
                if row["status"] not in {"RETIRING", "EXPIRED"}:
                    return False
                expired_rotation = row["status"] == "EXPIRED"
                principal = str(
                    row["new_certificate_principal"]
                    if expired_rotation
                    else row["old_certificate_principal"]
                )
                cert = connection.execute(
                    sa.select(agent_device_certificates.c.certificate_arn).where(
                        agent_device_certificates.c.certificate_principal == principal
                    )
                ).scalar_one()
                certificates = ((principal, str(cert)),)
            else:
                certificates = tuple(
                    (str(item["certificate_principal"]), str(item["certificate_arn"]))
                    for item in connection.execute(
                        sa.select(agent_device_certificates.c.certificate_principal, agent_device_certificates.c.certificate_arn)
                        .where(agent_device_certificates.c.agent_installation_id == row["agent_installation_id"])
                        .where(agent_device_certificates.c.status == "REVOKING")
                    ).mappings()
                )
        if row["operation_kind"] == "ROTATION":
            try:
                issuer.deactivate(certificate_principal=certificates[0][0], certificate_arn=certificates[0][1])
            except Exception:  # noqa: BLE001
                return False
            if expired_rotation:
                self._complete_expired_cutover(operation, certificates[0][0])
            else:
                self._complete_retirement(operation, certificates[0][0])
            return True
        return self._reconcile_revocation(operation, certificates, issuer)

    def _persist_cutover(self, *, session: AuthenticatedHumanSession, scope: FacilityScope, plan: _RotationPlan, issued: IssuedDeviceCertificate) -> None:
        def persist(transaction: CloudRepositoryTransaction) -> None:
            row = transaction._execute(
                sa.select(agent_trust_operations).where(agent_trust_operations.c.operation_id == plan.operation_id).with_for_update()
            ).mappings().one_or_none()
            if row is None or row["status"] != "ISSUING":
                raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
            transaction._execute(sa.insert(agent_device_certificates).values(
                certificate_principal=issued.certificate_principal, certificate_arn=issued.certificate_arn,
                certificate_sha256=certificate_fingerprint(issued.device_certificate),
                agent_installation_id=plan.scope.agent_installation_id, status="CUTOVER",
            ))
            transaction._execute(sa.update(agent_trust_operations).where(
                agent_trust_operations.c.operation_id == plan.operation_id
            ).values(
                status="ISSUED", new_certificate_principal=issued.certificate_principal,
                new_certificate_arn=issued.certificate_arn, new_device_certificate=issued.device_certificate,
                updated_at=sa.func.clock_timestamp(),
            ))
        self._executor.execute(session=session, scope=scope, action=HumanAction.PAIRING_ROTATE,
            target=AuditTarget("agent-installation", plan.scope.agent_installation_id), payload=AuditPayload.create(), mutation=persist)

    def _rotation_offer(self, operation_id: str) -> RotationOffer | None:
        with self._store.pairing_transaction() as connection:
            row = connection.execute(
                sa.select(agent_trust_operations, pairing_challenges.c.control_endpoint)
                .select_from(
                    agent_trust_operations.join(
                        pairing_challenges,
                        pairing_challenges.c.agent_installation_id
                        == agent_trust_operations.c.agent_installation_id,
                    )
                )
                .where(
                    agent_trust_operations.c.operation_id == operation_id,
                    pairing_challenges.c.status == "CONFIRMED",
                )
            ).mappings().one_or_none()
        if row is None or row["status"] != "CUTOVER" or row["new_device_certificate"] is None:
            return None
        return _offer_from_operation(row, str(row["control_endpoint"]))

    def _issued_for_rotation(self, operation_id: str) -> IssuedDeviceCertificate | None:
        with self._store.pairing_transaction() as connection:
            row = connection.execute(
                sa.select(agent_trust_operations, pairing_challenges.c.control_endpoint)
                .select_from(agent_trust_operations.join(
                    pairing_challenges,
                    pairing_challenges.c.agent_installation_id
                    == agent_trust_operations.c.agent_installation_id,
                ))
                .where(agent_trust_operations.c.operation_id == operation_id)
            ).mappings().one_or_none()
        if row is None or row["status"] != "ISSUED":
            return None
        if any(row[name] is None for name in ("new_device_certificate", "new_certificate_principal", "new_certificate_arn")):
            raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
        return IssuedDeviceCertificate(
            str(row["new_device_certificate"]), str(row["control_endpoint"]),
            str(row["new_certificate_principal"]), str(row["new_certificate_arn"]),
        )

    def _mark_cutover(self, operation_id: str) -> None:
        expires_at = self._aware_now() + ROTATION_CUTOVER_LIFETIME
        with self._store.pairing_transaction() as connection:
            updated = connection.execute(sa.update(agent_trust_operations).where(
                agent_trust_operations.c.operation_id == operation_id,
                agent_trust_operations.c.status == "ISSUED",
            ).values(status="CUTOVER", expires_at=expires_at, updated_at=sa.func.clock_timestamp()))
            if updated.rowcount != 1:
                row = connection.execute(sa.select(agent_trust_operations.c.status).where(
                    agent_trust_operations.c.operation_id == operation_id
                )).scalar_one_or_none()
                if row != "CUTOVER":
                    raise TrustLifecycleError("The trust lifecycle operation could not be completed.")

    def _complete_retirement(self, operation_id: str, principal: str) -> None:
        with self._store.pairing_transaction() as connection:
            connection.execute(sa.update(agent_device_certificates).where(
                agent_device_certificates.c.certificate_principal == principal
            ).values(status="RETIRED", retired_at=sa.func.clock_timestamp(), updated_at=sa.func.clock_timestamp()))
            connection.execute(sa.update(agent_trust_operations).where(
                agent_trust_operations.c.operation_id == operation_id
            ).values(status="COMPLETED", completed_at=sa.func.clock_timestamp(), updated_at=sa.func.clock_timestamp()))

    def _complete_expired_cutover(self, operation_id: str, principal: str) -> None:
        with self._store.pairing_transaction() as connection:
            connection.execute(sa.update(agent_device_certificates).where(
                agent_device_certificates.c.certificate_principal == principal
            ).values(status="RETIRED", retired_at=sa.func.clock_timestamp(), updated_at=sa.func.clock_timestamp()))

    def _reconcile_revocation(self, operation_id: str, certificates: tuple[tuple[str, str], ...], issuer: CertificateLifecycleProvider) -> bool:
        for principal, arn in certificates:
            try:
                issuer.deactivate(certificate_principal=principal, certificate_arn=arn)
            except Exception:  # noqa: BLE001 - PostgreSQL remains fail-closed and retryable
                return False
        with self._store.pairing_transaction() as connection:
            connection.execute(sa.update(agent_device_certificates).where(
                agent_device_certificates.c.agent_installation_id == sa.select(agent_trust_operations.c.agent_installation_id).where(
                    agent_trust_operations.c.operation_id == operation_id
                ).scalar_subquery()
            ).where(agent_device_certificates.c.status == "REVOKING").values(
                status="REVOKED", retired_at=sa.func.clock_timestamp(), updated_at=sa.func.clock_timestamp()))
            connection.execute(sa.update(agent_trust_operations).where(
                agent_trust_operations.c.operation_id == operation_id
            ).values(status="REVOKED", completed_at=sa.func.clock_timestamp(), updated_at=sa.func.clock_timestamp()))
        return True

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise RuntimeError("trust lifecycle clock must be timezone-aware")
        return value.astimezone(UTC)


def _installation_id(value: str) -> str:
    try:
        return require_identity(value, IdentityKind.AGENT_INSTALLATION)
    except (TypeError, ValueError) as exc:
        raise TrustLifecycleError("The trust lifecycle operation could not be completed.") from exc


def _operation_id(value: str) -> str:
    try:
        return require_identity(value, IdentityKind.OPERATION)
    except (TypeError, ValueError) as exc:
        raise TrustLifecycleError("The trust lifecycle operation could not be completed.") from exc


def _validated_csr(value: str) -> str:
    try:
        return _validate_csr(value)
    except PairingError as exc:
        raise TrustLifecycleError("The trust lifecycle operation could not be completed.") from exc


def _validated_issued(value: IssuedDeviceCertificate) -> IssuedDeviceCertificate:
    principal = _certificate_principal(value.certificate_principal)
    return IssuedDeviceCertificate(value.device_certificate, value.control_endpoint, principal, _certificate_arn(value.certificate_arn, principal))


def _paired_installation(transaction: CloudRepositoryTransaction, scope: FacilityScope, installation_id: str) -> AgentInstallationScope:
    row = transaction._execute(sa.select(agent_installations).where(
        agent_installations.c.agent_installation_id == installation_id,
        agent_installations.c.organization_id == scope.organization_id,
        agent_installations.c.facility_id == scope.facility_id,
        agent_installations.c.pairing_state == "PAIRED",
    ).with_for_update()).mappings().one_or_none()
    if row is None:
        raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
    return AgentInstallationScope(organization_id=scope.organization_id, facility_id=scope.facility_id,
        site_agent_id=str(row["site_agent_id"]), agent_installation_id=installation_id)


def _paired_or_revoked_installation(transaction: CloudRepositoryTransaction, scope: FacilityScope, installation_id: str) -> None:
    row = transaction._execute(sa.select(agent_installations.c.pairing_state).where(
        agent_installations.c.agent_installation_id == installation_id,
        agent_installations.c.organization_id == scope.organization_id,
        agent_installations.c.facility_id == scope.facility_id,
    ).with_for_update()).scalar_one_or_none()
    if row not in {"PAIRED", "REVOKED", "ROTATION_REQUIRED"}:
        raise TrustLifecycleError("The trust lifecycle operation could not be completed.")


def _offer_from_operation(row: sa.RowMapping, control_endpoint: str) -> RotationOffer:
    if row["new_certificate_principal"] is None or row["new_device_certificate"] is None or row["expires_at"] is None:
        raise TrustLifecycleError("The trust lifecycle operation could not be completed.")
    return RotationOffer(
        str(row["operation_id"]), str(row["new_device_certificate"]), control_endpoint,
        str(row["new_certificate_principal"]), row["expires_at"],
    )


__all__ = [
    "ROTATION_CUTOVER_LIFETIME",
    "AgentTrustLifecycleService",
    "CertificateLifecycleProvider",
    "RevocationResult",
    "RotationCutoverExpiredError",
    "RotationOffer",
    "TrustLifecycleError",
]
