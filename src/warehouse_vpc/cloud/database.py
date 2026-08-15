"""Aurora-compatible SQLAlchemy engine and bounded cold-resume acquisition."""

from __future__ import annotations

import ipaddress
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import sqlalchemy as sa
from sqlalchemy.engine import URL, Connection, Engine, make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.pool import NullPool

DEFAULT_CONNECT_TIMEOUT_SECONDS = 10
DEFAULT_COLD_RESUME_ATTEMPTS = 3
DEFAULT_COLD_RESUME_BACKOFF_SECONDS = (0.25, 1.0)
APPLICATION_NAME = "warehouse_vpc_cloud"


class CloudDatabaseConfigurationError(ValueError):
    """The database boundary was configured unsafely or inconsistently."""


class CloudDatabaseUnavailable(RuntimeError):
    """A database connection remained unavailable after the bounded retry policy."""


@dataclass(frozen=True, slots=True)
class CloudDatabaseConfig:
    """Secret-bearing connection input plus non-secret bounded behavior."""

    database_url: str = field(repr=False)
    connect_timeout_seconds: int = DEFAULT_CONNECT_TIMEOUT_SECONDS
    cold_resume_attempts: int = DEFAULT_COLD_RESUME_ATTEMPTS
    cold_resume_backoff_seconds: tuple[float, ...] = DEFAULT_COLD_RESUME_BACKOFF_SECONDS

    def __post_init__(self) -> None:
        normalized = _normalize_database_url(self.database_url)
        object.__setattr__(self, "database_url", normalized.render_as_string(hide_password=False))
        if (
            type(self.connect_timeout_seconds) is not int
            or not 1 <= self.connect_timeout_seconds <= 30
        ):
            raise CloudDatabaseConfigurationError(
                "database connect timeout must be between 1 and 30 seconds"
            )
        if type(self.cold_resume_attempts) is not int or not 1 <= self.cold_resume_attempts <= 5:
            raise CloudDatabaseConfigurationError(
                "database cold-resume attempts must be between 1 and 5"
            )
        if (
            type(self.cold_resume_backoff_seconds) is not tuple
            or len(self.cold_resume_backoff_seconds) != self.cold_resume_attempts - 1
        ):
            raise CloudDatabaseConfigurationError(
                "database cold-resume backoff count must be one less than attempts"
            )
        if any(
            type(delay) not in (int, float) or not 0 <= delay <= 10
            for delay in self.cold_resume_backoff_seconds
        ):
            raise CloudDatabaseConfigurationError(
                "database cold-resume backoffs must be between 0 and 10 seconds"
            )


def _normalize_database_url(database_url: str) -> URL:
    if not isinstance(database_url, str) or not database_url:
        raise CloudDatabaseConfigurationError("database URL is required")
    try:
        url = make_url(database_url)
    except sa.exc.ArgumentError:
        raise CloudDatabaseConfigurationError("database URL is invalid") from None
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise CloudDatabaseConfigurationError(
            "cloud database URL must use PostgreSQL through the Psycopg driver"
        )
    if not url.username or not url.database or not url.host:
        raise CloudDatabaseConfigurationError(
            "cloud database URL requires username, host, and database"
        )
    if not _is_loopback_host(url.host) and url.query.get("sslmode") not in {
        "require",
        "verify-ca",
        "verify-full",
    }:
        raise CloudDatabaseConfigurationError(
            "non-loopback cloud database connections require PostgreSQL TLS"
        )
    return url


def _is_loopback_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def create_cloud_engine(config: CloudDatabaseConfig) -> Engine:
    """Create a non-pooling engine so idle Lambda workers cannot pin Aurora awake."""

    return sa.create_engine(
        config.database_url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={
            "connect_timeout": config.connect_timeout_seconds,
            "application_name": APPLICATION_NAME,
        },
    )


def _is_connection_failure(error: DBAPIError) -> bool:
    """Only retry failures where SQLAlchemy did not obtain a usable connection."""

    return isinstance(error, OperationalError)


def acquire_connection(
    engine: Engine,
    config: CloudDatabaseConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Connection:
    """Acquire one connection with a small retry window for Aurora resume latency."""

    for attempt in range(config.cold_resume_attempts):
        try:
            return engine.connect()
        except DBAPIError as error:
            final_attempt = attempt + 1 == config.cold_resume_attempts
            if final_attempt or not _is_connection_failure(error):
                raise CloudDatabaseUnavailable(
                    "cloud database is temporarily unavailable"
                ) from None
            sleep(config.cold_resume_backoff_seconds[attempt])
    raise AssertionError("cold-resume retry loop exited unexpectedly")


@contextmanager
def cloud_connection(
    engine: Engine,
    config: CloudDatabaseConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[Connection]:
    """Yield one bounded connection and always close its physical NullPool handle."""

    connection = acquire_connection(engine, config, sleep=sleep)
    try:
        yield connection
    finally:
        connection.close()


__all__ = [
    "APPLICATION_NAME",
    "CloudDatabaseConfig",
    "CloudDatabaseConfigurationError",
    "CloudDatabaseUnavailable",
    "acquire_connection",
    "cloud_connection",
    "create_cloud_engine",
]
