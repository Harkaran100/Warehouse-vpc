from __future__ import annotations

import os
import re
import secrets
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import NullPool

from warehouse_vpc.cloud.dev_environment import (
    _load_bound_env,
    _load_json,
    resolve_run_directory,
    validate_manifest,
    validate_run_id,
)

_TEST_SCHEMA_PATTERN = re.compile(r"^p1_007_[0-9a-f]{16}$")


@dataclass(frozen=True, slots=True)
class Phase1AwsTestEnvironment:
    endpoint_url: str
    region: str
    bucket: str
    access_key_id: str = field(repr=False)
    secret_access_key: str = field(repr=False)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--phase1-run-id",
        help="validated P1-006 local environment supplying the PostgreSQL test URL",
    )


def _test_database_url(pytestconfig: pytest.Config) -> URL:
    value = os.environ.get("WAREHOUSE_VPC_TEST_DATABASE_URL")
    run_id = pytestconfig.getoption("--phase1-run-id")
    if not value and run_id:
        validated_run_id = validate_run_id(run_id)
        repository = Path.cwd().resolve()
        run_directory = resolve_run_directory(repository, validated_run_id)
        manifest = _load_json(run_directory / "manifest.json")
        validate_manifest(manifest, validated_run_id)
        if manifest.get("status") != "ready":
            pytest.fail("selected P1-006 environment is not ready")
        _, settings = _load_bound_env(
            run_directory / "connection.env",
            manifest.get("connection_env_sha256"),
        )
        value = settings.get("WAREHOUSE_VPC_DATABASE_URL")
    if not value:
        pytest.skip(
            "WAREHOUSE_VPC_TEST_DATABASE_URL or --phase1-run-id is required "
            "for cloud database tests"
        )
    url = make_url(value)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
        pytest.fail("WAREHOUSE_VPC_TEST_DATABASE_URL must identify a PostgreSQL test database")
    return url


@pytest.fixture(scope="session")
def phase1_aws_environment(pytestconfig: pytest.Config) -> Phase1AwsTestEnvironment:
    """Load only the synthetic, run-scoped AWS emulator settings without logging secrets."""

    run_id = pytestconfig.getoption("--phase1-run-id")
    if not run_id:
        pytest.skip("--phase1-run-id is required for AWS emulator integration tests")
    validated_run_id = validate_run_id(run_id)
    repository = Path.cwd().resolve()
    run_directory = resolve_run_directory(repository, validated_run_id)
    manifest = _load_json(run_directory / "manifest.json")
    validate_manifest(manifest, validated_run_id)
    if manifest.get("status") != "ready":
        pytest.fail("selected P1-006 environment is not ready")
    _, settings = _load_bound_env(
        run_directory / "connection.env",
        manifest.get("connection_env_sha256"),
    )
    required = {
        "WAREHOUSE_VPC_AWS_ENDPOINT_URL",
        "WAREHOUSE_VPC_AWS_REGION",
        "WAREHOUSE_VPC_OBJECT_BUCKET",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    }
    if not required.issubset(settings) or any(not settings[key] for key in required):
        pytest.fail("selected P1-006 environment has incomplete AWS settings")
    return Phase1AwsTestEnvironment(
        endpoint_url=settings["WAREHOUSE_VPC_AWS_ENDPOINT_URL"],
        region=settings["WAREHOUSE_VPC_AWS_REGION"],
        bucket=settings["WAREHOUSE_VPC_OBJECT_BUCKET"],
        access_key_id=settings["AWS_ACCESS_KEY_ID"],
        secret_access_key=settings["AWS_SECRET_ACCESS_KEY"],
    )


@pytest.fixture
def isolated_cloud_database_url(pytestconfig: pytest.Config) -> Iterator[str]:
    """Create one isolated PostgreSQL schema without exposing its credential."""

    base_url = _test_database_url(pytestconfig)
    schema = f"p1_007_{secrets.token_hex(8)}"
    assert _TEST_SCHEMA_PATTERN.fullmatch(schema)
    admin = sa.create_engine(base_url, poolclass=NullPool, hide_parameters=True)
    with admin.begin() as connection:
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    scoped_url = base_url.update_query_dict({"options": f"-csearch_path={schema}"})
    try:
        yield scoped_url.render_as_string(hide_password=False)
    finally:
        with admin.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        admin.dispose()
