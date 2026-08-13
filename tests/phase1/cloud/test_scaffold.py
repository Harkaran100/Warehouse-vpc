from warehouse_vpc import cloud
from warehouse_vpc.settings import PlatformSettings, RuntimeEnvironment


def test_cloud_boundary_is_importable() -> None:
    assert cloud.__name__ == "warehouse_vpc.cloud"


def test_cloud_uses_allowlisted_non_secret_settings() -> None:
    settings = PlatformSettings.from_environment(
        {
            "WAREHOUSE_VPC_ENVIRONMENT": "test",
            "WAREHOUSE_VPC_AWS_REGION": "ca-central-1",
            "WAREHOUSE_VPC_LOG_LEVEL": "warning",
            "AWS_SECRET_ACCESS_KEY": "must-not-be-read",
        }
    )

    assert settings.environment is RuntimeEnvironment.TEST
    assert settings.aws_region == "ca-central-1"
    assert not hasattr(settings, "aws_secret_access_key")
