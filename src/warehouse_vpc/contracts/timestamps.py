"""Normalized timestamp primitives for deterministic wire serialization."""

from __future__ import annotations

import datetime
import re
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, PlainSerializer

_RFC3339_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[Zz]|[+-]\d{2}:\d{2})$"
)


def _require_timestamp_input(value: object) -> object:
    if isinstance(value, str):
        if _RFC3339_TIMESTAMP.fullmatch(value) is None or value.endswith("-00:00"):
            raise ValueError(
                "contract timestamp string must use RFC 3339 date-time syntax "
                "with a known timezone offset"
            )
        return value
    if not isinstance(value, datetime.datetime):
        # Pydantic converts ValueError into a structured validation error; a
        # TypeError from BeforeValidator escapes the model boundary unchanged.
        raise ValueError(  # noqa: TRY004
            "contract timestamp must be an RFC 3339 string or datetime"
        )
    return value


def require_utc_datetime(value: datetime.datetime) -> datetime.datetime:
    """Require an aware timestamp and normalize it to UTC."""

    if not isinstance(value, datetime.datetime):
        raise TypeError("contract timestamp must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("contract timestamp must be timezone-aware")
    return value.astimezone(datetime.UTC)


def format_utc_datetime(value: datetime.datetime) -> str:
    """Serialize an aware timestamp in one fixed RFC 3339 UTC form."""

    normalized = require_utc_datetime(value)
    return normalized.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


type UtcDateTime = Annotated[
    datetime.datetime,
    BeforeValidator(_require_timestamp_input),
    AfterValidator(require_utc_datetime),
    PlainSerializer(format_utc_datetime, return_type=str, when_used="json"),
]
