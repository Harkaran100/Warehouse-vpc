from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.health import HeartbeatFacts, HeartbeatObservation
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE

_FIXTURE = Path(__file__).parent / "fixtures" / "heartbeat.json"


def _heartbeat() -> dict[str, Any]:
    fixture = cast(dict[str, object], json.loads(_FIXTURE.read_text(encoding="utf-8")))
    return cast(dict[str, Any], fixture["heartbeat"])


def test_heartbeat_fixture_is_typed_secret_free_and_registered() -> None:
    heartbeat = HeartbeatObservation.model_validate(_heartbeat())

    assert heartbeat.request_kind == "heartbeat"
    assert heartbeat.facts.accelerator.execution_available is False
    definition = TRUST_CONTRACT_CATALOGUE.definition("health.heartbeat")
    assert definition is not None
    assert definition.operation_kind == "heartbeat"
    assert tuple(item.schema_version for item in definition.representations) == (2, 1)


@pytest.mark.parametrize(
    "changed",
    [
        {"disk_free_bytes": 9_000_000_000},
        {"outbox_pending_count": 0, "outbox_oldest_age_seconds": 1},
        {"configuration_status": "APPLIED"},
        {"issue_codes": ["z", "a"]},
        {"accelerator": {"configured_device": "CPU", "execution_available": True, "reason_codes": []}},
    ],
)
def test_heartbeat_rejects_inconsistent_or_unsafe_facts(changed: dict[str, object]) -> None:
    facts = _heartbeat()["facts"]
    with pytest.raises(ValidationError):
        HeartbeatFacts.model_validate({**facts, **changed})


def test_heartbeat_rejects_unknown_fields_that_could_carry_secrets() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        HeartbeatObservation.model_validate({**_heartbeat(), "rtsp_url": "rtsp://secret"})
