"""RFC 8785 canonical JSON and SHA-256 contract digest helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from typing import cast

import rfc8785

type JsonScalar = None | bool | int | float | str
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]

MAX_ENVELOPE_BYTES = 120 * 1024
MAX_NESTING_DEPTH = 32
MAX_COLLECTION_ITEMS = 1024
MAX_STRING_BYTES = 16 * 1024
MAX_SAFE_INTEGER = (2**53) - 1


class ContractCanonicalizationError(ValueError):
    """Input cannot be represented by the approved canonical JSON profile."""


def _reject_constant(value: str) -> None:
    raise ContractCanonicalizationError(f"non-finite JSON number is forbidden: {value}")


def _parse_int(value: str) -> int:
    parsed = int(value)
    if value.startswith("-") and parsed == 0:
        raise ContractCanonicalizationError("negative zero is forbidden")
    return parsed


def _parse_float(value: str) -> float:
    parsed = float(value)
    if parsed == 0.0 and value.startswith("-"):
        raise ContractCanonicalizationError("negative zero is forbidden")
    return parsed


def _unique_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ContractCanonicalizationError(f"duplicate JSON property is forbidden: {key}")
        result[key] = value
    return result


def parse_json_strict(raw: bytes | str, *, max_bytes: int = MAX_ENVELOPE_BYTES) -> JsonValue:
    """Parse UTF-8 JSON while rejecting ambiguous and unsafe inputs."""

    try:
        encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
        if len(encoded) > max_bytes:
            raise ContractCanonicalizationError(
                f"JSON input exceeds the {max_bytes}-byte contract limit"
            )
        text = encoded.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_int=_parse_int,
            parse_float=_parse_float,
        )
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ContractCanonicalizationError("input must be valid UTF-8 JSON") from exc
    _validate_json_value(value)
    return cast(JsonValue, value)


def _validate_json_value(value: object, *, depth: int = 0) -> None:
    if depth > MAX_NESTING_DEPTH:
        raise ContractCanonicalizationError(
            f"JSON nesting exceeds the maximum depth of {MAX_NESTING_DEPTH}"
        )
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise ContractCanonicalizationError(
                "JSON integers must remain within the interoperable IEEE-754 safe range"
            )
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ContractCanonicalizationError("non-finite JSON numbers are forbidden")
        if value == 0.0 and math.copysign(1.0, value) < 0:
            raise ContractCanonicalizationError("negative zero is forbidden")
        return
    if isinstance(value, str):
        try:
            size = len(value.encode("utf-8", errors="strict"))
        except UnicodeError as exc:
            raise ContractCanonicalizationError("JSON strings must contain valid Unicode") from exc
        if size > MAX_STRING_BYTES:
            raise ContractCanonicalizationError(
                f"JSON string exceeds the {MAX_STRING_BYTES}-byte field limit"
            )
        return
    if isinstance(value, list):
        if len(value) > MAX_COLLECTION_ITEMS:
            raise ContractCanonicalizationError(
                f"JSON array exceeds the {MAX_COLLECTION_ITEMS}-item limit"
            )
        for item in value:
            _validate_json_value(item, depth=depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > MAX_COLLECTION_ITEMS:
            raise ContractCanonicalizationError(
                f"JSON object exceeds the {MAX_COLLECTION_ITEMS}-property limit"
            )
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractCanonicalizationError("JSON object keys must be strings")
            _validate_json_value(key, depth=depth + 1)
            _validate_json_value(item, depth=depth + 1)
        return
    raise ContractCanonicalizationError(
        f"unsupported canonical JSON value type: {type(value).__name__}"
    )


def canonical_bytes(value: JsonValue, *, max_bytes: int = MAX_ENVELOPE_BYTES) -> bytes:
    """Return RFC 8785 UTF-8 bytes for one validated JSON value."""

    _validate_json_value(value)
    try:
        result = rfc8785.dumps(value)
    except (rfc8785.CanonicalizationError, UnicodeError, ValueError) as exc:
        raise ContractCanonicalizationError("value cannot be canonicalized") from exc
    if len(result) > max_bytes:
        raise ContractCanonicalizationError(
            f"canonical JSON exceeds the {max_bytes}-byte contract limit"
        )
    return result


def canonical_sha256(value: JsonValue, *, max_bytes: int = MAX_ENVELOPE_BYTES) -> str:
    """Return the lowercase SHA-256 digest of canonical JSON bytes."""

    return hashlib.sha256(canonical_bytes(value, max_bytes=max_bytes)).hexdigest()


def verify_canonical_sha256(
    value: JsonValue,
    expected_digest: str,
    *,
    max_bytes: int = MAX_ENVELOPE_BYTES,
) -> bool:
    """Compare a supplied digest without data-dependent string comparison timing."""

    if len(expected_digest) != 64 or any(
        character not in "0123456789abcdef" for character in expected_digest
    ):
        return False
    actual = canonical_sha256(value, max_bytes=max_bytes)
    return hmac.compare_digest(actual, expected_digest)
