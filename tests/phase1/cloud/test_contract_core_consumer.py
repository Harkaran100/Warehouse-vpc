import json
from pathlib import Path
from typing import Any

from warehouse_vpc.contracts.canonical import canonical_bytes, canonical_sha256

_FIXTURE = Path(__file__).parents[1] / "contracts" / "fixtures" / "canonical_core.json"


def test_cloud_consumer_matches_contract_core_fixture() -> None:
    fixture: dict[str, Any] = json.loads(_FIXTURE.read_text(encoding="utf-8"))

    assert canonical_bytes(fixture["input"]).decode("utf-8") == fixture["canonical"]
    assert canonical_sha256(fixture["input"]) == fixture["sha256"]
