"""Run the reviewed forward-only cloud Alembic chain explicitly."""

from __future__ import annotations

import argparse
import os
import sys

from warehouse_vpc.cloud.database import CloudDatabaseConfig
from warehouse_vpc.cloud.migrations import CloudMigrationError, upgrade_database


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--revision",
        default="head",
        help="reviewed forward revision to apply (default: head)",
    )
    arguments = parser.parse_args()
    database_url = os.environ.get("WAREHOUSE_VPC_DATABASE_URL")
    if not database_url:
        print(
            "cloud migration unavailable: WAREHOUSE_VPC_DATABASE_URL is required", file=sys.stderr
        )
        return 2
    try:
        upgrade_database(
            CloudDatabaseConfig(database_url=database_url),
            revision=arguments.revision,
        )
    except (CloudMigrationError, ValueError):
        print("cloud migration failed; database details withheld", file=sys.stderr)
        return 1
    print(f"cloud migration complete: {arguments.revision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
