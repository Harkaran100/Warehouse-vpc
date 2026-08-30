from __future__ import annotations

import pytest
import sqlalchemy as sa

from scripts import cloud_migrate
from warehouse_vpc.cloud.database import CloudDatabaseConfig
from warehouse_vpc.cloud.migrations import CloudMigrationError


def test_cli_requires_explicit_database_url(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("WAREHOUSE_VPC_DATABASE_URL", raising=False)
    monkeypatch.setattr("sys.argv", ["cloud_migrate.py"])

    assert cloud_migrate.main() == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "WAREHOUSE_VPC_DATABASE_URL is required" in output.err


def test_cli_passes_reviewed_revision_without_printing_database_url(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database_url = "postgresql://cloud_user:synthetic-secret@localhost/cloud"
    received: list[tuple[CloudDatabaseConfig, str]] = []

    def record_upgrade(database: CloudDatabaseConfig, *, revision: str = "head") -> None:
        received.append((database, revision))

    monkeypatch.setenv("WAREHOUSE_VPC_DATABASE_URL", database_url)
    monkeypatch.setattr("sys.argv", ["cloud_migrate.py", "--revision", "p1_007_002"])
    monkeypatch.setattr(cloud_migrate, "upgrade_database", record_upgrade)

    assert cloud_migrate.main() == 0
    output = capsys.readouterr()
    assert output.out == "cloud migration complete: p1_007_002\n"
    assert output.err == ""
    assert received[0][1] == "p1_007_002"
    assert "synthetic-secret" not in output.out + output.err


def test_cli_returns_safe_failure_without_database_details(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database_url = "postgresql://cloud_user:synthetic-secret@localhost/cloud"

    def fail_upgrade(database: CloudDatabaseConfig, *, revision: str = "head") -> None:
        del database, revision
        raise CloudMigrationError("internal database detail")

    monkeypatch.setenv("WAREHOUSE_VPC_DATABASE_URL", database_url)
    monkeypatch.setattr("sys.argv", ["cloud_migrate.py"])
    monkeypatch.setattr(cloud_migrate, "upgrade_database", fail_upgrade)

    assert cloud_migrate.main() == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "cloud migration failed; database details withheld\n"
    assert "synthetic-secret" not in output.err
    assert "internal database detail" not in output.err


def test_cli_applies_real_migration_without_exposing_connection_url(
    isolated_cloud_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("WAREHOUSE_VPC_DATABASE_URL", isolated_cloud_database_url)
    monkeypatch.setattr("sys.argv", ["cloud_migrate.py"])

    assert cloud_migrate.main() == 0
    output = capsys.readouterr()
    assert output.out == "cloud migration complete: head\n"
    assert "Running upgrade  -> p1_007_001" in output.err
    assert "p1_007_002 -> p1_007_003" in output.err
    assert "p1_007_003 -> p1_010_001" in output.err
    assert "p1_010_001 -> p1_011_001" in output.err
    assert "p1_011_001 -> p1_019_001" in output.err
    assert "p1_019_001 -> p1_021_001" in output.err
    assert "p1_021_001 -> p1_022_001" in output.err
    assert "p1_022_001 -> p1_023_001" in output.err
    assert "p1_023_001 -> p1_025_001" in output.err
    assert "p1_025_001 -> p1_026_001" in output.err
    assert "p1_026_001 -> p1_027_001" in output.err
    assert "p1_027_001 -> p1_028_001" in output.err
    assert "p1_028_001 -> p1_029_001" in output.err
    assert "p1_029_001 -> p1_030_001" in output.err
    assert "p1_030_001 -> p1_031_001" in output.err
    assert "p1_031_001 -> p1_034_001" in output.err
    assert "p1_034_001 -> p1_036a_001" in output.err
    assert "p1_036a_001 -> p1_039_001" in output.err
    assert "p1_039_001 -> p2_005_001" in output.err
    assert "p2_005_001 -> p2_006_001" in output.err
    assert "p2_006_001 -> p2_007_001" in output.err
    assert "p2_007_001 -> p2_008_001" in output.err
    assert "p2_008_001 -> p2_016_001" in output.err
    assert "p2_016_001 -> p2_017_001" in output.err
    assert "p2_017_001 -> p2_018_001" in output.err
    assert "p2_018_001 -> p2_025_001" in output.err
    assert "p2_025_001 -> p2_028_001" in output.err
    assert isolated_cloud_database_url not in output.out + output.err

    engine = sa.create_engine(isolated_cloud_database_url)
    try:
        with engine.connect() as connection:
            assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == (
                "p2_028_001"
            )
    finally:
        engine.dispose()
