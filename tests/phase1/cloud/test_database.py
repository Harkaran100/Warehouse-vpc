from __future__ import annotations

from typing import cast

import pytest
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import NullPool

from warehouse_vpc.cloud.database import (
    CloudDatabaseConfig,
    CloudDatabaseConfigurationError,
    CloudDatabaseUnavailable,
    acquire_connection,
    cloud_connection,
    create_cloud_engine,
)

DATABASE_URL = "postgresql://warehouse_vpc:synthetic@127.0.0.1:5432/warehouse_vpc"


def test_database_config_normalizes_driver_and_hides_url_from_repr() -> None:
    config = CloudDatabaseConfig(database_url=DATABASE_URL)

    assert config.database_url.startswith("postgresql+psycopg://")
    assert "synthetic" not in repr(config)


@pytest.mark.parametrize(
    ("database_url", "message"),
    [
        ("", "required"),
        ("not a database URL", "invalid"),
        ("sqlite:///local.db", "PostgreSQL"),
        ("postgresql+asyncpg://user@localhost/database", "Psycopg"),
        ("postgresql://user@/database", "host"),
        ("postgresql://user@localhost", "database"),
        ("postgresql://localhost/database", "username"),
        ("postgresql://user@database.internal/database", "TLS"),
        ("postgresql://user@database.internal/database?sslmode=disable", "TLS"),
    ],
)
def test_database_config_rejects_unsupported_or_incomplete_urls(
    database_url: str,
    message: str,
) -> None:
    with pytest.raises(CloudDatabaseConfigurationError, match=message):
        CloudDatabaseConfig(database_url=database_url)


@pytest.mark.parametrize(
    "changes",
    [
        {"connect_timeout_seconds": 0},
        {"connect_timeout_seconds": 31},
        {"connect_timeout_seconds": True},
        {"connect_timeout_seconds": 1.5},
        {"cold_resume_attempts": 0, "cold_resume_backoff_seconds": ()},
        {"cold_resume_attempts": 6, "cold_resume_backoff_seconds": (0.0,) * 5},
        {"cold_resume_attempts": True, "cold_resume_backoff_seconds": ()},
        {"cold_resume_attempts": 3, "cold_resume_backoff_seconds": (0.1,)},
        {"cold_resume_attempts": 2, "cold_resume_backoff_seconds": (-0.1,)},
        {"cold_resume_attempts": 2, "cold_resume_backoff_seconds": (10.1,)},
        {"cold_resume_attempts": 2, "cold_resume_backoff_seconds": (True,)},
        {"cold_resume_attempts": 2, "cold_resume_backoff_seconds": ("0.1",)},
        {"cold_resume_attempts": 2, "cold_resume_backoff_seconds": [0.1]},
    ],
)
def test_database_config_rejects_unbounded_resume_policy(changes: dict[str, object]) -> None:
    with pytest.raises(CloudDatabaseConfigurationError):
        CloudDatabaseConfig(database_url=DATABASE_URL, **changes)  # type: ignore[arg-type]


def test_database_config_accepts_tls_for_non_loopback_hosts() -> None:
    config = CloudDatabaseConfig(
        database_url=("postgresql://cloud_user@database.internal/warehouse_vpc?sslmode=verify-full")
    )

    assert "sslmode=verify-full" in config.database_url


def test_invalid_database_url_does_not_retain_secret_bearing_parser_error() -> None:
    with pytest.raises(CloudDatabaseConfigurationError) as captured:
        CloudDatabaseConfig(database_url="not a database URL")

    assert captured.value.__cause__ is None


def test_cloud_engine_uses_no_idle_pool_and_hides_parameters() -> None:
    config = CloudDatabaseConfig(database_url=DATABASE_URL)
    engine = create_cloud_engine(config)
    try:
        assert isinstance(engine.pool, NullPool)
        assert engine.hide_parameters is True
        assert engine.url.render_as_string(hide_password=True).endswith(
            "@127.0.0.1:5432/warehouse_vpc"
        )
    finally:
        engine.dispose()


class _RetryingEngine:
    def __init__(self, failures: list[Exception], connection: object) -> None:
        self.failures = failures
        self.connection = connection
        self.calls = 0

    def connect(self) -> object:
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return self.connection


class _ClosingConnection:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def _operational_error() -> OperationalError:
    return OperationalError("connect", {}, OSError("synthetic unavailable"))


def test_acquire_connection_retries_bounded_cold_resume_failures() -> None:
    connection = cast(Connection, _ClosingConnection())
    engine = cast(Engine, _RetryingEngine([_operational_error(), _operational_error()], connection))
    config = CloudDatabaseConfig(
        database_url=DATABASE_URL,
        cold_resume_attempts=3,
        cold_resume_backoff_seconds=(0.25, 1.0),
    )
    sleeps: list[float] = []

    assert acquire_connection(engine, config, sleep=sleeps.append) is connection
    assert sleeps == [0.25, 1.0]


def test_acquire_connection_does_not_retry_non_connection_database_errors() -> None:
    failure = IntegrityError("insert", {}, ValueError("synthetic invalid row"))
    engine = cast(Engine, _RetryingEngine([failure], object()))
    config = CloudDatabaseConfig(database_url=DATABASE_URL)
    sleeps: list[float] = []

    with pytest.raises(CloudDatabaseUnavailable, match="temporarily unavailable"):
        acquire_connection(engine, config, sleep=sleeps.append)
    assert sleeps == []


def test_cloud_connection_always_closes_connection() -> None:
    raw_connection = _ClosingConnection()
    connection = cast(Connection, raw_connection)
    engine = cast(Engine, _RetryingEngine([], connection))
    config = CloudDatabaseConfig(database_url=DATABASE_URL)

    with (
        pytest.raises(RuntimeError, match="consumer failed"),
        cloud_connection(engine, config) as acquired,
    ):
        assert acquired is connection
        raise RuntimeError("consumer failed")

    assert raw_connection.closed is True
