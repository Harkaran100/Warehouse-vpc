"""Safe error construction and serialization without exception contents."""

from __future__ import annotations

from warehouse_vpc.contracts.errors import ErrorCode, SafeContractError
from warehouse_vpc.observability.classification import OutputChannel
from warehouse_vpc.observability.correlation import Correlation
from warehouse_vpc.observability.redaction import serialize_fields


def safe_error(
    code: ErrorCode,
    correlation: Correlation,
    *,
    cause: BaseException | None = None,
) -> SafeContractError:
    """Map any internal cause to fixed public text; cause is intentionally ignored."""

    del cause
    return SafeContractError.create(code, correlation.correlation_id)


def serialize_safe_error(error: SafeContractError) -> bytes:
    return serialize_fields(OutputChannel.SAFE_ERROR, error.model_dump(mode="json"))
