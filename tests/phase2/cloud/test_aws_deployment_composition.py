"""Credential-free verification of the P2-026 production composition guards."""

from __future__ import annotations

import http.client
import subprocess
import sys
import urllib.error
from collections.abc import Mapping
from importlib.util import find_spec
from pathlib import Path
from typing import Any, cast

import boto3  # type: ignore[import-untyped]
import pytest
from botocore.exceptions import ClientError, WaiterError  # type: ignore[import-untyped]

from scripts import phase2_aws_environment as environment
from scripts import phase2_aws_package as package
from warehouse_vpc.cloud import deployment


def test_operator_environment_includes_aws_login_credential_provider() -> None:
    assert find_spec("awscrt") is not None


def test_lambda_package_targets_the_python_312_al2023_glibc_baseline() -> None:
    assert package.LAMBDA_PYTHON_PLATFORM == "aarch64-manylinux_2_28"
    requirements = package.LOCK_FILE.read_text(encoding="utf-8").splitlines()
    assert "greenlet==3.5.5" in requirements
    assert "numpy==2.5.1" in requirements
    assert "shapely==2.1.2" in requirements


def test_migration_invocation_outlives_lambda_and_never_retries() -> None:
    config = environment.MIGRATION_INVOKE_CONFIG

    assert config.connect_timeout == 10
    assert config.read_timeout == 330
    assert config.retries == {"mode": "standard", "total_max_attempts": 1}


def test_unsigned_agent_verification_accepts_rejection_but_not_timeout() -> None:
    assert environment.AGENT_REJECTION_ERRORS == (
        http.client.RemoteDisconnected,
        urllib.error.HTTPError,
        urllib.error.URLError,
    )


def test_lambda_source_package_imports_without_repository_fallback(tmp_path: Path) -> None:
    package._copy_application(tmp_path)

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import pathlib, sys; "
                "sys.path.insert(0, str(pathlib.Path.cwd())); "
                "import warehouse_vpc.cloud.deployment; "
                "from warehouse_vpc.cloud.migrations import alembic_config; "
                "alembic_config()"
            ),
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr


class _SecretClient:
    def get_secret_value(self, *, SecretId: str) -> dict[str, str]:
        assert SecretId == "arn:aws:secretsmanager:us-east-1:123456789012:secret:synthetic"
        return {"SecretString": '{"username":"warehouse_vpc","password":"not-logged"}'}


def _deployment_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "AWS_REGION": "us-east-1",
        "WAREHOUSE_VPC_DATABASE_HOST": "database.synthetic.internal",
        "WAREHOUSE_VPC_DATABASE_NAME": "warehouse_vpc",
        "WAREHOUSE_VPC_DATABASE_PORT": "5432",
        "WAREHOUSE_VPC_DATABASE_SECRET_ARN": (
            "arn:aws:secretsmanager:us-east-1:123456789012:secret:synthetic"
        ),
        "WAREHOUSE_VPC_IOT_DATA_ENDPOINT": (
            "synthetic-ats.iot.us-east-1.amazonaws.com"
        ),
        "WAREHOUSE_VPC_AGENT_CREDENTIAL_ROLE_ALIAS_ARN": (
            "arn:aws:iot:us-east-1:123456789012:rolealias/"
            "warehouse-vpc-development-agent-credential"
        ),
        "WAREHOUSE_VPC_AGENT_CREDENTIAL_ROLE_ARN": (
            "arn:aws:iam::123456789012:role/"
            "warehouse-vpc-development-agent-credential"
        ),
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_database_secret_is_resolved_lazily_and_remains_out_of_repr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _deployment_environment(monkeypatch)
    deployment._database_config.cache_clear()

    def client(service_name: str, *, region_name: str) -> _SecretClient:
        assert service_name == "secretsmanager"
        assert region_name == "us-east-1"
        return _SecretClient()

    monkeypatch.setattr(boto3, "client", client)
    config = deployment._database_config()

    assert "not-logged" not in repr(config)
    assert config.database_url.startswith("postgresql+psycopg://warehouse_vpc:")
    deployment._database_config.cache_clear()


def test_iot_data_client_uses_the_account_specific_dual_stack_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def client(service_name: str, **kwargs: object) -> object:
        captured["service_name"] = service_name
        captured.update(kwargs)
        return object()

    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv(
        "WAREHOUSE_VPC_IOT_DATA_ENDPOINT",
        "synthetic-ats.iot.us-east-1.amazonaws.com",
    )
    monkeypatch.setattr(boto3, "client", client)

    deployment._iot_data_client()

    assert captured["service_name"] == "iot-data"
    assert captured["region_name"] == "us-east-1"
    assert captured["endpoint_url"] == (
        "https:" + "//synthetic-ats.iot.us-east-1.amazonaws.com"
    )
    assert "config" not in captured


def test_iot_data_client_rejects_a_generic_or_wrong_region_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    for endpoint in (
        "data-ats.iot.us-east-1.api.aws",
        "synthetic-ats.iot.us-west-2.amazonaws.com",
    ):
        monkeypatch.setenv("WAREHOUSE_VPC_IOT_DATA_ENDPOINT", endpoint)
        with pytest.raises(RuntimeError, match="IoT data endpoint is invalid"):
            deployment._iot_data_client()


def test_deploy_resolves_only_the_account_specific_ats_iot_endpoint() -> None:
    class IotClient:
        def describe_endpoint(self, *, endpointType: str) -> dict[str, str]:
            assert endpointType == "iot:Data-ATS"
            return {
                "endpointAddress": "synthetic-ats.iot.us-east-1.amazonaws.com"
            }

    class Session:
        def client(self, service_name: str) -> IotClient:
            assert service_name == "iot"
            return IotClient()

    session = cast(boto3.Session, Session())
    assert environment._iot_data_endpoint(session) == (
        "synthetic-ats.iot.us-east-1.amazonaws.com"
    )

    class InvalidIotClient(IotClient):
        def describe_endpoint(self, *, endpointType: str) -> dict[str, str]:
            assert endpointType == "iot:Data-ATS"
            return {"endpointAddress": "data-ats.iot.us-east-1.api.aws"}

    class InvalidSession:
        def client(self, service_name: str) -> InvalidIotClient:
            assert service_name == "iot"
            return InvalidIotClient()

    with pytest.raises(environment.EnvironmentGuardError, match="account-specific"):
        environment._iot_data_endpoint(cast(boto3.Session, InvalidSession()))


def test_deploy_resolves_only_the_account_specific_iot_credential_provider() -> None:
    class IotClient:
        endpoint = "synthetic.credentials.iot.us-east-1.amazonaws.com"

        def describe_endpoint(self, *, endpointType: str) -> dict[str, str]:
            assert endpointType == "iot:CredentialProvider"
            return {"endpointAddress": self.endpoint}

    client = IotClient()

    class Session:
        def client(self, service_name: str) -> IotClient:
            assert service_name == "iot"
            return client

    session = cast(boto3.Session, Session())
    assert environment._iot_credential_provider_endpoint(session) == client.endpoint

    client.endpoint = "synthetic.credentials.iot.us-west-2.amazonaws.com"
    with pytest.raises(environment.EnvironmentGuardError, match="credential provider"):
        environment._iot_credential_provider_endpoint(session)


def test_deployment_verification_requires_the_resolved_iot_endpoint_on_ingress() -> None:
    class IotClient:
        def describe_endpoint(self, *, endpointType: str) -> dict[str, str]:
            assert endpointType == "iot:Data-ATS"
            return {
                "endpointAddress": "synthetic-ats.iot.us-east-1.amazonaws.com"
            }

    class LambdaClient:
        endpoint = "synthetic-ats.iot.us-east-1.amazonaws.com"

        def get_function_configuration(self, *, FunctionName: str) -> dict[str, Any]:
            assert FunctionName == "warehouse-vpc-development-agent-ingress"
            return {
                "Environment": {
                    "Variables": {
                        "WAREHOUSE_VPC_IOT_DATA_ENDPOINT": self.endpoint,
                    }
                }
            }

    lambda_client = LambdaClient()

    class Session:
        def client(self, service_name: str) -> object:
            if service_name == "iot":
                return IotClient()
            assert service_name == "lambda"
            return lambda_client

    session = cast(boto3.Session, Session())
    environment._verify_iot_data_endpoint(session)
    lambda_client.endpoint = "data-ats.iot.us-east-1.api.aws"
    with pytest.raises(environment.EnvironmentGuardError, match="agent ingress"):
        environment._verify_iot_data_endpoint(session)


def test_public_human_api_does_not_compose_agent_credential_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def construct(*_: object, **__: object) -> object:
        return object()

    for name in (
        "AdministrationService",
        "AgentHealthService",
        "AgentRequestAuthenticator",
        "AwsIotDeviceShadowStore",
        "AwsSecretsManagerCredentialStore",
        "CameraCredentialService",
        "CameraLocationProfileService",
        "CameraOperationProjectionService",
        "CameraSetupOperationService",
        "CognitoAccessTokenVerifier",
        "CognitoHumanSessionAuthenticator",
        "ConfigurationAcknowledgementService",
        "ConfigurationPublicationService",
        "CloudRepositoryStore",
        "EvidencePlaybackService",
        "FacilitySetupService",
        "InternalUserDirectory",
        "LiveReviewService",
        "LiveShadowConfigurationService",
        "OperationsAdministrationService",
        "ObjectStoreConfig",
        "PairingChallengeService",
        "PlatformHealthService",
        "S3EvidenceObjectStore",
        "AgentTrustLifecycleService",
    ):
        monkeypatch.setattr(deployment, name, construct)
    monkeypatch.setattr(deployment, "_database_config", construct)
    monkeypatch.setattr(deployment, "_cognito_config", construct)
    monkeypatch.setattr(deployment, "_iot_certificate_issuer", construct)
    monkeypatch.setattr(deployment, "create_cognito_status_client", construct)
    monkeypatch.setattr("warehouse_vpc.cloud.deployment.boto3.client", construct)
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("WAREHOUSE_VPC_EVIDENCE_BUCKET", "synthetic-evidence")
    monkeypatch.setenv("WAREHOUSE_VPC_EVIDENCE_KMS_KEY_ARN", "synthetic-kms-key")
    monkeypatch.setenv(
        "WAREHOUSE_VPC_IOT_DATA_ENDPOINT",
        "synthetic-ats.iot.us-east-1.amazonaws.com",
    )

    def create_handler(_authenticator: object, **services: object) -> object:
        captured.update(services)
        return object()

    monkeypatch.setattr(deployment, "create_lambda_handler", create_handler)
    deployment._human_handler.cache_clear()

    deployment._human_handler()

    assert "credential_service" in captured
    assert "credential_delivery_service" not in captured
    deployment._human_handler.cache_clear()


def test_migration_handler_accepts_only_one_forward_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    sentinel = object()
    monkeypatch.setattr(deployment, "_database_config", lambda: sentinel)

    def upgrade(database: object, *, revision: str) -> None:
        assert database is sentinel
        calls.append(revision)

    monkeypatch.setattr(deployment, "upgrade_database", upgrade)
    assert deployment.migration_handler({"revision": "head"}, object()) == {"status": "completed"}
    assert calls == ["head"]
    with pytest.raises(RuntimeError, match="migration request is invalid"):
        deployment.migration_handler({"revision": "head", "extra": True}, object())
    with pytest.raises(TypeError, match="migration request is invalid"):
        deployment.migration_handler({"revision": 1}, object())


def test_mutating_commands_require_their_exact_confirmation() -> None:
    with pytest.raises(environment.EnvironmentGuardError, match="explicit confirmation"):
        environment._confirm(None, "deploy-warehouse-vpc-development")
    with pytest.raises(environment.EnvironmentGuardError, match="explicit confirmation"):
        environment._confirm("deploy", "deploy-warehouse-vpc-development")
    environment._confirm("deploy-warehouse-vpc-development", "deploy-warehouse-vpc-development")


def test_policy_rejects_any_resource_outside_the_reviewed_inventory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    template = tmp_path / "template.json"
    template.write_text(
        '{"Resources":{"Unexpected":{"Type":"AWS::EC2::Instance"}}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(environment, "DEPLOYMENT_TEMPLATE", template)
    monkeypatch.setattr(environment, "_synth", lambda: None)

    with pytest.raises(environment.EnvironmentGuardError, match="unapproved resource type"):
        environment._policy_check()


def test_domain_precheck_requires_the_exact_public_zone_and_issued_coverage() -> None:
    class Route53:
        private = False

        def get_hosted_zone(self, *, Id: str) -> dict[str, Any]:
            assert Id == "Z1234567890ABC"
            return {
                "HostedZone": {
                    "Name": "synthetic.example.",
                    "Config": {"PrivateZone": self.private},
                }
            }

    class Acm:
        def describe_certificate(self, *, CertificateArn: str) -> dict[str, Any]:
            assert CertificateArn.endswith("00000000-0000-0000-0000-000000000000")
            return {
                "Certificate": {
                    "Status": "ISSUED",
                    "DomainName": "*.synthetic.example",
                    "SubjectAlternativeNames": ["*.synthetic.example"],
                }
            }

    route53 = Route53()

    class Session:
        def client(self, service_name: str) -> object:
            if service_name == "route53":
                return route53
            assert service_name == "acm"
            return Acm()

    values = {
        "hosted_zone_id": "Z1234567890ABC",
        "hosted_zone_name": "synthetic.example",
        "certificate_arn": (
            "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"
        ),
        "administration_domain": "admin.synthetic.example",
        "agent_domain": "agent.synthetic.example",
    }

    environment._verify_external_domain_inputs(cast(boto3.Session, Session()), values)
    route53.private = True
    with pytest.raises(environment.EnvironmentGuardError, match="exact owned public zone"):
        environment._verify_external_domain_inputs(cast(boto3.Session, Session()), values)


def test_deployer_assumption_prompts_for_mfa_only_after_access_denied(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Sts:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def assume_role(self, **request: Any) -> dict[str, Any]:
            self.calls.append(request)
            if len(self.calls) == 1:
                raise ClientError(
                    {"Error": {"Code": "AccessDenied", "Message": "MFA required"}},
                    "AssumeRole",
                )
            return {
                "Credentials": {
                    "AccessKeyId": "synthetic-access-key",
                    "SecretAccessKey": "synthetic-secret-key",
                    "SessionToken": "synthetic-session-token",
                }
            }

    sts = Sts()

    class SourceSession:
        def client(self, service_name: str) -> Sts:
            assert service_name in {"cloudformation", "sts"}
            return sts

    monkeypatch.setattr(
        environment,
        "_outputs",
        lambda *_: {
            "DeploymentRoleArn": (
                "arn:aws:iam::123456789012:role/warehouse-vpc-development-deployment"
            )
        },
    )
    monkeypatch.setenv(
        "WAREHOUSE_VPC_MFA_SERIAL_ARN",
        "arn:aws:iam::123456789012:mfa/synthetic-operator",
    )
    monkeypatch.setattr("scripts.phase2_aws_environment.getpass.getpass", lambda _: "123456")
    monkeypatch.setattr("scripts.phase2_aws_environment.boto3.Session", lambda **_: object())
    source = environment.GuardedSession(
        session=cast(boto3.Session, SourceSession()),
        account_id="123456789012",
        caller_arn="arn:aws:iam::123456789012:user/synthetic-operator",
    )

    environment._assume_deployer(source)

    assert len(sts.calls) == 2
    assert "TokenCode" not in sts.calls[0]
    assert sts.calls[1]["TokenCode"] == "123456"


def test_bootstrap_accepts_an_unchanged_reviewed_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class CloudFormation:
        def describe_stacks(self, **_: Any) -> dict[str, Any]:
            return {"Stacks": [{}]}

        def update_stack(self, **_: Any) -> None:
            raise ClientError(
                {
                    "Error": {
                        "Code": "ValidationError",
                        "Message": "No updates are to be performed.",
                    }
                },
                "UpdateStack",
            )

    cloudformation = CloudFormation()

    class SourceSession:
        def client(self, service_name: str) -> CloudFormation:
            assert service_name == "cloudformation"
            return cloudformation

    operator = "arn:aws:iam::123456789012:user/synthetic-operator"
    monkeypatch.setenv("WAREHOUSE_VPC_BOOTSTRAP_OPERATOR_ARN", operator)
    monkeypatch.setattr(environment, "_synth", lambda: None)
    monkeypatch.setattr(environment, "_template_body", lambda _: "{}")
    source = environment.GuardedSession(
        session=cast(boto3.Session, SourceSession()),
        account_id="123456789012",
        caller_arn=operator,
    )

    environment.bootstrap(source, "bootstrap-warehouse-vpc-development")


def test_bootstrap_resolves_the_exact_underlying_signed_in_role() -> None:
    source = environment.GuardedSession(
        session=cast(boto3.Session, object()),
        account_id="123456789012",
        caller_arn=(
            "arn:aws:sts::123456789012:assumed-role/"
            "warehouse-vpc-development-operator/synthetic-session"
        ),
    )

    assert environment._operator_principal(source) == (
        "arn:aws:iam::123456789012:role/warehouse-vpc-development-operator",
        "role",
    )


def test_teardown_retries_after_a_late_access_log_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Waiter:
        calls = 0

        def wait(self, **_: Any) -> None:
            self.calls += 1
            if self.calls == 1:
                raise WaiterError("stack_delete_complete", "late log", {})

    waiter = Waiter()

    class CloudFormation:
        deletes = 0

        def delete_stack(self, **_: Any) -> None:
            self.deletes += 1

        def get_waiter(self, name: str) -> Waiter:
            assert name == "stack_delete_complete"
            return waiter

    cloudformation = CloudFormation()

    class Session:
        def client(self, service_name: str) -> object:
            if service_name == "cloudformation":
                return cloudformation
            assert service_name == "s3"
            return object()

    outputs = {
        "AdministrationAccessLogBucketName": "synthetic-logs",
        "EvidenceBucketName": "synthetic-evidence",
        "WebBucketName": "synthetic-web",
    }
    emptied: list[str] = []
    monkeypatch.setattr(environment, "_assume_deployer", lambda _: Session())
    monkeypatch.setattr(environment, "_outputs", lambda *_: outputs)
    monkeypatch.setattr(
        environment,
        "_empty_versioned_bucket",
        lambda _client, bucket: emptied.append(bucket),
    )
    source = environment.GuardedSession(
        session=cast(boto3.Session, object()),
        account_id="123456789012",
        caller_arn="arn:aws:iam::123456789012:user/synthetic-operator",
    )

    environment.teardown(source, "delete-warehouse-vpc-development")

    assert cloudformation.deletes == 2
    assert emptied == [
        "synthetic-logs",
        "synthetic-evidence",
        "synthetic-web",
        "synthetic-logs",
        "synthetic-evidence",
        "synthetic-web",
    ]


@pytest.mark.parametrize("stack_status", ["ROLLBACK_COMPLETE", "ROLLBACK_FAILED"])
def test_teardown_removes_a_rolled_back_stack_without_output_buckets(
    monkeypatch: pytest.MonkeyPatch,
    stack_status: str,
) -> None:
    class Waiter:
        def wait(self, **_: Any) -> None:
            return None

    class CloudFormation:
        deleted = False

        def describe_stacks(self, **_: Any) -> dict[str, Any]:
            return {"Stacks": [{"StackStatus": stack_status}]}

        def delete_stack(self, **_: Any) -> None:
            self.deleted = True

        def get_waiter(self, name: str) -> Waiter:
            assert name == "stack_delete_complete"
            return Waiter()

    cloudformation = CloudFormation()

    class Session:
        def client(self, service_name: str) -> object:
            if service_name == "cloudformation":
                return cloudformation
            assert service_name == "s3"
            return object()

    monkeypatch.setattr(environment, "_assume_deployer", lambda _: Session())
    monkeypatch.setattr(environment, "_outputs", lambda *_: {})
    source = environment.GuardedSession(
        session=cast(boto3.Session, object()),
        account_id="123456789012",
        caller_arn="arn:aws:iam::123456789012:user/synthetic-operator",
    )

    environment.teardown(source, "delete-warehouse-vpc-development")

    assert cloudformation.deleted


def test_packaging_rejects_dirty_or_noncanonical_source_commits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    responses: dict[tuple[str, ...], str] = {
        ("git", "rev-parse", "HEAD"): "a" * 40,
        ("git", "status", "--porcelain"): " M local-change",
    }

    def run(arguments: list[str], **_: Any) -> str:
        return responses[tuple(arguments)]

    monkeypatch.setattr(package, "_run", run)
    with pytest.raises(package.PackagingError, match="clean reviewed commit"):
        package._source_commit()

    responses[("git", "rev-parse", "HEAD")] = "not-a-commit"
    with pytest.raises(package.PackagingError, match="source commit is unavailable"):
        package._source_commit()


def test_agent_ingress_response_exposes_only_safe_disposition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Result:
        accepted = True
        should_execute = False
        error = None

    class Handler:
        def handle(self, event: Mapping[str, Any]) -> Result:
            assert event == {"synthetic": True}
            return Result()

    monkeypatch.setattr(deployment, "_agent_handler", lambda: Handler())
    assert deployment.agent_ingress_handler({"synthetic": True}, object()) == {
        "accepted": True,
        "should_execute": False,
    }
