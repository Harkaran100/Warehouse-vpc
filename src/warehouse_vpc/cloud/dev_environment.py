"""Run-scoped local service environment for Phase 1 development and tests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn, cast
from urllib.parse import quote

import boto3  # type: ignore[import-untyped]
import psycopg
from botocore.client import BaseClient  # type: ignore[import-untyped]
from botocore.exceptions import BotoCoreError, ClientError  # type: ignore[import-untyped]

MANIFEST_VERSION = 2
TICKET = "P1-006"
ENVIRONMENT = "test"
AWS_REGION = "us-east-1"
STATE_ROOT = Path(".phase1/runs")
COMPOSE_FILE = Path("compose.phase1.yaml")
_RUN_ID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
_PROJECT_PATTERN = re.compile(r"^wvpc-p1-006-[0-9a-f]{20}$")
_ENV_KEY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_EXPECTED_RESOURCES = {
    "containers": {"postgres", "aws"},
    "volumes": {"postgres-data"},
    "networks": {"isolated"},
}
_DOCKER_RESOURCE_KEYS = frozenset({"id", "name", "project", "service", "resource"})
_SERVICE_RESOURCE_SCHEMAS = {
    "postgresql": frozenset({"host", "port", "database", "user", "seed_schema", "seed_ids"}),
    "aws_emulator": frozenset({"endpoint_url", "region"}),
    "object_storage": frozenset({"bucket", "object_key", "object_sha256"}),
    "secret_manager": frozenset({"secret_name", "secret_arn", "secret_sha256"}),
    "authentication": frozenset(
        {
            "mode",
            "invite_only",
            "user_pool_id",
            "client_id",
            "synthetic_username",
            "token_issued_during_verification",
            "password_or_token_persisted",
        }
    ),
}
_SEED_ID_KEYS = frozenset({"organization", "facility", "agent"})
_LOOPBACK_ENDPOINT_PATTERN = re.compile(r"^http://127\.0\.0\.1:([0-9]{1,5})$")


class EnvironmentError(RuntimeError):
    """A safe, actionable isolated-environment failure."""


def utc_now() -> str:
    """Return a normalized UTC timestamp for local run evidence."""

    return datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")


def new_run_id() -> str:
    """Create a UUIDv4 run identity suitable for isolated resource names."""

    return str(uuid.uuid4())


def validate_run_id(value: str) -> str:
    """Reject non-canonical IDs before using one in a path or Docker label."""

    if not _RUN_ID_PATTERN.fullmatch(value):
        raise EnvironmentError("run ID must be a lowercase canonical UUIDv4")
    return value


def compose_project(run_id: str) -> str:
    """Derive a bounded Docker Compose project name from a validated run ID."""

    normalized = validate_run_id(run_id).replace("-", "")
    return f"wvpc-p1-006-{normalized[:20]}"


def resolve_run_directory(repository: Path, run_id: str) -> Path:
    """Resolve one run directory without following repository-state symlinks."""

    repository_root = repository.resolve()
    if STATE_ROOT.is_absolute() or ".." in STATE_ROOT.parts:
        raise EnvironmentError("isolated state root must be repository-relative")
    configured_root = repository_root / STATE_ROOT
    current = repository_root
    for part in (*STATE_ROOT.parts, validate_run_id(run_id)):
        current /= part
        if current.is_symlink():
            raise EnvironmentError("isolated state path contains a symbolic link")
    root = configured_root.resolve()
    try:
        root.relative_to(repository_root)
    except ValueError as error:
        raise EnvironmentError("isolated state root escaped the repository") from error
    candidate = (configured_root / run_id).resolve()
    if candidate.parent != root:
        raise EnvironmentError("run directory escaped the isolated state root")
    return candidate


def _canonical_json(value: Mapping[str, object]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _guard_payload(manifest: Mapping[str, object]) -> dict[str, object]:
    keys = (
        "manifest_version",
        "ticket",
        "environment",
        "run_id",
        "compose_project",
        "status",
        "docker_resources",
        "service_resources",
        "compose_env_sha256",
        "connection_env_sha256",
    )
    return {key: manifest[key] for key in keys}


def manifest_guard(manifest: Mapping[str, object]) -> str:
    """Checksum the complete run record; live Docker ownership remains authoritative."""

    return hashlib.sha256(_canonical_json(_guard_payload(manifest))).hexdigest()


def _bounded_text(value: object, label: str, *, maximum: int = 1024) -> str:
    """Return one bounded scalar string, rejecting nested or control-bearing data."""

    if (
        type(value) is not str
        or not value
        or len(value) > maximum
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise EnvironmentError(f"{label} has an invalid value")
    return value


def _canonical_uuid(value: object, label: str) -> str:
    text = _bounded_text(value, label, maximum=36)
    try:
        parsed = uuid.UUID(text)
    except ValueError as error:
        raise EnvironmentError(f"{label} has an invalid value") from error
    if str(parsed) != text or parsed.version != 4:
        raise EnvironmentError(f"{label} has an invalid value")
    return text


def _digest_text(value: object, label: str) -> str:
    text = _bounded_text(value, label, maximum=64)
    if _DIGEST_PATTERN.fullmatch(text) is None:
        raise EnvironmentError(f"{label} has an invalid value")
    return text


def _validate_service_resource_schemas(
    resources: object,
    *,
    require_complete: bool,
    run_id: str,
) -> None:
    """Reject undeclared service fields before any service or Docker access."""

    if not isinstance(resources, dict):
        raise EnvironmentError("manifest has no service resource inventory")
    if not resources:
        if require_complete:
            raise EnvironmentError("ready manifest has no service resource inventory")
        return
    if set(resources) != set(_SERVICE_RESOURCE_SCHEMAS):
        raise EnvironmentError("service resource inventory has an invalid schema")
    for name, expected_keys in _SERVICE_RESOURCE_SCHEMAS.items():
        section = resources.get(name)
        if not isinstance(section, dict) or set(section) != expected_keys:
            raise EnvironmentError(f"{name} resource inventory has an invalid schema")
    postgresql = resources["postgresql"]
    assert isinstance(postgresql, dict)
    seed_ids = postgresql.get("seed_ids")
    if not isinstance(seed_ids, dict) or set(seed_ids) != _SEED_ID_KEYS:
        raise EnvironmentError("PostgreSQL seed identity inventory has an invalid schema")
    if postgresql.get("host") != "127.0.0.1":
        raise EnvironmentError("PostgreSQL host inventory has an invalid value")
    port = postgresql.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        raise EnvironmentError("PostgreSQL port inventory has an invalid value")
    if postgresql.get("database") != "warehouse_vpc_test":
        raise EnvironmentError("PostgreSQL database inventory has an invalid value")
    if postgresql.get("user") != "warehouse_vpc_test":
        raise EnvironmentError("PostgreSQL user inventory has an invalid value")
    if postgresql.get("seed_schema") != "p1_006_environment":
        raise EnvironmentError("PostgreSQL seed schema inventory has an invalid value")
    validated_seed_ids = {
        name: _canonical_uuid(seed_ids.get(name), f"PostgreSQL {name} seed identity")
        for name in _SEED_ID_KEYS
    }

    aws = resources["aws_emulator"]
    assert isinstance(aws, dict)
    endpoint = _bounded_text(aws.get("endpoint_url"), "AWS emulator endpoint", maximum=64)
    endpoint_match = _LOOPBACK_ENDPOINT_PATTERN.fullmatch(endpoint)
    if endpoint_match is None or not 1 <= int(endpoint_match.group(1)) <= 65535:
        raise EnvironmentError("AWS emulator endpoint inventory has an invalid value")
    if aws.get("region") != AWS_REGION:
        raise EnvironmentError("AWS emulator region inventory has an invalid value")

    suffix = run_id.replace("-", "")[:20]
    storage = resources["object_storage"]
    assert isinstance(storage, dict)
    if storage.get("bucket") != f"wvpc-p1-006-{suffix}":
        raise EnvironmentError("object storage bucket inventory has an invalid value")
    if storage.get("object_key") != (
        f"synthetic/{validated_seed_ids['organization']}/environment.json"
    ):
        raise EnvironmentError("object storage key inventory has an invalid value")
    _digest_text(storage.get("object_sha256"), "object storage digest")

    secret = resources["secret_manager"]
    assert isinstance(secret, dict)
    if secret.get("secret_name") != f"wvpc/p1-006/{run_id}/synthetic":
        raise EnvironmentError("secret manager name inventory has an invalid value")
    secret_arn = _bounded_text(secret.get("secret_arn"), "secret manager ARN", maximum=2048)
    if not secret_arn.startswith("arn:"):
        raise EnvironmentError("secret manager ARN inventory has an invalid value")
    _digest_text(secret.get("secret_sha256"), "secret manager digest")

    authentication = resources["authentication"]
    assert isinstance(authentication, dict)
    expected_authentication: dict[str, object] = {
        "mode": "test",
        "invite_only": True,
        "synthetic_username": f"synthetic-{suffix}",
        "token_issued_during_verification": True,
        "password_or_token_persisted": False,
    }
    for field, expected_value in expected_authentication.items():
        if authentication.get(field) != expected_value or type(authentication.get(field)) is not type(
            expected_value
        ):
            raise EnvironmentError(f"authentication {field} inventory has an invalid value")
    _bounded_text(authentication.get("user_pool_id"), "authentication user pool ID", maximum=256)
    _bounded_text(authentication.get("client_id"), "authentication client ID", maximum=256)


def validate_manifest(manifest: Mapping[str, object], expected_run_id: str) -> None:
    """Fail closed when cleanup ownership metadata is missing or modified."""

    run_id = validate_run_id(expected_run_id)
    expected = {
        "manifest_version": MANIFEST_VERSION,
        "ticket": TICKET,
        "environment": ENVIRONMENT,
        "run_id": run_id,
        "compose_project": compose_project(run_id),
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise EnvironmentError(f"manifest ownership mismatch: {key}")
    guard = manifest.get("cleanup_guard")
    if not isinstance(guard, str) or not secrets.compare_digest(guard, manifest_guard(manifest)):
        raise EnvironmentError("manifest cleanup guard is missing or invalid")
    resources = manifest.get("docker_resources")
    if not isinstance(resources, dict):
        raise EnvironmentError("manifest has no recorded Docker resources")
    status = manifest.get("status")
    if status not in {"starting", "ready", "failed"}:
        raise EnvironmentError("manifest has an invalid lifecycle status")
    _validate_service_resource_schemas(
        manifest.get("service_resources"),
        require_complete=status == "ready",
        run_id=run_id,
    )
    compose_digest = manifest.get("compose_env_sha256")
    if not isinstance(compose_digest, str) or not _DIGEST_PATTERN.fullmatch(compose_digest):
        raise EnvironmentError("manifest has no valid Compose settings digest")
    connection_digest = manifest.get("connection_env_sha256")
    if connection_digest is not None and (
        not isinstance(connection_digest, str) or not _DIGEST_PATTERN.fullmatch(connection_digest)
    ):
        raise EnvironmentError("manifest has an invalid connection settings digest")
    if manifest.get("status") == "ready" and connection_digest is None:
        raise EnvironmentError("ready manifest has no connection settings digest")
    _validated_inventory(
        resources,
        str(manifest["compose_project"]),
        require_complete=status == "ready",
    )


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    finally:
        temporary.unlink(missing_ok=True)


def _load_json(path: Path) -> dict[str, object]:
    try:
        value = cast(object, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as error:
        raise EnvironmentError(f"cannot read run manifest: {path}") from error
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise EnvironmentError("run manifest must be a JSON object")
    return cast(dict[str, object], value)


def _write_manifest(path: Path, manifest: dict[str, object]) -> None:
    manifest["cleanup_guard"] = manifest_guard(manifest)
    _write_private(path, json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def _parse_env(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator != "=" or not _ENV_KEY_PATTERN.fullmatch(key):
            raise EnvironmentError("generated run settings are malformed")
        result[key] = value
    return result


def _load_bound_env(path: Path, expected_digest: object) -> tuple[str, dict[str, str]]:
    if not isinstance(expected_digest, str) or not _DIGEST_PATTERN.fullmatch(expected_digest):
        raise EnvironmentError(f"generated run settings digest is missing: {path.name}")
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise EnvironmentError(f"cannot read generated run settings: {path}") from error
    actual_digest = hashlib.sha256(raw).hexdigest()
    if not secrets.compare_digest(actual_digest, expected_digest):
        raise EnvironmentError(f"generated run settings digest does not match: {path.name}")
    return text, _parse_env(text)


class Docker:
    """Small shell-free wrapper around the Docker CLI."""

    def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
        command = ["docker", *arguments]
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            combined = f"{completed.stdout}\n{completed.stderr}".lower()
            if allow_missing and ("no such" in combined or "not found" in combined):
                return ""
            detail = completed.stderr.strip() or completed.stdout.strip() or "unknown Docker error"
            raise EnvironmentError(f"Docker command failed: {detail}")
        return completed.stdout.strip()


def _compose_arguments(repository: Path, run_dir: Path, project: str) -> list[str]:
    return [
        "compose",
        "--env-file",
        str(run_dir / "compose.env"),
        "--file",
        str(repository / COMPOSE_FILE),
        "--project-name",
        project,
    ]


def _inspect_items(docker: Docker, kind: str, identifiers: Sequence[str]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for identifier in identifiers:
        if not identifier:
            continue
        raw = docker.run([kind, "inspect", identifier])
        decoded = cast(object, json.loads(raw))
        if not isinstance(decoded, list) or len(decoded) != 1 or not isinstance(decoded[0], dict):
            raise EnvironmentError(f"unexpected Docker {kind} inspection result")
        record = cast(dict[str, object], decoded[0])
        labels_raw: object
        name: object
        if kind == "container":
            config = record.get("Config")
            labels_raw = config.get("Labels", {}) if isinstance(config, dict) else {}
            name = record.get("Name", "")
            if isinstance(name, str):
                name = name.removeprefix("/")
        else:
            labels_raw = record.get("Labels", {})
            name = record.get("Name", "")
        labels = labels_raw if isinstance(labels_raw, dict) else {}
        items.append(
            {
                "id": str(record.get("Id", record.get("ID", identifier))),
                "name": str(name),
                "project": str(labels.get("com.docker.compose.project", "")),
                "service": str(labels.get("com.docker.compose.service", "")),
                "resource": str(
                    labels.get(
                        {
                            "container": "com.docker.compose.service",
                            "volume": "com.docker.compose.volume",
                            "network": "com.docker.compose.network",
                        }[kind],
                        "",
                    )
                ),
            }
        )
    return items


def discover_resources(
    docker: Docker, repository: Path, run_dir: Path, project: str
) -> dict[str, object]:
    """Record the exact Docker objects owned by one Compose project."""

    del repository, run_dir
    container_ids = docker.run(
        [
            "container",
            "ls",
            "--all",
            "--quiet",
            "--filter",
            f"label=com.docker.compose.project={project}",
        ],
        allow_missing=True,
    ).splitlines()
    volume_names = docker.run(
        ["volume", "ls", "--quiet", "--filter", f"label=com.docker.compose.project={project}"]
    ).splitlines()
    network_ids = docker.run(
        ["network", "ls", "--quiet", "--filter", f"label=com.docker.compose.project={project}"]
    ).splitlines()
    return {
        "containers": _inspect_items(docker, "container", container_ids),
        "volumes": _inspect_items(docker, "volume", volume_names),
        "networks": _inspect_items(docker, "network", network_ids),
    }


def _validated_inventory(
    resources: object, project: str, *, require_complete: bool
) -> dict[str, object]:
    """Validate discovery against the one canonical Compose definition."""

    if not isinstance(resources, dict) or set(resources) != set(_EXPECTED_RESOURCES):
        raise EnvironmentError("Docker resource discovery returned an invalid inventory")
    validated: dict[str, object] = {}
    for collection, expected_logical_names in _EXPECTED_RESOURCES.items():
        raw_items = resources.get(collection)
        if not isinstance(raw_items, list):
            raise EnvironmentError(f"Docker discovery returned invalid {collection}")
        logical_names: set[str] = set()
        identities: set[str] = set()
        items: list[dict[str, str]] = []
        for raw_item in raw_items:
            if not isinstance(raw_item, dict) or set(raw_item) != _DOCKER_RESOURCE_KEYS:
                raise EnvironmentError(f"Docker discovery returned invalid {collection}")
            item = {
                key: str(raw_item.get(key, ""))
                for key in ("id", "name", "project", "service", "resource")
            }
            if not item["id"] or not item["name"] or item["project"] != project:
                raise EnvironmentError("discovered Docker resource has invalid ownership")
            if collection == "volumes" and item["id"] != item["name"]:
                raise EnvironmentError("discovered Docker volume identity is ambiguous")
            if collection == "containers":
                if item["service"] != item["resource"]:
                    raise EnvironmentError("discovered container service identity is invalid")
            elif item["service"]:
                raise EnvironmentError("discovered Docker resource has an invalid service label")
            if item["resource"] not in expected_logical_names:
                raise EnvironmentError(
                    "discovered Docker resource is outside the Compose definition"
                )
            if item["resource"] in logical_names or item["id"] in identities:
                raise EnvironmentError("discovered Docker resource inventory is ambiguous")
            logical_names.add(item["resource"])
            identities.add(item["id"])
            items.append(item)
        if require_complete and logical_names != expected_logical_names:
            raise EnvironmentError(f"run does not have the expected {collection}")
        validated[collection] = items
    return validated


def _host_port(docker: Docker, compose: Sequence[str], service: str, port: int) -> int:
    result = docker.run([*compose, "port", service, str(port)])
    match = re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", result)
    if match is None or not 1 <= int(match.group(1)) <= 65535:
        raise EnvironmentError(f"cannot resolve loopback port for {service}")
    return int(match.group(1))


def _available_loopback_ports(count: int) -> list[int]:
    """Ask the kernel for distinct loopback ports immediately before startup."""

    sockets: list[socket.socket] = []
    try:
        for _ in range(count):
            reservation = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            reservation.bind(("127.0.0.1", 0))
            sockets.append(reservation)
        return [int(reservation.getsockname()[1]) for reservation in sockets]
    finally:
        for reservation in sockets:
            reservation.close()


def _aws_clients(endpoint_url: str) -> dict[str, BaseClient]:
    session = boto3.session.Session(
        aws_access_key_id="p1-006-synthetic-access",
        aws_secret_access_key="p1-006-synthetic-secret",  # noqa: S106 - LocalStack only
        region_name=AWS_REGION,
    )
    return {
        service: session.client(service, endpoint_url=endpoint_url, use_ssl=False)
        for service in ("s3", "secretsmanager", "cognito-idp")
    }


def _seed_services(
    run_id: str,
    postgres_port: int,
    aws_endpoint: str,
    settings: Mapping[str, str],
) -> dict[str, object]:
    seed_ids = {name: str(uuid.uuid4()) for name in ("organization", "facility", "agent")}
    with psycopg.connect(
        host="127.0.0.1",
        port=postgres_port,
        dbname=settings["P1_POSTGRES_DATABASE"],
        user=settings["P1_POSTGRES_USER"],
        password=settings["P1_POSTGRES_PASSWORD"],
        autocommit=False,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("CREATE SCHEMA p1_006_environment")
            cursor.execute(
                """
                CREATE TABLE p1_006_environment.synthetic_seed (
                    run_id uuid PRIMARY KEY,
                    organization_id uuid NOT NULL,
                    facility_id uuid NOT NULL,
                    site_agent_id uuid NOT NULL,
                    synthetic_only boolean NOT NULL CHECK (synthetic_only)
                )
                """
            )
            cursor.execute(
                """
                INSERT INTO p1_006_environment.synthetic_seed
                    (run_id, organization_id, facility_id, site_agent_id, synthetic_only)
                VALUES (%s, %s, %s, %s, TRUE)
                """,
                (run_id, seed_ids["organization"], seed_ids["facility"], seed_ids["agent"]),
            )
        connection.commit()

    clients = _aws_clients(aws_endpoint)
    suffix = run_id.replace("-", "")[:20]
    bucket = f"wvpc-p1-006-{suffix}"
    object_key = f"synthetic/{seed_ids['organization']}/environment.json"
    object_body = _canonical_json(
        {
            "run_id": run_id,
            "synthetic": True,
            "contains_customer_footage": False,
        }
    )
    clients["s3"].create_bucket(Bucket=bucket)
    clients["s3"].put_object(
        Bucket=bucket,
        Key=object_key,
        Body=object_body,
        ContentType="application/json",
        Metadata={"run-id": run_id, "synthetic-only": "true"},
    )

    canary = f"WVPC_CANARY_{run_id}_RTSP_{secrets.token_hex(12)}"
    secret_name = f"wvpc/p1-006/{run_id}/synthetic"
    secret_response = clients["secretsmanager"].create_secret(Name=secret_name, SecretString=canary)

    pool_response = clients["cognito-idp"].create_user_pool(
        PoolName=f"wvpc-p1-006-{suffix}",
        Policies={"PasswordPolicy": {"MinimumLength": 12}},
        AdminCreateUserConfig={"AllowAdminCreateUserOnly": True},
    )
    user_pool_id = str(pool_response["UserPool"]["Id"])
    client_response = clients["cognito-idp"].create_user_pool_client(
        UserPoolId=user_pool_id,
        ClientName=f"wvpc-p1-006-{suffix}",
        GenerateSecret=False,
        ExplicitAuthFlows=["ALLOW_USER_PASSWORD_AUTH"],
    )
    client_id = str(client_response["UserPoolClient"]["ClientId"])
    username = f"synthetic-{suffix}"
    password = f"Wvpc!{secrets.token_urlsafe(18)}1a"
    clients["cognito-idp"].admin_create_user(
        UserPoolId=user_pool_id,
        Username=username,
        MessageAction="SUPPRESS",
    )
    clients["cognito-idp"].admin_set_user_password(
        UserPoolId=user_pool_id,
        Username=username,
        Password=password,
        Permanent=True,
    )
    auth = clients["cognito-idp"].initiate_auth(
        ClientId=client_id,
        AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": username, "PASSWORD": password},
    )
    auth_result = auth.get("AuthenticationResult")
    if not isinstance(auth_result, dict) or not auth_result.get("IdToken"):
        raise EnvironmentError("authentication test mode did not issue a synthetic token")

    return {
        "postgresql": {
            "host": "127.0.0.1",
            "port": postgres_port,
            "database": settings["P1_POSTGRES_DATABASE"],
            "user": settings["P1_POSTGRES_USER"],
            "seed_schema": "p1_006_environment",
            "seed_ids": seed_ids,
        },
        "aws_emulator": {"endpoint_url": aws_endpoint, "region": AWS_REGION},
        "object_storage": {
            "bucket": bucket,
            "object_key": object_key,
            "object_sha256": hashlib.sha256(object_body).hexdigest(),
        },
        "secret_manager": {
            "secret_name": secret_name,
            "secret_arn": str(secret_response["ARN"]),
            "secret_sha256": hashlib.sha256(canary.encode("utf-8")).hexdigest(),
        },
        "authentication": {
            "mode": "test",
            "invite_only": True,
            "user_pool_id": user_pool_id,
            "client_id": client_id,
            "synthetic_username": username,
            "token_issued_during_verification": True,
            "password_or_token_persisted": False,
        },
    }


def _resource_section(manifest: Mapping[str, object], name: str) -> dict[str, object]:
    services = manifest.get("service_resources")
    if not isinstance(services, dict):
        raise EnvironmentError("manifest has no service resource inventory")
    section = services.get(name)
    if not isinstance(section, dict):
        raise EnvironmentError(f"manifest has no {name} resource inventory")
    return cast(dict[str, object], section)


def _validated_compose_settings(settings: Mapping[str, str]) -> None:
    expected_keys = {
        "P1_POSTGRES_DATABASE",
        "P1_POSTGRES_USER",
        "P1_POSTGRES_PASSWORD",
        "P1_POSTGRES_PORT",
        "P1_AWS_PORT",
    }
    if set(settings) != expected_keys:
        raise EnvironmentError("generated Compose settings have unexpected keys")
    if settings["P1_POSTGRES_DATABASE"] != "warehouse_vpc_test":
        raise EnvironmentError("generated Compose database name is invalid")
    if settings["P1_POSTGRES_USER"] != "warehouse_vpc_test":
        raise EnvironmentError("generated Compose database user is invalid")
    if not settings["P1_POSTGRES_PASSWORD"]:
        raise EnvironmentError("generated Compose database password is missing")
    for key in ("P1_POSTGRES_PORT", "P1_AWS_PORT"):
        value = settings[key]
        if not value.isdigit() or not 1 <= int(value) <= 65535:
            raise EnvironmentError("generated Compose port is invalid")


def _database_url(settings: Mapping[str, str], postgres_port: int) -> str:
    user = quote(settings["P1_POSTGRES_USER"], safe="")
    password = quote(settings["P1_POSTGRES_PASSWORD"], safe="")
    database = quote(settings["P1_POSTGRES_DATABASE"], safe="")
    return f"postgresql://{user}:{password}@127.0.0.1:{postgres_port}/{database}"


def _assert_container_healthy(docker: Docker, identifier: str) -> None:
    try:
        decoded = cast(object, json.loads(docker.run(["container", "inspect", identifier])))
    except json.JSONDecodeError as error:
        raise EnvironmentError("unexpected Docker container inspection result") from error
    if not isinstance(decoded, list) or len(decoded) != 1 or not isinstance(decoded[0], dict):
        raise EnvironmentError("unexpected Docker container inspection result")
    state = decoded[0].get("State")
    health = state.get("Health") if isinstance(state, dict) else None
    if not isinstance(health, dict) or health.get("Status") != "healthy":
        raise EnvironmentError(f"container is not healthy: {identifier}")


def _verify_postgres_seed(
    run_id: str,
    postgres_port: int,
    settings: Mapping[str, str],
    postgres: Mapping[str, object],
) -> None:
    seed_ids = postgres.get("seed_ids")
    if not isinstance(seed_ids, dict) or set(seed_ids) != {"organization", "facility", "agent"}:
        raise EnvironmentError("PostgreSQL synthetic seed inventory is invalid")
    try:
        expected = (
            uuid.UUID(run_id),
            uuid.UUID(str(seed_ids["organization"])),
            uuid.UUID(str(seed_ids["facility"])),
            uuid.UUID(str(seed_ids["agent"])),
            True,
        )
    except (KeyError, ValueError) as error:
        raise EnvironmentError("PostgreSQL synthetic seed identities are invalid") from error
    with (
        psycopg.connect(
            host="127.0.0.1",
            port=postgres_port,
            dbname=settings["P1_POSTGRES_DATABASE"],
            user=settings["P1_POSTGRES_USER"],
            password=settings["P1_POSTGRES_PASSWORD"],
        ) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            """
            SELECT run_id, organization_id, facility_id, site_agent_id, synthetic_only
            FROM p1_006_environment.synthetic_seed
            """
        )
        rows = cursor.fetchall()
    if rows != [expected]:
        raise EnvironmentError("PostgreSQL must contain exactly the intended synthetic seed")


def _verify_aws_seed(
    run_id: str,
    aws_endpoint: str,
    manifest: Mapping[str, object],
) -> None:
    suffix = run_id.replace("-", "")[:20]
    postgres = _resource_section(manifest, "postgresql")
    seed_ids = postgres.get("seed_ids")
    if not isinstance(seed_ids, dict) or not isinstance(seed_ids.get("organization"), str):
        raise EnvironmentError("synthetic organization identity is missing")
    expected_body = _canonical_json(
        {"run_id": run_id, "synthetic": True, "contains_customer_footage": False}
    )
    expected_storage = {
        "bucket": f"wvpc-p1-006-{suffix}",
        "object_key": f"synthetic/{seed_ids['organization']}/environment.json",
        "object_sha256": hashlib.sha256(expected_body).hexdigest(),
    }
    storage = _resource_section(manifest, "object_storage")
    if storage != expected_storage:
        raise EnvironmentError("synthetic object inventory is not the intended run object")

    clients = _aws_clients(aws_endpoint)
    response = clients["s3"].get_object(
        Bucket=expected_storage["bucket"], Key=expected_storage["object_key"]
    )
    body = response["Body"].read()
    expected_metadata = {"run-id": run_id, "synthetic-only": "true"}
    if (
        body != expected_body
        or response.get("ContentType") != "application/json"
        or response.get("Metadata") != expected_metadata
        or response.get("ContentLength") != len(expected_body)
    ):
        raise EnvironmentError("synthetic object content or metadata is invalid")

    secret = _resource_section(manifest, "secret_manager")
    expected_secret_name = f"wvpc/p1-006/{run_id}/synthetic"
    if secret.get("secret_name") != expected_secret_name:
        raise EnvironmentError("synthetic secret inventory is not scoped to the run")
    secret_response = clients["secretsmanager"].get_secret_value(SecretId=expected_secret_name)
    secret_value = str(secret_response["SecretString"])
    expected_canary = re.compile(rf"WVPC_CANARY_{re.escape(run_id)}_RTSP_[0-9a-f]{{24}}")
    if (
        secret_response.get("Name") != expected_secret_name
        or secret_response.get("ARN") != secret.get("secret_arn")
        or hashlib.sha256(secret_value.encode("utf-8")).hexdigest() != secret.get("secret_sha256")
        or expected_canary.fullmatch(secret_value) is None
    ):
        raise EnvironmentError("synthetic secret state does not match the run manifest")

    authentication = _resource_section(manifest, "authentication")
    expected_auth_flags = {
        "mode": "test",
        "invite_only": True,
        "token_issued_during_verification": True,
        "password_or_token_persisted": False,
    }
    if any(authentication.get(key) != value for key, value in expected_auth_flags.items()):
        raise EnvironmentError("synthetic authentication inventory is invalid")
    pool_id = authentication.get("user_pool_id")
    client_id = authentication.get("client_id")
    username = authentication.get("synthetic_username")
    if not all(isinstance(value, str) and value for value in (pool_id, client_id, username)):
        raise EnvironmentError("synthetic authentication identities are missing")

    pool_response = clients["cognito-idp"].describe_user_pool(UserPoolId=pool_id)
    pool = pool_response.get("UserPool")
    if not isinstance(pool, dict):
        raise EnvironmentError("synthetic Cognito pool is missing")
    admin_config = pool.get("AdminCreateUserConfig")
    policies = pool.get("Policies")
    password_policy = policies.get("PasswordPolicy") if isinstance(policies, dict) else None
    if (
        pool.get("Id") != pool_id
        or pool.get("Name") != f"wvpc-p1-006-{suffix}"
        or not isinstance(admin_config, dict)
        or admin_config.get("AllowAdminCreateUserOnly") is not True
        or not isinstance(password_policy, dict)
        or password_policy.get("MinimumLength") != 12
    ):
        raise EnvironmentError("synthetic Cognito pool is not invite-only as intended")

    client_response = clients["cognito-idp"].describe_user_pool_client(
        UserPoolId=pool_id, ClientId=client_id
    )
    user_pool_client = client_response.get("UserPoolClient")
    if (
        not isinstance(user_pool_client, dict)
        or user_pool_client.get("UserPoolId") != pool_id
        or user_pool_client.get("ClientId") != client_id
        or user_pool_client.get("ClientName") != f"wvpc-p1-006-{suffix}"
        or set(user_pool_client.get("ExplicitAuthFlows", [])) != {"ALLOW_USER_PASSWORD_AUTH"}
        or "ClientSecret" in user_pool_client
    ):
        raise EnvironmentError("synthetic Cognito client settings are invalid")

    user = clients["cognito-idp"].admin_get_user(UserPoolId=pool_id, Username=username)
    if (
        user.get("Username") != username
        or user.get("Enabled") is not True
        or user.get("UserStatus") != "CONFIRMED"
    ):
        raise EnvironmentError("synthetic Cognito user is not enabled and confirmed")


def verify_run(repository: Path, run_id: str, docker: Docker | None = None) -> None:
    """Verify health, ownership, and all synthetic service seeds for one run."""

    run_dir = resolve_run_directory(repository, run_id)
    manifest = _load_json(run_dir / "manifest.json")
    validate_manifest(manifest, run_id)
    if manifest.get("status") != "ready":
        raise EnvironmentError("run is not ready for verification")
    compose_text, compose_settings = _load_bound_env(
        run_dir / "compose.env", manifest.get("compose_env_sha256")
    )
    del compose_text
    _validated_compose_settings(compose_settings)
    connection_text, _connection_settings = _load_bound_env(
        run_dir / "connection.env", manifest.get("connection_env_sha256")
    )
    client = docker or Docker()
    project = str(manifest["compose_project"])
    resources = _validated_inventory(
        manifest.get("docker_resources"), project, require_complete=True
    )
    for collection, kind in (
        ("containers", "container"),
        ("volumes", "volume"),
        ("networks", "network"),
    ):
        for item in _recorded_items({"docker_resources": resources}, collection):
            if not _assert_live_ownership(client, kind, item, project):
                raise EnvironmentError(f"recorded {kind} is missing")
            if kind == "container":
                _assert_container_healthy(client, item["id"])

    compose = _compose_arguments(repository.resolve(), run_dir, project)
    postgres_port = _host_port(client, compose, "postgres", 5432)
    aws_port = _host_port(client, compose, "aws", 5000)
    if int(compose_settings["P1_POSTGRES_PORT"]) != postgres_port:
        raise EnvironmentError("live PostgreSQL publication disagrees with run settings")
    if int(compose_settings["P1_AWS_PORT"]) != aws_port:
        raise EnvironmentError("live AWS publication disagrees with run settings")
    aws_endpoint = f"http://127.0.0.1:{aws_port}"

    postgres = _resource_section(manifest, "postgresql")
    expected_postgres = {
        "host": "127.0.0.1",
        "port": postgres_port,
        "database": compose_settings["P1_POSTGRES_DATABASE"],
        "user": compose_settings["P1_POSTGRES_USER"],
        "seed_schema": "p1_006_environment",
    }
    if any(postgres.get(key) != value for key, value in expected_postgres.items()):
        raise EnvironmentError("PostgreSQL resource inventory disagrees with the live run")
    aws = _resource_section(manifest, "aws_emulator")
    if aws != {"endpoint_url": aws_endpoint, "region": AWS_REGION}:
        raise EnvironmentError("AWS resource inventory disagrees with the live run")

    services = manifest["service_resources"]
    assert isinstance(services, dict)
    expected_connection_text = _connection_env(
        run_id, postgres_port, aws_endpoint, compose_settings, services
    )
    if not secrets.compare_digest(connection_text, expected_connection_text):
        raise EnvironmentError("private connection settings disagree with the live run")

    _verify_postgres_seed(run_id, postgres_port, compose_settings, postgres)
    _verify_aws_seed(run_id, aws_endpoint, manifest)


def _connection_env(
    run_id: str,
    postgres_port: int,
    aws_endpoint: str,
    settings: Mapping[str, str],
    services: Mapping[str, object],
) -> str:
    auth = services["authentication"]
    storage = services["object_storage"]
    secret = services["secret_manager"]
    assert isinstance(auth, dict) and isinstance(storage, dict) and isinstance(secret, dict)
    database_url = _database_url(settings, postgres_port)
    values = {
        "WAREHOUSE_VPC_ENVIRONMENT": ENVIRONMENT,
        "WAREHOUSE_VPC_PHASE1_RUN_ID": run_id,
        "WAREHOUSE_VPC_DATABASE_URL": database_url,
        "WAREHOUSE_VPC_AWS_REGION": AWS_REGION,
        "WAREHOUSE_VPC_AWS_ENDPOINT_URL": aws_endpoint,
        "AWS_ACCESS_KEY_ID": "p1-006-synthetic-access",
        "AWS_SECRET_ACCESS_KEY": "p1-006-synthetic-secret",
        "WAREHOUSE_VPC_AUTH_MODE": "test",
        "WAREHOUSE_VPC_COGNITO_USER_POOL_ID": str(auth["user_pool_id"]),
        "WAREHOUSE_VPC_COGNITO_CLIENT_ID": str(auth["client_id"]),
        "WAREHOUSE_VPC_TEST_USERNAME": str(auth["synthetic_username"]),
        "WAREHOUSE_VPC_OBJECT_BUCKET": str(storage["bucket"]),
        "WAREHOUSE_VPC_SYNTHETIC_SECRET_ID": str(secret["secret_name"]),
    }
    return "# Generated synthetic P1-006 settings. Do not commit.\n" + "".join(
        f"{key}={value}\n" for key, value in values.items()
    )


def start_run(repository: Path, docker: Docker | None = None) -> str:
    """Start, seed, inventory, and verify a new isolated service run."""

    repository = repository.resolve()
    if not (repository / COMPOSE_FILE).is_file():
        raise EnvironmentError(f"missing Compose definition: {repository / COMPOSE_FILE}")
    run_id = new_run_id()
    run_dir = resolve_run_directory(repository, run_id)
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    project = compose_project(run_id)
    client = docker or Docker()
    postgres_port, aws_port = _available_loopback_ports(2)
    compose_settings = {
        "P1_POSTGRES_DATABASE": "warehouse_vpc_test",
        "P1_POSTGRES_USER": "warehouse_vpc_test",
        "P1_POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "P1_POSTGRES_PORT": str(postgres_port),
        "P1_AWS_PORT": str(aws_port),
    }
    compose_text = "# Generated synthetic P1-006 settings. Do not commit.\n" + "".join(
        f"{key}={value}\n" for key, value in compose_settings.items()
    )
    _write_private(run_dir / "compose.env", compose_text)
    manifest: dict[str, object] = {
        "manifest_version": MANIFEST_VERSION,
        "ticket": TICKET,
        "environment": ENVIRONMENT,
        "run_id": run_id,
        "compose_project": project,
        "created_at": utc_now(),
        "status": "starting",
        "docker_resources": {"containers": [], "volumes": [], "networks": []},
        "service_resources": {},
        "compose_env_sha256": hashlib.sha256(compose_text.encode("utf-8")).hexdigest(),
        "connection_env_sha256": None,
    }
    _write_manifest(run_dir / "manifest.json", manifest)
    compose = _compose_arguments(repository, run_dir, project)
    try:
        client.run([*compose, "up", "--detach", "--wait", "--wait-timeout", "120"])
        manifest["docker_resources"] = _validated_inventory(
            discover_resources(client, repository, run_dir, project),
            project,
            require_complete=True,
        )
        _write_manifest(run_dir / "manifest.json", manifest)
        if _host_port(client, compose, "postgres", 5432) != postgres_port:
            raise EnvironmentError("PostgreSQL loopback port does not match the run settings")
        if _host_port(client, compose, "aws", 5000) != aws_port:
            raise EnvironmentError("AWS emulator loopback port does not match the run settings")
        aws_endpoint = f"http://127.0.0.1:{aws_port}"
        services = _seed_services(run_id, postgres_port, aws_endpoint, compose_settings)
        manifest["service_resources"] = services
        manifest["status"] = "ready"
        manifest["verified_at"] = utc_now()
        connection_text = _connection_env(
            run_id, postgres_port, aws_endpoint, compose_settings, services
        )
        _write_private(run_dir / "connection.env", connection_text)
        manifest["connection_env_sha256"] = hashlib.sha256(
            connection_text.encode("utf-8")
        ).hexdigest()
        _write_manifest(run_dir / "manifest.json", manifest)
        verify_run(repository, run_id, client)
    except BaseException:
        try:
            manifest["docker_resources"] = _validated_inventory(
                discover_resources(client, repository, run_dir, project),
                project,
                require_complete=False,
            )
        except EnvironmentError:
            # Preserve the prior exact inventory if Docker itself is no longer
            # reachable; never replace it with an inferred or broadened scope.
            pass
        manifest["status"] = "failed"
        _write_manifest(run_dir / "manifest.json", manifest)
        raise
    return run_id


def _recorded_items(manifest: Mapping[str, object], kind: str) -> list[dict[str, str]]:
    resources = manifest.get("docker_resources")
    if not isinstance(resources, dict):
        raise EnvironmentError("manifest has no Docker resources")
    raw_items = resources.get(kind)
    if not isinstance(raw_items, list):
        raise EnvironmentError(f"manifest has no recorded {kind}")
    result: list[dict[str, str]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise EnvironmentError(f"manifest contains an invalid {kind} record")
        item = {
            key: str(raw.get(key, "")) for key in ("id", "name", "project", "service", "resource")
        }
        if not item["id"] or not item["name"]:
            raise EnvironmentError(f"manifest contains an incomplete {kind} record")
        result.append(item)
    return result


def _assert_live_ownership(
    docker: Docker,
    kind: str,
    item: Mapping[str, str],
    project: str,
) -> bool:
    """Bind one manifest record to the exact live object deletion will target."""

    if kind == "volume" and item["id"] != item["name"]:
        raise EnvironmentError("refusing cleanup: volume identity and name do not match")
    raw = docker.run([kind, "inspect", item["id"]], allow_missing=True)
    if not raw:
        return False
    try:
        decoded_value = cast(object, json.loads(raw))
    except json.JSONDecodeError as error:
        raise EnvironmentError(f"unexpected Docker {kind} inspection result") from error
    if (
        not isinstance(decoded_value, list)
        or len(decoded_value) != 1
        or not isinstance(decoded_value[0], dict)
    ):
        raise EnvironmentError(f"unexpected Docker {kind} inspection result")
    decoded = cast(dict[str, Any], decoded_value[0])
    if kind == "container":
        config = decoded.get("Config")
        labels_value = config.get("Labels", {}) if isinstance(config, dict) else {}
        name_value = decoded.get("Name", "")
        live_name = str(name_value).removeprefix("/")
    else:
        labels_value = decoded.get("Labels", {})
        live_name = str(decoded.get("Name", ""))
    labels = labels_value if isinstance(labels_value, dict) else {}
    live_id_value = decoded.get("Id", decoded.get("ID"))
    live_id = live_name if kind == "volume" and live_id_value is None else str(live_id_value or "")
    live_project = str(labels.get("com.docker.compose.project", ""))
    live_service = str(labels.get("com.docker.compose.service", ""))
    live_resource = str(
        labels.get(
            {
                "container": "com.docker.compose.service",
                "volume": "com.docker.compose.volume",
                "network": "com.docker.compose.network",
            }[kind],
            "",
        )
    )
    if item["project"] != project or live_project != project:
        raise EnvironmentError(f"refusing cleanup: {kind} ownership does not match the run")
    if live_id != item["id"] or live_name != item["name"]:
        raise EnvironmentError(f"refusing cleanup: {kind} identity does not match the manifest")
    if live_service != item["service"]:
        raise EnvironmentError(f"refusing cleanup: {kind} service does not match the manifest")
    if live_resource != item["resource"]:
        raise EnvironmentError(f"refusing cleanup: {kind} resource does not match the manifest")
    return True


def _inventory_has_items(resources: Mapping[str, object]) -> bool:
    return any(resources.get(collection) for collection in _EXPECTED_RESOURCES)


def _reconcile_inventory(
    recorded: Mapping[str, object],
    discovered: Mapping[str, object],
    project: str,
    *,
    require_complete: bool,
) -> dict[str, object]:
    """Persist the exact live set without permitting a logical-resource substitution."""

    reconciled: dict[str, object] = {}
    for collection in _EXPECTED_RESOURCES:
        recorded_items = recorded[collection]
        discovered_items = discovered[collection]
        assert isinstance(recorded_items, list) and isinstance(discovered_items, list)
        recorded_by_resource = {
            str(item["resource"]): dict(item) for item in recorded_items if isinstance(item, dict)
        }
        for item in discovered_items:
            assert isinstance(item, dict)
            resource = str(item["resource"])
            existing = recorded_by_resource.get(resource)
            if existing is not None and existing != item:
                raise EnvironmentError(
                    "refusing cleanup: a live logical resource substituted a recorded identity"
                )
        reconciled[collection] = [dict(item) for item in discovered_items]
    return _validated_inventory(reconciled, project, require_complete=require_complete)


def cleanup_run(repository: Path, run_id: str, docker: Docker | None = None) -> None:
    """Remove only exact resources listed in an ownership-validated manifest."""

    repository = repository.resolve()
    run_dir = resolve_run_directory(repository, run_id)
    manifest_path = run_dir / "manifest.json"
    manifest = _load_json(manifest_path)
    validate_manifest(manifest, run_id)
    project = str(manifest["compose_project"])
    if not _PROJECT_PATTERN.fullmatch(project):
        raise EnvironmentError("refusing cleanup: invalid Compose project")
    client = docker or Docker()
    recorded = _validated_inventory(
        manifest.get("docker_resources"), project, require_complete=False
    )
    if not _inventory_has_items(recorded):
        if manifest.get("status") not in {"starting", "failed"}:
            raise EnvironmentError("refusing recovery for an empty ready inventory")
        _load_bound_env(run_dir / "compose.env", manifest.get("compose_env_sha256"))
    discovered = _validated_inventory(
        discover_resources(client, repository, run_dir, project),
        project,
        require_complete=False,
    )
    if _inventory_has_items(recorded) or _inventory_has_items(discovered):
        manifest["docker_resources"] = _reconcile_inventory(
            recorded,
            discovered,
            project,
            require_complete=manifest.get("status") == "ready",
        )
        manifest["status"] = "failed"
        _write_manifest(manifest_path, manifest)
    containers = _recorded_items(manifest, "containers")
    volumes = _recorded_items(manifest, "volumes")
    networks = _recorded_items(manifest, "networks")
    live_items: dict[str, list[dict[str, str]]] = {}
    for kind, items in (("container", containers), ("volume", volumes), ("network", networks)):
        live_items[kind] = [
            item for item in items if _assert_live_ownership(client, kind, item, project)
        ]
    for item in live_items["container"]:
        client.run(["container", "rm", "--force", item["id"]], allow_missing=True)
    for item in live_items["volume"]:
        client.run(["volume", "rm", item["id"]], allow_missing=True)
    for item in live_items["network"]:
        client.run(["network", "rm", item["id"]], allow_missing=True)
    remaining = _validated_inventory(
        discover_resources(client, repository, run_dir, project),
        project,
        require_complete=False,
    )
    if any(remaining[name] for name in ("containers", "volumes", "networks")):
        raise EnvironmentError("cleanup incomplete; recorded run resources remain")
    for path in (run_dir / "connection.env", run_dir / "compose.env", manifest_path):
        path.unlink(missing_ok=True)
    try:
        run_dir.rmdir()
        run_dir.parent.rmdir()
        run_dir.parent.parent.rmdir()
    except OSError:
        pass


def _repository_from_script() -> Path:
    return Path(__file__).resolve().parents[3]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("up", help="start, seed, and verify a new isolated run")
    for name in ("verify", "cleanup"):
        command = subparsers.add_parser(name)
        command.add_argument("--run-id")
    return parser


def _fail(message: str) -> NoReturn:
    print(f"P1-006 environment error: {message}", file=sys.stderr)
    raise SystemExit(1)


def main(arguments: Sequence[str] | None = None) -> int:
    """CLI entry point with safe, non-secret output."""

    options = _parser().parse_args(arguments)
    repository = _repository_from_script()
    try:
        if options.command == "up":
            run_id = start_run(repository)
            print(f"P1-006 isolated environment ready: {run_id}")
            print(f"Connection settings: {STATE_ROOT / run_id / 'connection.env'}")
            print(f"Verify: make phase1-env-verify RUN_ID={run_id}")
            print(f"Cleanup: make phase1-env-clean RUN_ID={run_id}")
        elif options.command == "verify":
            run_id = options.run_id or os.environ.get("RUN_ID", "")
            verify_run(repository, run_id)
            print(f"P1-006 isolated environment verified: {run_id}")
        else:
            run_id = options.run_id or os.environ.get("RUN_ID", "")
            cleanup_run(repository, run_id)
            print(f"P1-006 isolated environment cleaned: {run_id}")
    except EnvironmentError as error:
        _fail(str(error))
    except (
        BotoCoreError,
        ClientError,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        psycopg.Error,
    ) as error:
        _fail(f"operation failed safely ({type(error).__name__}); inspect the run manifest")
    return 0
