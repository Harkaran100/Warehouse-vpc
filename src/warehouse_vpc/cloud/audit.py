"""Append-only, tenant-scoped and secret-safe audit persistence."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa

from warehouse_vpc.cloud.authorization import HumanAction, HumanRole
from warehouse_vpc.cloud.schema import (
    agent_installations,
    audit_records,
    cameras,
    event_lifecycle_events,
    evidence_manifests,
    facilities,
    organization_memberships,
    site_agents,
    user_invitations,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity
from warehouse_vpc.contracts.scope import FacilityScope
from warehouse_vpc.observability import OutputChannel, serialize_fields
from warehouse_vpc.observability.redaction import TelemetryValue

if TYPE_CHECKING:
    from collections.abc import Mapping

    from warehouse_vpc.cloud.repositories import CloudRepositoryTransaction

MAX_AUDIT_PAYLOAD_BYTES = 4 * 1024
DEFAULT_AUDIT_LIST_LIMIT = 100
MAX_AUDIT_LIST_LIMIT = 200
_RESOURCE_TYPE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")


class AuditResult(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    DENIED = "DENIED"
    FAILED = "FAILED"


_RESOURCE_IDENTITIES = {
    "organization": IdentityKind.ORGANIZATION,
    "facility": IdentityKind.FACILITY,
    "user": IdentityKind.USER,
    "invitation": IdentityKind.INVITATION,
    "camera": IdentityKind.CAMERA,
    "site-agent": IdentityKind.SITE_AGENT,
    "agent-installation": IdentityKind.AGENT_INSTALLATION,
    "credential": IdentityKind.CREDENTIAL,
    "configuration": IdentityKind.CONFIGURATION_BUNDLE,
    "processing-run": IdentityKind.PROCESSING_RUN,
    "source-asset": IdentityKind.SOURCE_ASSET,
    "stream-session": IdentityKind.STREAM_SESSION,
    "occurrence": IdentityKind.OCCURRENCE,
    "event": IdentityKind.EVENT,
    "evidence": IdentityKind.EVIDENCE,
}


@dataclass(frozen=True, slots=True)
class AuditTarget:
    resource_type: str
    resource_id: str

    def __post_init__(self) -> None:
        kind = _RESOURCE_IDENTITIES.get(self.resource_type)
        if kind is None or _RESOURCE_TYPE.fullmatch(self.resource_type) is None:
            raise ValueError("audit resource type is not allowlisted")
        require_identity(self.resource_id, kind, "audit resource identity")


@dataclass(frozen=True, slots=True)
class AuditPayload:
    """Canonical sanitized JSON bytes retained immutably until insertion."""

    encoded: bytes

    def __post_init__(self) -> None:
        if type(self.encoded) is not bytes or not self.encoded:
            raise TypeError("audit payload must be non-empty canonical JSON bytes")
        if len(self.encoded) > MAX_AUDIT_PAYLOAD_BYTES:
            raise ValueError("audit payload exceeds the bounded size")
        try:
            parsed = json.loads(self.encoded)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("audit payload must contain valid canonical JSON") from None
        if not isinstance(parsed, dict):
            raise TypeError("audit payload must decode to an object")
        canonical = serialize_fields(OutputChannel.AUDIT, parsed)
        if canonical != self.encoded:
            raise ValueError("audit payload must already be canonical and secret-safe")

    @classmethod
    def create(cls, fields: Mapping[str, TelemetryValue] | None = None) -> AuditPayload:
        encoded = serialize_fields(OutputChannel.AUDIT, fields or {})
        if len(encoded) > MAX_AUDIT_PAYLOAD_BYTES:
            raise ValueError("audit payload exceeds the bounded size")
        return cls(encoded=encoded)

    def as_json(self) -> dict[str, Any]:
        parsed = json.loads(self.encoded)
        if not isinstance(parsed, dict):
            raise TypeError("validated audit payload did not decode to an object")
        return parsed


@dataclass(frozen=True, slots=True)
class AuditRecord:
    operation_id: str
    organization_id: str
    facility_id: str | None
    actor_user_id: str
    action: HumanAction
    target: AuditTarget
    result: AuditResult
    payload: AuditPayload
    occurred_at: datetime
    created_at: datetime
    schema_version: int


@dataclass(frozen=True, slots=True)
class AuditCursor:
    occurred_at: datetime
    operation_id: str

    def __post_init__(self) -> None:
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("audit cursor timestamp must be timezone-aware")
        require_identity(self.operation_id, IdentityKind.OPERATION)


def _audit_record(row: sa.RowMapping) -> AuditRecord:
    payload = AuditPayload.create(row["payload"])
    return AuditRecord(
        operation_id=str(row["operation_id"]),
        organization_id=str(row["organization_id"]),
        facility_id=str(row["facility_id"]) if row["facility_id"] is not None else None,
        actor_user_id=str(row["actor_user_id"]),
        action=HumanAction(row["action"]),
        target=AuditTarget(str(row["resource_type"]), str(row["resource_id"])),
        result=AuditResult(row["result"]),
        payload=payload,
        occurred_at=row["occurred_at"],
        created_at=row["created_at"],
        schema_version=int(row["schema_version"]),
    )


class AuditRepository:
    """Append and read audit records only within the transaction's exact tenant scope."""

    __slots__ = ("_transaction",)

    def __init__(self, transaction: CloudRepositoryTransaction) -> None:
        self._transaction = transaction

    def append(
        self,
        *,
        actor_user_id: str,
        action: HumanAction,
        target: AuditTarget,
        result: AuditResult,
        payload: AuditPayload | None = None,
        facility_id: str | None = None,
    ) -> AuditRecord:
        if type(action) is not HumanAction:
            raise TypeError("audit action must be a HumanAction")
        if type(result) is not AuditResult:
            raise TypeError("audit result must be an AuditResult")
        if type(target) is not AuditTarget:
            raise TypeError("audit target must be an AuditTarget")
        validated_actor = require_identity(actor_user_id, IdentityKind.USER, "actor user ID")
        scope = self._transaction.scope
        if target.resource_type == "organization" and target.resource_id != scope.organization_id:
            raise ValueError("audit organization target must match transaction scope")
        audit_facility_id = facility_id
        if type(scope) is FacilityScope:
            if audit_facility_id is not None and audit_facility_id != scope.facility_id:
                raise ValueError("audit facility must match transaction scope")
            audit_facility_id = scope.facility_id
        elif audit_facility_id is not None:
            audit_facility_id = require_identity(
                audit_facility_id,
                IdentityKind.FACILITY,
                "audit facility ID",
            )
            exists = self._transaction._execute(
                sa.select(sa.literal(True)).where(
                    sa.exists(
                        sa.select(facilities.c.facility_id).where(
                            facilities.c.organization_id == scope.organization_id,
                            facilities.c.facility_id == audit_facility_id,
                        )
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                raise ValueError("audit facility must belong to the transaction organization")
        if (
            audit_facility_id is not None
            and target.resource_type == "facility"
            and target.resource_id != audit_facility_id
        ):
            raise ValueError("audit facility target must match transaction scope")
        if not self.contains_target(target, facility_id=audit_facility_id):
            raise ValueError("audit target must belong to the transaction scope")
        timestamp = datetime.now(UTC)
        statement = (
            sa.insert(audit_records)
            .values(
                operation_id=new_identity(IdentityKind.OPERATION),
                organization_id=scope.organization_id,
                facility_id=audit_facility_id,
                actor_user_id=validated_actor,
                action=action.value,
                resource_type=target.resource_type,
                resource_id=target.resource_id,
                result=result.value,
                payload=(payload or AuditPayload.create()).as_json(),
                occurred_at=timestamp.astimezone(UTC),
            )
            .returning(audit_records)
        )
        return _audit_record(self._transaction._execute(statement).mappings().one())

    def contains_target(
        self,
        target: AuditTarget,
        *,
        facility_id: str | None = None,
    ) -> bool:
        """Prove current resource ownership before a polymorphic audit reference."""

        if type(target) is not AuditTarget:
            raise TypeError("audit target must be an AuditTarget")
        scope = self._transaction.scope
        effective_facility_id = scope.facility_id if type(scope) is FacilityScope else facility_id
        if target.resource_type == "organization":
            return target.resource_id == scope.organization_id and effective_facility_id is None

        table_and_identity = {
            "facility": (facilities, facilities.c.facility_id),
            "user": (organization_memberships, organization_memberships.c.user_id),
            "invitation": (user_invitations, user_invitations.c.invitation_id),
            "camera": (cameras, cameras.c.camera_id),
            "event": (event_lifecycle_events, event_lifecycle_events.c.event_id),
            "evidence": (evidence_manifests, evidence_manifests.c.evidence_id),
            "site-agent": (site_agents, site_agents.c.site_agent_id),
            "agent-installation": (
                agent_installations,
                agent_installations.c.agent_installation_id,
            ),
        }.get(target.resource_type)
        if table_and_identity is None:
            return False
        table, identity_column = table_and_identity
        conditions: list[sa.ColumnElement[bool]] = [
            table.c.organization_id == scope.organization_id,
            identity_column == target.resource_id,
        ]
        if effective_facility_id is not None and "facility_id" in table.c:
            conditions.append(table.c.facility_id == effective_facility_id)
        return (
            self._transaction._execute(
                sa.select(sa.literal(True)).where(
                    sa.exists(sa.select(identity_column).where(*conditions))
                )
            ).scalar_one_or_none()
            is not None
        )

    def list(
        self,
        *,
        limit: int = DEFAULT_AUDIT_LIST_LIMIT,
        before: AuditCursor | None = None,
    ) -> tuple[AuditRecord, ...]:
        if type(limit) is not int or not 1 <= limit <= MAX_AUDIT_LIST_LIMIT:
            raise ValueError("audit list limit must be an integer from 1 to 200")
        scope = self._transaction.scope
        statement = sa.select(audit_records).where(
            audit_records.c.organization_id == scope.organization_id
        )
        if type(scope) is FacilityScope:
            statement = statement.where(audit_records.c.facility_id == scope.facility_id)
        if before is not None:
            if type(before) is not AuditCursor:
                raise TypeError("audit cursor must be an AuditCursor")
            statement = statement.where(
                sa.tuple_(audit_records.c.occurred_at, audit_records.c.operation_id)
                < sa.tuple_(
                    sa.literal(before.occurred_at.astimezone(UTC)),
                    sa.literal(before.operation_id),
                )
            )
        rows = self._transaction._execute(
            statement.order_by(
                audit_records.c.occurred_at.desc(),
                audit_records.c.operation_id.desc(),
            ).limit(limit)
        ).mappings()
        return tuple(_audit_record(row) for row in rows)


def role_audit_payload(user_id: str, role: HumanRole) -> AuditPayload:
    return AuditPayload.create({"user_id": user_id, "role": role.value})


__all__ = [
    "MAX_AUDIT_LIST_LIMIT",
    "MAX_AUDIT_PAYLOAD_BYTES",
    "AuditCursor",
    "AuditPayload",
    "AuditRecord",
    "AuditRepository",
    "AuditResult",
    "AuditTarget",
    "role_audit_payload",
]
