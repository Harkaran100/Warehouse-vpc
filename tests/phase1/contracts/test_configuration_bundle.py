from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import canonical_sha256
from warehouse_vpc.contracts.catalogue import (
    AdvertisedContractSupport,
    AgentCapabilityAdvertisement,
)
from warehouse_vpc.contracts.configuration import (
    CONFIGURATION_CONTRACT_CATALOGUE,
    ConfigurationAcknowledgement,
    ConfigurationAcknowledgementResponse,
    ConfigurationBundle,
    ConfigurationCompatibility,
    ConfigurationNoChange,
    ConfigurationPollRequest,
    ConfigurationPollResponse,
)
from warehouse_vpc.contracts.trust import TRUST_CONTRACT_CATALOGUE

_FIXTURES = Path(__file__).parent / "fixtures"


def _fixture() -> dict[str, Any]:
    return cast(
        dict[str, Any],
        json.loads((_FIXTURES / "configuration_bundle.json").read_text(encoding="utf-8")),
    )


def test_redacted_golden_bundle_is_canonical_and_non_live() -> None:
    fixture = _fixture()
    bundle = ConfigurationBundle.model_validate(fixture["bundle"])

    assert bundle.draft.mode == "NON_LIVE"
    assert bundle.content_digest == canonical_sha256(bundle.draft.model_dump(mode="json"))
    assert CONFIGURATION_CONTRACT_CATALOGUE.definition("configuration.bundle") is not None
    raw = json.dumps(fixture).lower()
    assert "rtsp://" not in raw
    assert "password" not in raw
    assert "[redacted]" in raw


def test_configuration_contract_rejects_tamper_ambiguous_references_and_bad_ranges() -> None:
    fixture = _fixture()
    tampered = dict(fixture["bundle"])
    tampered["content_digest"] = "0" * 64
    with pytest.raises(ValidationError, match="content_digest"):
        ConfigurationBundle.model_validate(tampered)

    with pytest.raises(ValidationError, match="sorted"):
        ConfigurationBundle.model_validate(
            {
                **fixture["bundle"],
                "draft": {
                    **fixture["bundle"]["draft"],
                    "camera_ids": [
                        "cam_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                        "cam_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                    ],
                },
            }
        )
    with pytest.raises(ValidationError, match="minimum_schema_version"):
        ConfigurationCompatibility(minimum_schema_version=2, maximum_schema_version=1)


def test_configuration_compatibility_is_evaluated_against_the_polling_advertisement() -> None:
    compatibility = ConfigurationCompatibility(
        minimum_schema_version=1,
        maximum_schema_version=1,
        required_capabilities=("configuration.non-live",),
    )
    supported = AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="configuration.bundle", schema_versions=(1,)),
        ),
        capabilities=("configuration.non-live",),
    )
    unsupported = AgentCapabilityAdvertisement(
        agent_software_version="1.0.0",
        supported_contracts=(
            AdvertisedContractSupport(contract_name="configuration.bundle", schema_versions=(2,)),
        ),
        capabilities=("configuration.non-live",),
    )

    assert compatibility.accepts_advertisement(supported) is True
    assert compatibility.accepts_advertisement(unsupported) is False


def test_configuration_poll_contracts_are_typed_and_registered() -> None:
    fixture = _fixture()
    bundle = ConfigurationBundle.model_validate(fixture["bundle"])
    request = ConfigurationPollRequest(
        correlation_id="corr_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        advertisement=AgentCapabilityAdvertisement(
            agent_software_version="1.0.0",
            supported_contracts=(
                AdvertisedContractSupport(contract_name="configuration.bundle", schema_versions=(1,)),
                AdvertisedContractSupport(contract_name="configuration.poll", schema_versions=(1,)),
                AdvertisedContractSupport(
                    contract_name="configuration.poll_result", schema_versions=(1,)
                ),
            ),
            capabilities=("configuration.non-live",),
        ),
    )
    response = ConfigurationPollResponse(
        request_message_id="msg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        result=ConfigurationNoChange(),
    )
    acknowledgement = ConfigurationAcknowledgement.model_validate(fixture["acknowledgement"])
    acknowledgement_response = ConfigurationAcknowledgementResponse(
        request_message_id="msg_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        outbox_item_id=acknowledgement.outbox_item_id,
    )

    assert request.request_kind == "configuration_poll"
    assert response.result.status == "NO_CHANGE"
    assert acknowledgement.result == "APPLIED"
    assert acknowledgement_response.status == "ACCEPTED"
    assert bundle.configuration_version == 1
    assert TRUST_CONTRACT_CATALOGUE.definition("configuration.poll") is not None
    assert TRUST_CONTRACT_CATALOGUE.definition("configuration.poll_result") is not None
    assert TRUST_CONTRACT_CATALOGUE.definition("configuration.acknowledgement") is not None
    assert TRUST_CONTRACT_CATALOGUE.definition("configuration.acknowledgement_result") is not None
