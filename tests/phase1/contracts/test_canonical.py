import math
from itertools import permutations

import pytest

from warehouse_vpc.contracts.canonical import (
    MAX_SAFE_INTEGER,
    MAX_STRING_BYTES,
    ContractCanonicalizationError,
    JsonValue,
    canonical_bytes,
    canonical_sha256,
    parse_json_strict,
    verify_canonical_sha256,
)


def test_matches_rfc_8785_reference_vector() -> None:
    value: JsonValue = {
        "numbers": [333333333.33333329, 1e30, 4.50, 2e-3, 1e-27],
        "string": '€$\u000f\nA\'B"\\\\"/',
        "literals": [None, True, False],
    }
    expected = (
        b'{"literals":[null,true,false],"numbers":[333333333.3333333,'
        b'1e+30,4.5,0.002,1e-27],"string":"\xe2\x82\xac$\\u000f\\nA\'B'
        b'\\"\\\\\\\\\\"/"}'
    )

    assert canonical_bytes(value) == expected
    assert canonical_sha256(value) == (
        "2d5e01a318d0f0879ab568c4be289c8b1f64ef8921a53c6277d5e069978baacb"
    )


def test_property_order_and_whitespace_do_not_change_digest() -> None:
    first: JsonValue = {"z": 1, "nested": {"b": 2, "a": 1}}
    second: JsonValue = {"nested": {"a": 1, "b": 2}, "z": 1}

    assert canonical_bytes(first) == canonical_bytes(second)
    assert canonical_sha256(first) == canonical_sha256(second)


def test_every_insertion_order_produces_the_same_bytes() -> None:
    entries = [("delta", 4), ("alpha", 1), ("charlie", 3), ("bravo", 2)]
    expected = b'{"alpha":1,"bravo":2,"charlie":3,"delta":4}'

    for ordering in permutations(entries):
        candidate: JsonValue = dict(ordering)
        assert canonical_bytes(candidate) == expected


@pytest.mark.parametrize(
    "raw",
    [
        '{"duplicate":1,"duplicate":2}',
        '{"value":NaN}',
        '{"value":Infinity}',
        '{"value":-0}',
        '{"value":-0.0}',
        f'{{"value":{MAX_SAFE_INTEGER + 1}}}',
    ],
)
def test_strict_parser_rejects_ambiguous_or_non_interoperable_json(raw: str) -> None:
    with pytest.raises(ContractCanonicalizationError):
        parse_json_strict(raw)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -0.0])
def test_programmatic_non_finite_and_negative_zero_values_are_rejected(value: float) -> None:
    candidate: JsonValue = {"value": value}
    with pytest.raises(ContractCanonicalizationError):
        canonical_bytes(candidate)


def test_invalid_unicode_and_oversized_strings_are_rejected() -> None:
    invalid_unicode: JsonValue = {"value": "\ud800"}
    oversized: JsonValue = {"value": "x" * (MAX_STRING_BYTES + 1)}
    with pytest.raises(ContractCanonicalizationError, match="Unicode"):
        canonical_bytes(invalid_unicode)
    with pytest.raises(ContractCanonicalizationError, match="field limit"):
        canonical_bytes(oversized)


def test_digest_verification_rejects_changed_or_malformed_digest() -> None:
    value: JsonValue = {"event": "created"}
    changed: JsonValue = {"event": "changed"}
    digest = canonical_sha256(value)

    assert verify_canonical_sha256(value, digest)
    assert not verify_canonical_sha256(changed, digest)
    assert not verify_canonical_sha256(value, "ABC")
