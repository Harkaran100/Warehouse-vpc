"""Explicit serialized Alembic runner for the cloud PostgreSQL schema."""

from __future__ import annotations

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.script.revision import RevisionError
from alembic.util import CommandError

from warehouse_vpc.cloud.database import (
    CloudDatabaseConfig,
    cloud_connection,
    create_cloud_engine,
)

MIGRATION_LOCK_ID = 8_260_071
PACKAGE_CONTAINER = Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = (
    PACKAGE_CONTAINER
    if (PACKAGE_CONTAINER / "alembic.ini").is_file()
    else PACKAGE_CONTAINER.parent
)
ALEMBIC_CONFIG_PATH = REPOSITORY_ROOT / "alembic.ini"
ALEMBIC_SCRIPT_PATH = REPOSITORY_ROOT / "migrations" / "cloud"


class CloudMigrationError(RuntimeError):
    """The reviewed cloud migration chain could not be applied safely."""


def alembic_config() -> Config:
    if not ALEMBIC_CONFIG_PATH.is_file() or not ALEMBIC_SCRIPT_PATH.is_dir():
        raise CloudMigrationError("cloud migration files are unavailable")
    config = Config(str(ALEMBIC_CONFIG_PATH))
    config.set_main_option("script_location", str(ALEMBIC_SCRIPT_PATH))
    return config


def _validate_forward_target(connection: sa.Connection, config: Config, revision: str) -> str:
    """Resolve one known revision and reject branches or backward movement."""

    script = ScriptDirectory.from_config(config)
    current_heads = MigrationContext.configure(connection).get_current_heads()
    if len(current_heads) > 1:
        raise CloudMigrationError("cloud database has multiple migration heads")
    try:
        target = script.get_revision(revision)
        if target is None:
            raise CloudMigrationError("cloud migration revision is unknown")
        if current_heads:
            tuple(script.iterate_revisions(target.revision, current_heads[0]))
    except (CommandError, RevisionError) as error:
        raise CloudMigrationError(
            "cloud migration target must be a known forward revision"
        ) from error
    return target.revision


def upgrade_database(
    database: CloudDatabaseConfig,
    *,
    revision: str = "head",
) -> None:
    """Run the forward-only chain under one PostgreSQL transaction and advisory lock."""

    if not revision or any(character.isspace() for character in revision):
        raise CloudMigrationError("cloud migration revision is invalid")
    engine = create_cloud_engine(database)
    try:
        with cloud_connection(engine, database) as connection, connection.begin():
            connection.execute(
                sa.text("SELECT pg_advisory_xact_lock(:migration_lock_id)"),
                {"migration_lock_id": MIGRATION_LOCK_ID},
            )
            config = alembic_config()
            config.attributes["connection"] = connection
            target = _validate_forward_target(connection, config, revision)
            command.upgrade(config, target)
    except Exception as error:
        if isinstance(error, CloudMigrationError):
            raise
        raise CloudMigrationError("cloud schema migration failed") from error
    finally:
        engine.dispose()


__all__ = [
    "ALEMBIC_CONFIG_PATH",
    "ALEMBIC_SCRIPT_PATH",
    "MIGRATION_LOCK_ID",
    "CloudMigrationError",
    "alembic_config",
    "upgrade_database",
]
