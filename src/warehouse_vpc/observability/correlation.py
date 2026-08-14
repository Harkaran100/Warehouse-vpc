"""Request and durable-operation correlation independent of exporter choice."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from warehouse_vpc.contracts.identity import IdentityKind, new_identity, require_identity


@dataclass(frozen=True, slots=True)
class Correlation:
    correlation_id: str
    operation_id: str | None = None

    @classmethod
    def start(cls, *, operation_id: str | None = None) -> Correlation:
        return cls._validated(
            new_identity(IdentityKind.CORRELATION), operation_id=operation_id
        )

    @classmethod
    def resume(cls, correlation_id: str, *, operation_id: str | None = None) -> Correlation:
        """Restore context after interruption without changing durable identity."""

        return cls._validated(correlation_id, operation_id=operation_id)

    @classmethod
    def _validated(cls, correlation_id: str, *, operation_id: str | None) -> Correlation:
        require_identity(correlation_id, IdentityKind.CORRELATION)
        if operation_id is not None:
            require_identity(operation_id, IdentityKind.OPERATION)
        return cls(correlation_id=correlation_id, operation_id=operation_id)


_CURRENT: ContextVar[Correlation | None] = ContextVar("observability_correlation", default=None)


@contextmanager
def bind_correlation(correlation: Correlation) -> Iterator[Correlation]:
    token = _CURRENT.set(correlation)
    try:
        yield correlation
    finally:
        _CURRENT.reset(token)


def current_correlation() -> Correlation:
    correlation = _CURRENT.get()
    if correlation is None:
        raise RuntimeError("no correlation is bound to the current operation")
    return correlation
