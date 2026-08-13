"""Identity-only boundary for future event notifications; no delivery code."""

from warehouse_vpc.contracts.identity import (
    DestinationReferenceId,
    EventId,
    NotificationActionId,
    NotificationAttemptId,
    NotificationIntentId,
)
from warehouse_vpc.contracts.model import ContractModel


class NotificationIntentIdentity(ContractModel):
    """One future logical event/action/destination notification."""

    notification_intent_id: NotificationIntentId
    event_id: EventId
    action_configuration_id: NotificationActionId
    destination_reference_id: DestinationReferenceId


class NotificationAttemptIdentity(ContractModel):
    """One deliberately authorized provider attempt under an intent."""

    notification_attempt_id: NotificationAttemptId
    notification_intent_id: NotificationIntentId
