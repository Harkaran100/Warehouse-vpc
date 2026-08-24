from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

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
