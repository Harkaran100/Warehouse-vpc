import pytest

from warehouse_vpc.settings import LogLevel, PlatformSettings, RuntimeEnvironment


def test_settings_have_lean_development_defaults() -> None:
    settings = PlatformSettings.from_environment({})

    assert settings == PlatformSettings(
        environment=RuntimeEnvironment.DEVELOPMENT,
        aws_region="us-east-1",
        log_level=LogLevel.INFO,
    )


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("WAREHOUSE_VPC_ENVIRONMENT", "production", "must be one of"),
        ("WAREHOUSE_VPC_AWS_REGION", "us east 1", "valid AWS region"),
        ("WAREHOUSE_VPC_LOG_LEVEL", "verbose", "must be one of"),
    ],
)
def test_settings_reject_invalid_values(key: str, value: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PlatformSettings.from_environment({key: value})
