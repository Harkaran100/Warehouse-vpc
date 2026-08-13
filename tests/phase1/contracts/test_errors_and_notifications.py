import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.errors import (
    ErrorCode,
    FieldIssue,
    FieldIssueCode,
    RetryDisposition,
    SafeContractError,
)
from warehouse_vpc.contracts.identity import IdentityKind, new_identity
from warehouse_vpc.contracts.notifications import (
    NotificationAttemptIdentity,
    NotificationIntentIdentity,
)

_NOTIFICATION_FIXTURE = Path(__file__).parent / "fixtures" / "notification_identity.json"


def test_safe_error_uses_allowlisted_message_and_retry_disposition() -> None:
    correlation_id = new_identity(IdentityKind.CORRELATION)
    error = SafeContractError.create(
        ErrorCode.INVALID_REQUEST,
        correlation_id,
        issues=(FieldIssue(path="payload.camera_id", code=FieldIssueCode.INVALID),),
    )

    assert error.message == "The request is invalid."
    assert error.retry_disposition is RetryDisposition.PERMANENT
    assert "password" not in error.model_dump_json()


def test_safe_error_rejects_arbitrary_messages_dispositions_and_values() -> None:
    values: dict[str, Any] = {
        "code": ErrorCode.FORBIDDEN,
        "message": "SQL failed for customer secret",
        "correlation_id": new_identity(IdentityKind.CORRELATION),
        "retry_disposition": RetryDisposition.PERMANENT,
    }
    with pytest.raises(ValidationError, match="allowlisted"):
        SafeContractError.model_validate(values)

    values["message"] = "The operation is not permitted."
    values["retry_disposition"] = RetryDisposition.RETRYABLE
    with pytest.raises(ValidationError, match="retry disposition"):
        SafeContractError.model_validate(values)

    with pytest.raises(ValidationError, match="extra_forbidden"):
        FieldIssue.model_validate(
            {"path": "payload.camera_id", "code": FieldIssueCode.INVALID, "value": "secret"}
        )


def test_notification_retry_and_callback_reuse_one_intent() -> None:
    intent = NotificationIntentIdentity(
        notification_intent_id=new_identity(IdentityKind.NOTIFICATION_INTENT),
        event_id=new_identity(IdentityKind.EVENT),
        action_configuration_id=new_identity(IdentityKind.NOTIFICATION_ACTION),
        destination_reference_id=new_identity(IdentityKind.DESTINATION_REFERENCE),
    )
    first_attempt = NotificationAttemptIdentity(
        notification_attempt_id=new_identity(IdentityKind.NOTIFICATION_ATTEMPT),
        notification_intent_id=intent.notification_intent_id,
    )
    callback_replay = NotificationAttemptIdentity.model_validate(first_attempt.model_dump())

    assert callback_replay.notification_intent_id == intent.notification_intent_id
    assert callback_replay.notification_attempt_id == first_attempt.notification_attempt_id


def test_health_identity_cannot_create_notification_intent() -> None:
    with pytest.raises(ValidationError, match="event_id"):
        NotificationIntentIdentity(
            notification_intent_id=new_identity(IdentityKind.NOTIFICATION_INTENT),
            event_id=new_identity(IdentityKind.MESSAGE),
            action_configuration_id=new_identity(IdentityKind.NOTIFICATION_ACTION),
            destination_reference_id=new_identity(IdentityKind.DESTINATION_REFERENCE),
        )


def test_notification_fixture_converges_and_health_fixture_is_ineligible() -> None:
    fixture: dict[str, Any] = json.loads(_NOTIFICATION_FIXTURE.read_text(encoding="utf-8"))
    intent = NotificationIntentIdentity.model_validate(fixture["intent"])
    attempts = [
        NotificationAttemptIdentity.model_validate(fixture[key])
        for key in ("first_attempt", "transport_retry", "provider_callback_replay")
    ]

    assert {attempt.notification_intent_id for attempt in attempts} == {
        intent.notification_intent_id
    }
    assert len({attempt.notification_attempt_id for attempt in attempts}) == 1
    with pytest.raises(ValidationError):
        NotificationIntentIdentity.model_validate(fixture["invalid_health_source"])
