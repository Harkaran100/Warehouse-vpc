import datetime
import json

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import ContractCanonicalizationError
from warehouse_vpc.contracts.envelope import ContractEnvelope, OperationReference
from warehouse_vpc.contracts.identity import EventId, IdentityKind, new_identity
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.scope import CameraScope
from warehouse_vpc.contracts.timestamps import UtcDateTime
from warehouse_vpc.contracts.versions import LifecycleVersion


class EventPayload(ContractModel):
    event_id: EventId
    lifecycle_version: LifecycleVersion
    occurred_at: UtcDateTime


class LargePayload(ContractModel):
    chunks: tuple[str, ...]


class MutablePayload(ContractModel):
    values: list[int]


def _scope() -> CameraScope:
    return CameraScope(
        organization_id=new_identity(IdentityKind.ORGANIZATION),
        facility_id=new_identity(IdentityKind.FACILITY),
        site_agent_id=new_identity(IdentityKind.SITE_AGENT),
        agent_installation_id=new_identity(IdentityKind.AGENT_INSTALLATION),
        camera_id=new_identity(IdentityKind.CAMERA),
    )


def _envelope() -> ContractEnvelope[EventPayload]:
    payload = EventPayload(
        event_id=new_identity(IdentityKind.EVENT),
        lifecycle_version=1,
        occurred_at=datetime.datetime(2026, 8, 13, 13, 30, tzinfo=datetime.UTC),
    )
    return ContractEnvelope[EventPayload].create(
        contract_name="event.lifecycle",
        schema_version=1,
        operation=OperationReference(
            kind="event_snapshot",
            identity=new_identity(IdentityKind.OUTBOX_ITEM),
        ),
        scope=_scope(),
        payload=payload,
        produced_at=datetime.datetime(
            2026,
            8,
            13,
            9,
            30,
            tzinfo=datetime.timezone(datetime.timedelta(hours=-4)),
        ),
    )


def test_envelope_round_trip_normalizes_time_and_preserves_digest() -> None:
    envelope = _envelope()
    raw = envelope.canonical_bytes()
    restored = ContractEnvelope[EventPayload].from_json(raw)

    assert restored == envelope
    assert b'"produced_at":"2026-08-13T13:30:00.000000Z"' in raw
    assert restored.operation.identity == envelope.operation.identity


def test_envelope_rejects_payload_tampering() -> None:
    document = json.loads(_envelope().canonical_bytes())
    document["payload"]["lifecycle_version"] = 2

    with pytest.raises(ValidationError, match="payload_digest"):
        ContractEnvelope[EventPayload].model_validate(document)


def test_envelope_refuses_to_emit_after_nested_payload_mutation() -> None:
    payload = MutablePayload(values=[1])
    envelope = ContractEnvelope[MutablePayload].create(
        contract_name="test.mutable",
        schema_version=1,
        operation=OperationReference(
            kind="test_mutable",
            identity=new_identity(IdentityKind.OPERATION),
        ),
        scope=_scope(),
        payload=payload,
        produced_at=datetime.datetime.now(datetime.UTC),
    )

    payload.values.append(2)

    with pytest.raises(ValueError, match="payload_digest"):
        envelope.canonical_bytes()


def test_envelope_enforces_inline_size_limit() -> None:
    payload = LargePayload(chunks=tuple("x" * 16_000 for _ in range(8)))

    with pytest.raises(ContractCanonicalizationError, match="contract limit"):
        ContractEnvelope[LargePayload].create(
            contract_name="test.large",
            schema_version=1,
            operation=OperationReference(
                kind="test_large",
                identity=new_identity(IdentityKind.OPERATION),
            ),
            scope=_scope(),
            payload=payload,
            produced_at=datetime.datetime.now(datetime.UTC),
        )


def test_operation_reference_rejects_diagnostic_or_resource_identity() -> None:
    with pytest.raises(ValidationError, match="identity"):
        OperationReference(
            kind="event_snapshot",
            identity=new_identity(IdentityKind.CORRELATION),
        )


@pytest.mark.parametrize("version", [True, 0, -1, 1.0])
def test_schema_and_lifecycle_versions_are_strict_positive_integers(version: object) -> None:
    document = json.loads(_envelope().canonical_bytes())
    document["schema_version"] = version
    with pytest.raises(ValidationError):
        ContractEnvelope[EventPayload].model_validate(document)

    with pytest.raises(ValidationError):
        EventPayload.model_validate(
            {
                "event_id": new_identity(IdentityKind.EVENT),
                "lifecycle_version": version,
                "occurred_at": datetime.datetime.now(datetime.UTC),
            }
        )


def test_envelope_rejects_naive_timestamps_unknown_fields_and_bad_tokens() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        EventPayload(
            event_id=new_identity(IdentityKind.EVENT),
            lifecycle_version=1,
            occurred_at=datetime.datetime(2026, 8, 13),  # noqa: DTZ001 - invalid fixture
        )

    with pytest.raises(ValidationError, match="RFC 3339"):
        EventPayload.model_validate(
            {
                "event_id": new_identity(IdentityKind.EVENT),
                "lifecycle_version": 1,
                "occurred_at": 1_786_642_200,
            }
        )

    for malformed_timestamp in (
        "1786642200",
        "2026-08-13 13:30:00Z",
        "2026-08-13T13:30:00",
        "2026-08-13T13:30:00.1234567Z",
        "2026-08-13T13:30:00-00:00",
    ):
        with pytest.raises(ValidationError, match="RFC 3339"):
            EventPayload.model_validate(
                {
                    "event_id": new_identity(IdentityKind.EVENT),
                    "lifecycle_version": 1,
                    "occurred_at": malformed_timestamp,
                }
            )

    offset_payload = EventPayload.model_validate(
        {
            "event_id": new_identity(IdentityKind.EVENT),
            "lifecycle_version": 1,
            "occurred_at": "2026-08-13T09:30:00.123-04:00",
        }
    )
    assert offset_payload.model_dump(mode="json")["occurred_at"] == (
        "2026-08-13T13:30:00.123000Z"
    )

    document = json.loads(_envelope().canonical_bytes())
    document["unexpected"] = "field"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        ContractEnvelope[EventPayload].model_validate(document)

    document = json.loads(_envelope().canonical_bytes())
    document["contract_name"] = "Event Lifecycle"
    with pytest.raises(ValidationError, match="contract_name"):
        ContractEnvelope[EventPayload].model_validate(document)
