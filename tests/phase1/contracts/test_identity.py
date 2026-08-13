import re

import pytest
from pydantic import TypeAdapter, ValidationError

from warehouse_vpc.contracts.identity import (
    EventId,
    IdentityKind,
    SourceAssetId,
    new_identity,
    require_identity,
    require_known_identity,
    source_asset_id_from_sha256,
)


@pytest.mark.parametrize(
    "kind",
    [kind for kind in IdentityKind if kind is not IdentityKind.SOURCE_ASSET],
)
def test_random_identity_factories_are_unique_path_safe_and_exact(kind: IdentityKind) -> None:
    first = new_identity(kind)
    second = new_identity(kind)

    assert first != second
    assert re.fullmatch(r"[a-z]+_[0-9a-f]{32}", first)
    assert require_identity(first, kind) == first
    assert require_known_identity(first) == first


def test_source_asset_identity_is_content_derived_only() -> None:
    digest = "a" * 64
    asset_id = source_asset_id_from_sha256(digest)

    assert asset_id == f"asset_{digest}"
    assert TypeAdapter(SourceAssetId).validate_python(asset_id) == asset_id
    with pytest.raises(ValueError, match="derived"):
        new_identity(IdentityKind.SOURCE_ASSET)


@pytest.mark.parametrize(
    "value",
    [
        42,
        "tracker_42",
        "person entering",
        "sample.mp4",
        "rtsp://user:password@camera",
        "../evt_" + "a" * 32,
        "EVT_" + "A" * 32,
        "evt_" + "a" * 31,
        "evt_" + "a" * 33,
        "asset_" + "a" * 64,
    ],
)
def test_event_identity_rejects_tracker_names_paths_urls_and_wrong_kinds(value: object) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(EventId).validate_python(value)


def test_known_identity_rejects_unregistered_prefix() -> None:
    with pytest.raises(ValueError, match="approved"):
        require_known_identity("database_" + "a" * 32)


def test_generated_json_schema_carries_identity_pattern() -> None:
    assert TypeAdapter(EventId).json_schema()["pattern"] == r"^evt_[0-9a-f]{32}$"
