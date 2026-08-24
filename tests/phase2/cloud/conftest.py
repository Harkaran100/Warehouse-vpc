from __future__ import annotations

import re
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from warehouse_vpc.phase2 import environment


@dataclass(frozen=True, slots=True)
class Phase2LocalEnvironment:
    """Private synthetic settings exposed only to local P2 cloud tests."""

    database_url: str = field(repr=False)
    aws_endpoint_url: str
    aws_region: str
    object_bucket: str
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--phase2-run-id",
        help="validated P2-003 local environment for future cloud integration tests",
    )


@pytest.fixture(scope="session")
def phase2_local_environment(pytestconfig: pytest.Config) -> Phase2LocalEnvironment:
    """Load one validated P2-003 run without logging its generated settings."""

    run_id = pytestconfig.getoption("--phase2-run-id")
    if not run_id:
        pytest.skip("--phase2-run-id is required for Phase 2 cloud integration tests")
    settings = environment.load_connection_settings(Path.cwd(), run_id)
    return Phase2LocalEnvironment(
        database_url=settings["WAREHOUSE_VPC_DATABASE_URL"],
        aws_endpoint_url=settings["WAREHOUSE_VPC_AWS_ENDPOINT_URL"],
        aws_region=settings["WAREHOUSE_VPC_AWS_REGION"],
        object_bucket=settings["WAREHOUSE_VPC_OBJECT_BUCKET"],
        access_key_id=settings["AWS_ACCESS_KEY_ID"],
        secret_access_key=settings["AWS_SECRET_ACCESS_KEY"],
    )


@pytest.fixture
def isolated_phase2_cloud_database_url(
    phase2_local_environment: Phase2LocalEnvironment,
) -> Iterator[str]:
    """Create one disposable P2 schema inside the approved local Docker database."""

    base_url = make_url(phase2_local_environment.database_url)
    if base_url.drivername == "postgresql":
        base_url = base_url.set(drivername="postgresql+psycopg")
    if base_url.drivername != "postgresql+psycopg" or not base_url.host or not base_url.database:
        pytest.fail("P2 local database must identify PostgreSQL")
    schema = f"p2_005_{secrets.token_hex(8)}"
    assert re.fullmatch(r"p2_005_[0-9a-f]{16}", schema)
    admin = sa.create_engine(base_url, poolclass=NullPool, hide_parameters=True)
    with admin.begin() as connection:
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    scoped = base_url.update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield scoped.render_as_string(hide_password=False)
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        admin.dispose()
