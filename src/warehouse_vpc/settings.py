"""Secret-free process settings shared by Phase 1 composition roots."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

_REGION_PATTERN = re.compile(r"^[a-z]{2}(?:-[a-z0-9]+)+-\d+$")


class RuntimeEnvironment(StrEnum):
    """Supported Phase 1 deployment environments."""

    DEVELOPMENT = "development"
    TEST = "test"
    PILOT = "pilot"


class LogLevel(StrEnum):
    """Allowed application log thresholds."""

    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True, slots=True)
class PlatformSettings:
    """Allowlisted, non-secret settings required by Phase 1 process shells."""

    environment: RuntimeEnvironment = RuntimeEnvironment.DEVELOPMENT
    aws_region: str = "us-east-1"
    log_level: LogLevel = LogLevel.INFO

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> PlatformSettings:
        """Load only documented non-secret keys from a supplied environment."""

        source = os.environ if environ is None else environ
        environment_raw = source.get(
            "WAREHOUSE_VPC_ENVIRONMENT",
            RuntimeEnvironment.DEVELOPMENT.value,
        )
        region = source.get("WAREHOUSE_VPC_AWS_REGION", "us-east-1")
        log_level_raw = source.get("WAREHOUSE_VPC_LOG_LEVEL", LogLevel.INFO.value)

        try:
            environment = RuntimeEnvironment(environment_raw)
        except ValueError as error:
            allowed = ", ".join(item.value for item in RuntimeEnvironment)
            raise ValueError(
                f"WAREHOUSE_VPC_ENVIRONMENT must be one of: {allowed}"
            ) from error

        if not _REGION_PATTERN.fullmatch(region):
            raise ValueError("WAREHOUSE_VPC_AWS_REGION must be a valid AWS region name")

        try:
            log_level = LogLevel(log_level_raw.upper())
        except ValueError as error:
            allowed = ", ".join(item.value for item in LogLevel)
            raise ValueError(f"WAREHOUSE_VPC_LOG_LEVEL must be one of: {allowed}") from error

        return cls(
            environment=environment,
            aws_region=region,
            log_level=log_level,
        )
