"""Guarded bootstrap, deploy, verify, and teardown for the P2 AWS environment."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import http.client
import json
import mimetypes
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, cast

import boto3  # type: ignore[import-untyped]
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.exceptions import (  # type: ignore[import-untyped]
    BotoCoreError,
    ClientError,
    WaiterError,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BUILD_ROOT = REPOSITORY_ROOT / "build" / "phase2-aws"
CDK_OUTPUT = REPOSITORY_ROOT / "infra" / "cdk.out"
BOOTSTRAP_TEMPLATE = CDK_OUTPUT / "WarehouseVpcPhase2DeploymentBootstrap.template.json"
DEPLOYMENT_TEMPLATE = CDK_OUTPUT / "WarehouseVpcPhase2Development.template.json"
BOOTSTRAP_STACK = "warehouse-vpc-phase2-deployment-bootstrap"
DEPLOYMENT_STACK = "warehouse-vpc-development"
REGION = "us-east-1"
REQUIRED_TAGS = {
    "warehouse-vpc:environment": "development",
    "warehouse-vpc:owner": "warehouse-vpc",
    "warehouse-vpc:phase": "phase-2",
}
ACCOUNT_PATTERN = re.compile(r"^[0-9]{12}$")
COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")
IOT_DATA_ENDPOINT_PATTERN = re.compile(
    r"^[a-z0-9]+-ats\.iot\.us-east-1\.amazonaws\.com$"
)
IOT_CREDENTIAL_PROVIDER_ENDPOINT_PATTERN = re.compile(
    r"^[a-z0-9]+\.credentials\.iot\.us-east-1\.amazonaws\.com$"
)
AGENT_REJECTION_ERRORS = (
    http.client.RemoteDisconnected,
    urllib.error.HTTPError,
    urllib.error.URLError,
)
MIGRATION_INVOKE_CONFIG = Config(
    connect_timeout=10,
    read_timeout=330,
    retries={"mode": "standard", "total_max_attempts": 1},
)
FORBIDDEN_TYPES = {
    "AWS::EC2::InternetGateway",
    "AWS::EC2::NatGateway",
}
APPROVED_RESOURCE_TYPES = {
    "AWS::ApiGateway::BasePathMapping",
    "AWS::ApiGateway::Deployment",
    "AWS::ApiGateway::DomainName",
    "AWS::ApiGateway::Method",
    "AWS::ApiGateway::Resource",
    "AWS::ApiGateway::RestApi",
    "AWS::ApiGateway::Stage",
    "AWS::ApiGatewayV2::Api",
    "AWS::ApiGatewayV2::Integration",
    "AWS::ApiGatewayV2::Route",
    "AWS::ApiGatewayV2::Stage",
    "AWS::CloudFront::Distribution",
    "AWS::CloudFront::OriginAccessControl",
    "AWS::CloudWatch::Alarm",
    "AWS::CloudWatch::Dashboard",
    "AWS::Cognito::UserPool",
    "AWS::Cognito::UserPoolClient",
    "AWS::EC2::EgressOnlyInternetGateway",
    "AWS::EC2::Route",
    "AWS::EC2::RouteTable",
    "AWS::EC2::SecurityGroup",
    "AWS::EC2::SecurityGroupEgress",
    "AWS::EC2::SecurityGroupIngress",
    "AWS::EC2::Subnet",
    "AWS::EC2::SubnetRouteTableAssociation",
    "AWS::EC2::VPC",
    "AWS::EC2::VPCCidrBlock",
    "AWS::EC2::VPCEndpoint",
    "AWS::IAM::Policy",
    "AWS::IAM::Role",
    "AWS::IoT::RoleAlias",
    "AWS::IoT::TopicRule",
    "AWS::KMS::Alias",
    "AWS::KMS::Key",
    "AWS::Lambda::Function",
    "AWS::Lambda::Permission",
    "AWS::Logs::LogGroup",
    "AWS::RDS::DBCluster",
    "AWS::RDS::DBInstance",
    "AWS::RDS::DBSubnetGroup",
    "AWS::Route53::RecordSet",
    "AWS::S3::Bucket",
    "AWS::S3::BucketPolicy",
    "AWS::SNS::Topic",
    "AWS::SecretsManager::Secret",
    "AWS::SecretsManager::SecretTargetAttachment",
}


class EnvironmentGuardError(RuntimeError):
    """The requested AWS operation did not pass its fail-closed guard."""


@dataclass(frozen=True, slots=True)
class GuardedSession:
    session: boto3.Session
    account_id: str
    caller_arn: str


def _fail(message: str) -> NoReturn:
    raise EnvironmentGuardError(message)


def _run(arguments: list[str], *, environment: dict[str, str] | None = None) -> None:
    subprocess.run(arguments, cwd=REPOSITORY_ROOT, env=environment, check=True)


def _guard_source_session(profile: str) -> GuardedSession:
    expected_account = os.environ.get("WAREHOUSE_VPC_EXPECTED_AWS_ACCOUNT_ID", "").strip()
    if ACCOUNT_PATTERN.fullmatch(expected_account) is None:
        _fail("WAREHOUSE_VPC_EXPECTED_AWS_ACCOUNT_ID must contain the private 12-digit account ID")
    session = boto3.Session(profile_name=profile, region_name=REGION)
    identity = session.client("sts").get_caller_identity()
    account_id = identity.get("Account")
    caller_arn = identity.get("Arn")
    if account_id != expected_account or not isinstance(caller_arn, str):
        _fail("the active AWS identity does not match the designated development account")
    if caller_arn.endswith(":root"):
        _fail("root credentials are prohibited")
    if session.region_name != REGION:
        _fail("the active region is not us-east-1")
    return GuardedSession(session=session, account_id=expected_account, caller_arn=caller_arn)


def _outputs(client: BaseClient, stack_name: str) -> dict[str, str]:
    response = client.describe_stacks(StackName=stack_name)
    stacks = response.get("Stacks", [])
    if len(stacks) != 1:
        _fail("the exact stack could not be resolved")
    return {
        str(item["OutputKey"]): str(item["OutputValue"])
        for item in stacks[0].get("Outputs", [])
        if "OutputKey" in item and "OutputValue" in item
    }


def _assume_deployer(source: GuardedSession) -> boto3.Session:
    bootstrap = _outputs(source.session.client("cloudformation"), BOOTSTRAP_STACK)
    role_arn = bootstrap.get("DeploymentRoleArn")
    if not role_arn:
        _fail("the scoped deployment role is unavailable")
    sts = source.session.client("sts")
    request = {
        "RoleArn": role_arn,
        "RoleSessionName": "warehouse-vpc-p2-controlled-deploy",
        "DurationSeconds": 3600,
    }
    try:
        response = sts.assume_role(**request)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "AccessDenied":
            raise
        serial_arn = os.environ.get("WAREHOUSE_VPC_MFA_SERIAL_ARN", "").strip()
        serial_pattern = re.compile(
            rf"^arn:aws:iam::{source.account_id}:mfa/[A-Za-z0-9+=,.@_/-]{{1,128}}$"
        )
        if serial_pattern.fullmatch(serial_arn) is None:
            _fail("role assumption requires MFA context or a private WAREHOUSE_VPC_MFA_SERIAL_ARN")
        token = getpass.getpass("MFA code: ").strip()
        if re.fullmatch(r"[0-9]{6}", token) is None:
            _fail("the MFA code must contain exactly six digits")
        response = sts.assume_role(**request, SerialNumber=serial_arn, TokenCode=token)
    credentials = response["Credentials"]
    return boto3.Session(
        aws_access_key_id=credentials["AccessKeyId"],
        aws_secret_access_key=credentials["SecretAccessKey"],
        aws_session_token=credentials["SessionToken"],
        region_name=REGION,
    )


def _confirm(actual: str | None, expected: str) -> None:
    if actual != expected:
        _fail(f"explicit confirmation '{expected}' is required")


def _synth(environment: dict[str, str] | None = None) -> None:
    merged = os.environ.copy()
    if environment:
        merged.update(environment)
    _run(["npm", "run", "synth", "--workspace", "@warehouse-vpc/infra"], environment=merged)


def _policy_check() -> dict[str, int]:
    _synth()
    template = json.loads(DEPLOYMENT_TEMPLATE.read_text(encoding="utf-8"))
    resources = cast(dict[str, dict[str, Any]], template["Resources"])
    counts: dict[str, int] = {}
    for resource in resources.values():
        resource_type = str(resource["Type"])
        counts[resource_type] = counts.get(resource_type, 0) + 1
        if resource_type not in APPROVED_RESOURCE_TYPES:
            _fail(f"unapproved resource type: {resource_type}")
        if resource_type in FORBIDDEN_TYPES:
            _fail(f"forbidden resource type: {resource_type}")
        if resource_type == "AWS::EC2::VPCEndpoint":
            properties = resource.get("Properties", {})
            if properties.get("VpcEndpointType") != "Gateway":
                _fail("only the S3 gateway endpoint is allowed")
            service_name = properties.get("ServiceName")
            if service_name != {
                "Fn::Join": ["", ["com.amazonaws.", {"Ref": "AWS::Region"}, ".s3"]]
            }:
                _fail("only the S3 gateway endpoint is allowed")
        if (
            resource_type == "AWS::RDS::DBInstance"
            and resource.get("Properties", {}).get("PubliclyAccessible") is not False
        ):
            _fail("the database must remain private")
    if counts.get("AWS::RDS::DBCluster") != 1 or counts.get("AWS::Lambda::Function") != 5:
        _fail("the required deployment composition is incomplete")
    return counts


def _template_body(path: Path) -> str:
    body = path.read_text(encoding="utf-8")
    if len(body.encode("utf-8")) > 51_200:
        _fail("bootstrap template exceeds the direct CloudFormation limit")
    return body


def _operator_principal(source: GuardedSession) -> tuple[str, str]:
    user_prefix = f"arn:aws:iam::{source.account_id}:user/"
    role_prefix = f"arn:aws:iam::{source.account_id}:role/"
    assumed_role_prefix = f"arn:aws:sts::{source.account_id}:assumed-role/"
    if source.caller_arn.startswith(user_prefix):
        return source.caller_arn, "user"
    if source.caller_arn.startswith(role_prefix):
        return source.caller_arn, "role"
    if source.caller_arn.startswith(assumed_role_prefix):
        resource = source.caller_arn.removeprefix(assumed_role_prefix)
        role_name, separator, session_name = resource.partition("/")
        if separator and role_name and session_name and "/" not in role_name:
            return f"arn:aws:iam::{source.account_id}:role/{role_name}", "role"
    _fail("the active AWS identity is not an exact IAM user or signed-in role")


def bootstrap(source: GuardedSession, confirmation: str | None) -> None:
    _confirm(confirmation, "bootstrap-warehouse-vpc-development")
    operator_arn = os.environ.get("WAREHOUSE_VPC_BOOTSTRAP_OPERATOR_ARN", "").strip()
    expected_operator, operator_kind = _operator_principal(source)
    if operator_arn != expected_operator:
        _fail(
            "WAREHOUSE_VPC_BOOTSTRAP_OPERATOR_ARN must exactly match the active "
            "user or underlying signed-in role"
        )
    _synth()
    cloudformation = source.session.client("cloudformation")
    parameters = [
        {"ParameterKey": "BootstrapOperatorArn", "ParameterValue": operator_arn},
        {"ParameterKey": "BootstrapOperatorKind", "ParameterValue": operator_kind},
    ]
    common = {
        "StackName": BOOTSTRAP_STACK,
        "TemplateBody": _template_body(BOOTSTRAP_TEMPLATE),
        "Parameters": parameters,
        "Capabilities": ["CAPABILITY_NAMED_IAM"],
        "Tags": [{"Key": key, "Value": value} for key, value in REQUIRED_TAGS.items()],
    }
    try:
        cloudformation.describe_stacks(StackName=BOOTSTRAP_STACK)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ValidationError":
            raise
        cloudformation.create_stack(**common, OnFailure="DELETE")
        waiter = cloudformation.get_waiter("stack_create_complete")
    else:
        try:
            cloudformation.update_stack(**common)
        except ClientError as error:
            detail = error.response.get("Error", {})
            if detail.get("Code") != "ValidationError" or "No updates" not in str(
                detail.get("Message", "")
            ):
                raise
            print(json.dumps({"bootstrap": "unchanged", "region": REGION}, sort_keys=True))
            return
        waiter = cloudformation.get_waiter("stack_update_complete")
    waiter.wait(StackName=BOOTSTRAP_STACK, WaiterConfig={"Delay": 10, "MaxAttempts": 120})
    print(json.dumps({"bootstrap": "complete", "region": REGION}, sort_keys=True))


def _manifest() -> tuple[dict[str, str], Path, Path]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if COMMIT_PATTERN.fullmatch(commit) is None:
        _fail("source commit is unavailable")
    if subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=REPOSITORY_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip():
        _fail("deployment requires the exact clean reviewed commit")
    path = BUILD_ROOT / commit / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("source_commit") != commit:
        _fail("artifact manifest does not match the source commit")
    application = REPOSITORY_ROOT / manifest["application_zip"]
    web = REPOSITORY_ROOT / manifest["web_zip"]
    for artifact, digest_key in (
        (application, "application_sha256"),
        (web, "web_sha256"),
    ):
        if hashlib.sha256(artifact.read_bytes()).hexdigest() != manifest.get(digest_key):
            _fail("artifact digest verification failed")
    return manifest, application, web


def _put_versioned(s3: BaseClient, bucket: str, key: str, source: Path) -> str:
    response = s3.put_object(Bucket=bucket, Key=key, Body=source.read_bytes())
    version = response.get("VersionId")
    if not isinstance(version, str) or not version:
        _fail("immutable artifact version was not returned")
    return version


def _iot_data_endpoint(session: boto3.Session) -> str:
    response = session.client("iot").describe_endpoint(endpointType="iot:Data-ATS")
    endpoint = response.get("endpointAddress")
    if not isinstance(endpoint, str) or IOT_DATA_ENDPOINT_PATTERN.fullmatch(endpoint) is None:
        _fail("the account-specific AWS IoT data endpoint is unavailable")
    return endpoint


def _iot_credential_provider_endpoint(session: boto3.Session) -> str:
    response = session.client("iot").describe_endpoint(
        endpointType="iot:CredentialProvider"
    )
    endpoint = response.get("endpointAddress")
    if (
        not isinstance(endpoint, str)
        or IOT_CREDENTIAL_PROVIDER_ENDPOINT_PATTERN.fullmatch(endpoint) is None
    ):
        _fail("the account-specific AWS IoT credential provider is unavailable")
    return endpoint


def _verify_iot_data_endpoint(session: boto3.Session) -> None:
    expected = _iot_data_endpoint(session)
    response = session.client("lambda").get_function_configuration(
        FunctionName="warehouse-vpc-development-agent-ingress"
    )
    environment = response.get("Environment", {}).get("Variables", {})
    if environment.get("WAREHOUSE_VPC_IOT_DATA_ENDPOINT") != expected:
        _fail("the agent ingress does not use the account-specific AWS IoT data endpoint")


def _external_domain_inputs(account_id: str) -> dict[str, str]:
    names = {
        "WAREHOUSE_VPC_ADMINISTRATION_DOMAIN": "administration_domain",
        "WAREHOUSE_VPC_AGENT_DOMAIN": "agent_domain",
        "WAREHOUSE_VPC_CERTIFICATE_ARN": "certificate_arn",
        "WAREHOUSE_VPC_HOSTED_ZONE_ID": "hosted_zone_id",
        "WAREHOUSE_VPC_HOSTED_ZONE_NAME": "hosted_zone_name",
    }
    values = {target: os.environ.get(source, "").strip() for source, target in names.items()}
    zone = values["hosted_zone_name"].rstrip(".").lower()
    administration = values["administration_domain"].rstrip(".").lower()
    agent = values["agent_domain"].rstrip(".").lower()
    if not zone or administration == agent:
        _fail("distinct administration and agent DNS names are required")
    if not administration.endswith(f".{zone}") or not agent.endswith(f".{zone}"):
        _fail("both service DNS names must belong to the approved hosted zone")
    certificate_pattern = re.compile(
        rf"^arn:aws:acm:{REGION}:{account_id}:certificate/[0-9a-f-]{{36}}$"
    )
    if certificate_pattern.fullmatch(values["certificate_arn"]) is None:
        _fail("the ACM certificate must be an exact certificate in the development account")
    if re.fullmatch(r"^Z[A-Z0-9]{10,31}$", values["hosted_zone_id"]) is None:
        _fail("the hosted-zone ID is invalid")
    values["hosted_zone_name"] = zone
    values["administration_domain"] = administration
    values["agent_domain"] = agent
    return values


def _certificate_covers(hostname: str, names: set[str]) -> bool:
    if hostname in names:
        return True
    labels = hostname.split(".")
    return any(
        candidate.startswith("*.")
        and hostname.endswith(candidate[1:])
        and len(labels) == len(candidate.split("."))
        for candidate in names
    )


def _verify_external_domain_inputs(session: boto3.Session, values: dict[str, str]) -> None:
    zone = session.client("route53").get_hosted_zone(Id=values["hosted_zone_id"])["HostedZone"]
    actual_zone = str(zone.get("Name", "")).rstrip(".").lower()
    private_zone = bool(zone.get("Config", {}).get("PrivateZone", False))
    if actual_zone != values["hosted_zone_name"] or private_zone:
        _fail("the hosted zone must be the exact owned public zone")

    certificate = session.client("acm").describe_certificate(
        CertificateArn=values["certificate_arn"]
    )["Certificate"]
    if certificate.get("Status") != "ISSUED":
        _fail("the ACM certificate must be issued")
    names = {
        str(name).rstrip(".").lower()
        for name in (
            certificate.get("DomainName"),
            *certificate.get("SubjectAlternativeNames", []),
        )
        if isinstance(name, str)
    }
    if not all(
        _certificate_covers(values[key], names) for key in ("administration_domain", "agent_domain")
    ):
        _fail("the ACM certificate must cover both approved service names")


def _wait_change_set(client: BaseClient, name: str) -> None:
    for _ in range(120):
        result = client.describe_change_set(ChangeSetName=name, StackName=DEPLOYMENT_STACK)
        status = result.get("Status")
        if status == "CREATE_COMPLETE":
            return
        if status == "FAILED":
            reason = str(result.get("StatusReason", ""))
            if "didn't contain changes" in reason:
                return
            _fail("the deployment change set failed review")
        time.sleep(5)
    _fail("the deployment change set did not become reviewable")


def _deploy_stack(session: boto3.Session, template_url: str, execution_role: str) -> bool:
    client = session.client("cloudformation")
    try:
        client.describe_stacks(StackName=DEPLOYMENT_STACK)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ValidationError":
            raise
        change_type = "CREATE"
    else:
        change_type = "UPDATE"
    change_name = f"warehouse-vpc-{int(time.time())}"
    client.create_change_set(
        StackName=DEPLOYMENT_STACK,
        ChangeSetName=change_name,
        ChangeSetType=change_type,
        TemplateURL=template_url,
        RoleARN=execution_role,
        Capabilities=["CAPABILITY_NAMED_IAM"],
        Description="Reviewed immutable P2 controlled development deployment",
        Tags=[{"Key": key, "Value": value} for key, value in REQUIRED_TAGS.items()],
    )
    _wait_change_set(client, change_name)
    change = client.describe_change_set(ChangeSetName=change_name, StackName=DEPLOYMENT_STACK)
    if not change.get("Changes"):
        client.delete_change_set(ChangeSetName=change_name, StackName=DEPLOYMENT_STACK)
        return False
    client.execute_change_set(ChangeSetName=change_name, StackName=DEPLOYMENT_STACK)
    waiter_name = "stack_create_complete" if change_type == "CREATE" else "stack_update_complete"
    client.get_waiter(waiter_name).wait(
        StackName=DEPLOYMENT_STACK, WaiterConfig={"Delay": 15, "MaxAttempts": 160}
    )
    return True


def _upload_web(session: boto3.Session, archive: Path, outputs: dict[str, str]) -> None:
    bucket = outputs["WebBucketName"]
    s3 = session.client("s3")
    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-p2-web-") as temporary:
        root = Path(temporary)
        with zipfile.ZipFile(archive) as web_zip:
            web_zip.extractall(root)
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            cache_control = (
                "no-cache" if path.suffix == ".html" else "public,max-age=31536000,immutable"
            )
            s3.put_object(
                Bucket=bucket,
                Key=path.relative_to(root).as_posix(),
                Body=path.read_bytes(),
                ContentType=content_type,
                CacheControl=cache_control,
            )
    runtime = {
        "clientId": outputs["HumanUserPoolClientId"],
        "region": REGION,
        "userPoolId": outputs["HumanUserPoolId"],
    }
    s3.put_object(
        Bucket=bucket,
        Key="runtime-config.json",
        Body=(json.dumps(runtime, separators=(",", ":"), sort_keys=True) + "\n").encode(),
        ContentType="application/json",
        CacheControl="no-store",
    )
    session.client("cloudfront").create_invalidation(
        DistributionId=outputs["AdministrationDistributionId"],
        InvalidationBatch={
            "CallerReference": f"p2-{int(time.time())}",
            "Paths": {"Quantity": 1, "Items": ["/*"]},
        },
    )


def deploy(source: GuardedSession, confirmation: str | None) -> None:
    _confirm(confirmation, "deploy-warehouse-vpc-development")
    counts = _policy_check()
    manifest, application, web = _manifest()
    commit = manifest["source_commit"]
    session = _assume_deployer(source)
    iot_data_endpoint = _iot_data_endpoint(session)
    iot_credential_provider_endpoint = _iot_credential_provider_endpoint(session)
    domain_inputs = _external_domain_inputs(source.account_id)
    _verify_external_domain_inputs(session, domain_inputs)
    bootstrap_outputs = _outputs(source.session.client("cloudformation"), BOOTSTRAP_STACK)
    bucket = bootstrap_outputs["ArtifactBucketName"]
    s3 = session.client("s3")
    application_key = f"phase2/{commit}/application.zip"
    version = _put_versioned(s3, bucket, application_key, application)
    synth_environment = {
        "WAREHOUSE_VPC_ADMINISTRATION_DOMAIN": domain_inputs["administration_domain"],
        "WAREHOUSE_VPC_AGENT_DOMAIN": domain_inputs["agent_domain"],
        "WAREHOUSE_VPC_ARTIFACT_BUCKET": bucket,
        "WAREHOUSE_VPC_ARTIFACT_COMMIT": commit,
        "WAREHOUSE_VPC_APPLICATION_ARTIFACT_KEY": application_key,
        "WAREHOUSE_VPC_APPLICATION_ARTIFACT_VERSION": version,
        "WAREHOUSE_VPC_CERTIFICATE_ARN": domain_inputs["certificate_arn"],
        "WAREHOUSE_VPC_DEPLOYMENT_BOUNDARY_ARN": bootstrap_outputs["DeploymentBoundaryArn"],
        "WAREHOUSE_VPC_HOSTED_ZONE_ID": domain_inputs["hosted_zone_id"],
        "WAREHOUSE_VPC_HOSTED_ZONE_NAME": domain_inputs["hosted_zone_name"],
        "WAREHOUSE_VPC_IOT_CREDENTIAL_PROVIDER_ENDPOINT": iot_credential_provider_endpoint,
        "WAREHOUSE_VPC_IOT_DATA_ENDPOINT": iot_data_endpoint,
    }
    _synth(synth_environment)
    template_key = f"phase2/{commit}/template.json"
    _put_versioned(s3, bucket, template_key, DEPLOYMENT_TEMPLATE)
    template_url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": template_key}, ExpiresIn=3600
    )
    changed = _deploy_stack(session, template_url, bootstrap_outputs["ExecutionRoleArn"])
    outputs = _outputs(session.client("cloudformation"), DEPLOYMENT_STACK)
    migration = session.client("lambda", config=MIGRATION_INVOKE_CONFIG).invoke(
        FunctionName=outputs["DatabaseMigrationFunction"],
        InvocationType="RequestResponse",
        Payload=b'{"revision":"head"}',
    )
    if migration.get("FunctionError"):
        _fail("the serialized database migration failed")
    _upload_web(session, web, outputs)
    print(
        json.dumps(
            {
                "changed": changed,
                "deployment": "complete",
                "resource_type_count": len(counts),
                "source_commit": commit,
            },
            sort_keys=True,
        )
    )


def verify(source: GuardedSession) -> None:
    session = _assume_deployer(source)
    _verify_iot_data_endpoint(session)
    cloudformation = session.client("cloudformation")
    response = cloudformation.describe_stacks(StackName=DEPLOYMENT_STACK)["Stacks"][0]
    if response["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE"}:
        _fail("the development stack is not complete")
    tags = {item["Key"]: item["Value"] for item in response.get("Tags", [])}
    if any(tags.get(key) != value for key, value in REQUIRED_TAGS.items()):
        _fail("the development stack tags are incomplete")
    resources = cloudformation.list_stack_resources(StackName=DEPLOYMENT_STACK)[
        "StackResourceSummaries"
    ]
    types = [item["ResourceType"] for item in resources]
    if any(resource_type in FORBIDDEN_TYPES for resource_type in types):
        _fail("a forbidden fixed-cost network resource exists")
    endpoint_ids = [
        item["PhysicalResourceId"]
        for item in resources
        if item["ResourceType"] == "AWS::EC2::VPCEndpoint"
    ]
    endpoints = session.client("ec2").describe_vpc_endpoints(VpcEndpointIds=endpoint_ids)[
        "VpcEndpoints"
    ]
    if len(endpoints) != 1 or endpoints[0].get("VpcEndpointType") != "Gateway":
        _fail("the endpoint inventory is not the approved S3 gateway only")
    outputs = _outputs(cloudformation, DEPLOYMENT_STACK)
    request = urllib.request.Request(outputs["AdministrationUrl"] + "/api/v1/session")
    try:
        urllib.request.urlopen(request, timeout=10)
    except urllib.error.HTTPError as error:
        if error.code != 401:
            _fail("the unauthenticated API canary returned an unexpected result")
    else:
        _fail("the session route did not reject an unauthenticated request")
    agent_request = urllib.request.Request(
        outputs["AgentCredentialUrl"]
        + "/api/v1/agent/certificates/"
        + ("0" * 64)
        + "/credential-delivery",
        data=b"{}",
        method="POST",
    )
    try:
        urllib.request.urlopen(agent_request, timeout=10)
    except AGENT_REJECTION_ERRORS:
        pass
    else:
        _fail("the agent credential route did not reject an unsigned request")
    if (
        outputs.get("AgentCredentialProviderEndpoint")
        != _iot_credential_provider_endpoint(session)
        or outputs.get("AgentCredentialRoleAliasName")
        != "warehouse-vpc-development-agent-credential"
    ):
        _fail("the agent credential provider configuration is inconsistent")
    print(
        json.dumps(
            {
                "deployment": "verified",
                "resource_count": len(resources),
                "stack_status": response["StackStatus"],
            },
            sort_keys=True,
        )
    )


def _empty_versioned_bucket(s3: BaseClient, bucket: str) -> None:
    paginator = s3.get_paginator("list_object_versions")
    try:
        for page in paginator.paginate(Bucket=bucket):
            objects = [
                {"Key": item["Key"], "VersionId": item["VersionId"]}
                for group in ("Versions", "DeleteMarkers")
                for item in page.get(group, [])
            ]
            for offset in range(0, len(objects), 1000):
                s3.delete_objects(
                    Bucket=bucket,
                    Delete={"Objects": objects[offset : offset + 1000]},
                )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "NoSuchBucket":
            raise


def teardown(source: GuardedSession, confirmation: str | None) -> None:
    _confirm(confirmation, "delete-warehouse-vpc-development")
    session = _assume_deployer(source)
    cloudformation = session.client("cloudformation")
    outputs = _outputs(cloudformation, DEPLOYMENT_STACK)
    s3 = session.client("s3")
    bucket_output_names = (
        "AdministrationAccessLogBucketName",
        "EvidenceBucketName",
        "WebBucketName",
    )
    if all(output_name in outputs for output_name in bucket_output_names):
        bucket_names = tuple(outputs[output_name] for output_name in bucket_output_names)
    else:
        stack = cloudformation.describe_stacks(StackName=DEPLOYMENT_STACK)["Stacks"][0]
        if outputs or stack.get("StackStatus") not in {"ROLLBACK_COMPLETE", "ROLLBACK_FAILED"}:
            _fail("the development stack does not expose its exact teardown bucket inventory")
        bucket_names = ()
    for bucket in bucket_names:
        _empty_versioned_bucket(s3, bucket)
    cloudformation.delete_stack(StackName=DEPLOYMENT_STACK)
    waiter = cloudformation.get_waiter("stack_delete_complete")
    try:
        waiter.wait(
            StackName=DEPLOYMENT_STACK,
            WaiterConfig={"Delay": 15, "MaxAttempts": 160},
        )
    except WaiterError:
        for bucket in bucket_names:
            _empty_versioned_bucket(s3, bucket)
        cloudformation.delete_stack(StackName=DEPLOYMENT_STACK)
        waiter.wait(
            StackName=DEPLOYMENT_STACK,
            WaiterConfig={"Delay": 15, "MaxAttempts": 160},
        )
    print(json.dumps({"deployment": "deleted", "region": REGION}, sort_keys=True))


def preflight(source: GuardedSession) -> None:
    cloudformation = source.session.client("cloudformation")
    states: dict[str, str] = {}
    for stack in (BOOTSTRAP_STACK, DEPLOYMENT_STACK):
        try:
            result = cloudformation.describe_stacks(StackName=stack)["Stacks"][0]
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ValidationError":
                raise
            states[stack] = "absent"
        else:
            states[stack] = str(result["StackStatus"])
    print(json.dumps({"preflight": "complete", "region": REGION, "stacks": states}, sort_keys=True))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("bootstrap", "deploy", "policy", "preflight", "teardown", "verify")
    )
    parser.add_argument("--profile", default="warehouse-vpc-development")
    parser.add_argument("--confirm")
    arguments = parser.parse_args()
    try:
        if arguments.action == "policy":
            counts = _policy_check()
            print(
                json.dumps({"policy": "passed", "resource_type_count": len(counts)}, sort_keys=True)
            )
            return 0
        source = _guard_source_session(arguments.profile)
        if arguments.action == "bootstrap":
            bootstrap(source, arguments.confirm)
        elif arguments.action == "deploy":
            deploy(source, arguments.confirm)
        elif arguments.action == "preflight":
            preflight(source)
        elif arguments.action == "teardown":
            teardown(source, arguments.confirm)
        else:
            verify(source)
    except (
        BotoCoreError,
        ClientError,
        EnvironmentGuardError,
        OSError,
        subprocess.CalledProcessError,
    ) as error:
        raise SystemExit(f"P2 AWS operation failed safely: {error}") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
