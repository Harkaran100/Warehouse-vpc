from __future__ import annotations

import hashlib
import json
import stat
import subprocess
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Self, cast

import pytest

from warehouse_vpc.cloud import dev_environment


class RecordingDocker(dev_environment.Docker):
    def __init__(self, project: str, *, live_project: str | None = None) -> None:
        self.project = project
        self.live_project = live_project or project
        self.commands: list[list[str]] = []
        self.removed: set[tuple[str, str]] = set()

    def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
        del allow_missing
        command = list(arguments)
        self.commands.append(command)
        kind = command[0]
        if kind in {"container", "volume", "network"} and command[1] == "inspect":
            identifier = command[2]
            if (kind, identifier) in self.removed:
                return ""
            if kind == "container":
                container_names = {
                    "container-postgres": "postgres",
                    "container-aws": "aws",
                }
                name = container_names.get(identifier, identifier)
                record = {
                    "Id": identifier,
                    "Name": f"/{name}",
                    "Config": {
                        "Labels": {
                            "com.docker.compose.project": self.live_project,
                            "com.docker.compose.service": name,
                        }
                    },
                }
            else:
                resource = "postgres-data" if kind == "volume" else "isolated"
                resource_label = (
                    "com.docker.compose.volume"
                    if kind == "volume"
                    else "com.docker.compose.network"
                )
                record = {
                    "Id": identifier,
                    "Name": identifier,
                    "Labels": {
                        "com.docker.compose.project": self.live_project,
                        resource_label: resource,
                    },
                }
            if kind == "container":
                record["State"] = {"Health": {"Status": "healthy"}}
            return json.dumps([record])
        if kind == "container" and command[1:3] == ["rm", "--force"]:
            self.removed.add((kind, command[3]))
            return command[3]
        if kind in {"volume", "network"} and command[1] == "rm":
            self.removed.add((kind, command[2]))
            return command[2]
        if kind == "container" and command[1:3] == ["ls", "--all"]:
            return "\n".join(
                identifier
                for identifier in ("container-postgres", "container-aws")
                if ("container", identifier) not in self.removed
            )
        if kind in {"volume", "network"} and command[1:3] == ["ls", "--quiet"]:
            identifier = "volume-data" if kind == "volume" else "network-isolated"
            return "" if (kind, identifier) in self.removed else identifier
        if kind == "compose" and "port" in command:
            service = command[-2]
            return "127.0.0.1:15432" if service == "postgres" else "127.0.0.1:15000"
        raise AssertionError(f"unexpected Docker command: {command}")


def _run_id() -> str:
    return str(uuid.uuid4())


def _manifest(run_id: str) -> dict[str, object]:
    project = dev_environment.compose_project(run_id)
    manifest: dict[str, object] = {
        "manifest_version": dev_environment.MANIFEST_VERSION,
        "ticket": dev_environment.TICKET,
        "environment": dev_environment.ENVIRONMENT,
        "run_id": run_id,
        "compose_project": project,
        "status": "failed",
        "service_resources": {},
        "compose_env_sha256": "0" * 64,
        "connection_env_sha256": None,
        "docker_resources": {
            "containers": [
                {
                    "id": "container-postgres",
                    "name": "postgres",
                    "project": project,
                    "service": "postgres",
                    "resource": "postgres",
                },
                {
                    "id": "container-aws",
                    "name": "aws",
                    "project": project,
                    "service": "aws",
                    "resource": "aws",
                },
            ],
            "volumes": [
                {
                    "id": "volume-data",
                    "name": "volume-data",
                    "project": project,
                    "service": "",
                    "resource": "postgres-data",
                }
            ],
            "networks": [
                {
                    "id": "network-isolated",
                    "name": "network-isolated",
                    "project": project,
                    "service": "",
                    "resource": "isolated",
                }
            ],
        },
    }
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    return manifest


def _ready_run(repository: Path, run_id: str) -> tuple[Path, dict[str, object]]:
    run_dir = dev_environment.resolve_run_directory(repository, run_id)
    run_dir.mkdir(parents=True)
    compose_settings = {
        "P1_POSTGRES_DATABASE": "warehouse_vpc_test",
        "P1_POSTGRES_USER": "warehouse_vpc_test",
        "P1_POSTGRES_PASSWORD": "synthetic-password",
        "P1_POSTGRES_PORT": "15432",
        "P1_AWS_PORT": "15000",
    }
    compose_text = "# generated\n" + "".join(
        f"{key}={value}\n" for key, value in compose_settings.items()
    )
    suffix = run_id.replace("-", "")[:20]
    seed_ids = {
        "organization": str(uuid.uuid4()),
        "facility": str(uuid.uuid4()),
        "agent": str(uuid.uuid4()),
    }
    services: dict[str, object] = {
        "postgresql": {
            "host": "127.0.0.1",
            "port": 15432,
            "database": "warehouse_vpc_test",
            "user": "warehouse_vpc_test",
            "seed_schema": "p1_006_environment",
            "seed_ids": seed_ids,
        },
        "aws_emulator": {"endpoint_url": "http://127.0.0.1:15000", "region": "us-east-1"},
        "object_storage": {
            "bucket": f"wvpc-p1-006-{suffix}",
            "object_key": f"synthetic/{seed_ids['organization']}/environment.json",
            "object_sha256": "1" * 64,
        },
        "secret_manager": {
            "secret_name": f"wvpc/p1-006/{run_id}/synthetic",
            "secret_arn": f"arn:aws:secretsmanager:us-east-1:123456789012:secret:{suffix}",
            "secret_sha256": "2" * 64,
        },
        "authentication": {
            "mode": "test",
            "invite_only": True,
            "user_pool_id": "pool-synthetic",
            "client_id": "client-synthetic",
            "synthetic_username": f"synthetic-{suffix}",
            "token_issued_during_verification": True,
            "password_or_token_persisted": False,
        },
    }
    connection_text = dev_environment._connection_env(
        run_id,
        15432,
        "http://127.0.0.1:15000",
        compose_settings,
        services,
    )
    manifest = _manifest(run_id)
    manifest["status"] = "ready"
    manifest["service_resources"] = services
    manifest["compose_env_sha256"] = hashlib.sha256(compose_text.encode()).hexdigest()
    manifest["connection_env_sha256"] = hashlib.sha256(connection_text.encode()).hexdigest()
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "compose.env").write_text(compose_text, encoding="utf-8")
    (run_dir / "connection.env").write_text(connection_text, encoding="utf-8")
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return run_dir, manifest


def _empty_failed_run(repository: Path, run_id: str) -> tuple[Path, dict[str, object]]:
    run_dir = dev_environment.resolve_run_directory(repository, run_id)
    run_dir.mkdir(parents=True)
    compose_text = "P1_POSTGRES_USER=warehouse_vpc_test\n"
    manifest = _manifest(run_id)
    manifest["docker_resources"] = {"containers": [], "volumes": [], "networks": []}
    manifest["compose_env_sha256"] = hashlib.sha256(compose_text.encode()).hexdigest()
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "compose.env").write_text(compose_text, encoding="utf-8")
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return run_dir, manifest


class _Body:
    def __init__(self, value: bytes) -> None:
        self.value = value

    def read(self) -> bytes:
        return self.value


class _SyntheticAws:
    def __init__(self, state: dict[str, Any]) -> None:
        self.state = state

    def get_object(self, **arguments: object) -> dict[str, Any]:
        assert arguments == {"Bucket": self.state["bucket"], "Key": self.state["object_key"]}
        return cast(dict[str, Any], self.state["object"])

    def get_secret_value(self, **arguments: object) -> dict[str, Any]:
        assert arguments == {"SecretId": self.state["secret_name"]}
        return cast(dict[str, Any], self.state["secret"])

    def describe_user_pool(self, **arguments: object) -> dict[str, Any]:
        assert arguments == {"UserPoolId": self.state["pool_id"]}
        return {"UserPool": self.state["pool"]}

    def describe_user_pool_client(self, **arguments: object) -> dict[str, Any]:
        assert arguments == {
            "UserPoolId": self.state["pool_id"],
            "ClientId": self.state["client_id"],
        }
        return {"UserPoolClient": self.state["client"]}

    def admin_get_user(self, **arguments: object) -> dict[str, Any]:
        assert arguments == {
            "UserPoolId": self.state["pool_id"],
            "Username": self.state["username"],
        }
        return cast(dict[str, Any], self.state["user"])


def _synthetic_aws_state(run_id: str) -> tuple[dict[str, object], dict[str, Any]]:
    suffix = run_id.replace("-", "")[:20]
    organization_id = str(uuid.uuid4())
    body = dev_environment._canonical_json(
        {"run_id": run_id, "synthetic": True, "contains_customer_footage": False}
    )
    bucket = f"wvpc-p1-006-{suffix}"
    object_key = f"synthetic/{organization_id}/environment.json"
    secret_name = f"wvpc/p1-006/{run_id}/synthetic"
    secret_arn = (
        "arn:aws:secretsmanager:us-east-1:123456789012:secret:synthetic"  # noqa: S105 - metadata
    )
    secret_value = f"WVPC_CANARY_{run_id}_RTSP_{'a' * 24}"
    pool_id = "us-east-1_pool"
    client_id = "client-synthetic"
    username = f"synthetic-{suffix}"
    manifest = _manifest(run_id)
    manifest["service_resources"] = {
        "postgresql": {
            "seed_ids": {
                "organization": organization_id,
                "facility": str(uuid.uuid4()),
                "agent": str(uuid.uuid4()),
            }
        },
        "object_storage": {
            "bucket": bucket,
            "object_key": object_key,
            "object_sha256": hashlib.sha256(body).hexdigest(),
        },
        "secret_manager": {
            "secret_name": secret_name,
            "secret_arn": secret_arn,
            "secret_sha256": hashlib.sha256(secret_value.encode()).hexdigest(),
        },
        "authentication": {
            "mode": "test",
            "invite_only": True,
            "user_pool_id": pool_id,
            "client_id": client_id,
            "synthetic_username": username,
            "token_issued_during_verification": True,
            "password_or_token_persisted": False,
        },
    }
    state: dict[str, Any] = {
        "bucket": bucket,
        "object_key": object_key,
        "object": {
            "Body": _Body(body),
            "ContentType": "application/json",
            "ContentLength": len(body),
            "Metadata": {"run-id": run_id, "synthetic-only": "true"},
        },
        "secret_name": secret_name,
        "secret": {"Name": secret_name, "ARN": secret_arn, "SecretString": secret_value},
        "pool_id": pool_id,
        "pool": {
            "Id": pool_id,
            "Name": f"wvpc-p1-006-{suffix}",
            "AdminCreateUserConfig": {"AllowAdminCreateUserOnly": True},
            "Policies": {"PasswordPolicy": {"MinimumLength": 12}},
        },
        "client_id": client_id,
        "client": {
            "UserPoolId": pool_id,
            "ClientId": client_id,
            "ClientName": f"wvpc-p1-006-{suffix}",
            "ExplicitAuthFlows": ["ALLOW_USER_PASSWORD_AUTH"],
        },
        "username": username,
        "user": {"Username": username, "Enabled": True, "UserStatus": "CONFIRMED"},
    }
    return manifest, state


@pytest.mark.parametrize(
    "value",
    [
        "",
        "../outside",
        "00000000-0000-0000-0000-000000000000",
        "A7E32618-3E4A-4ACC-846E-E6FCED6DE890",
        "a7e32618-3e4a-1acc-846e-e6fced6de890",
    ],
)
def test_run_ids_are_canonical_uuid4_values(value: str) -> None:
    with pytest.raises(dev_environment.EnvironmentError, match="UUIDv4"):
        dev_environment.validate_run_id(value)


def test_run_directory_is_bounded_to_isolated_state_root(tmp_path: Path) -> None:
    run_id = _run_id()

    result = dev_environment.resolve_run_directory(tmp_path, run_id)

    assert result == (tmp_path / ".phase1" / "runs" / run_id).resolve()


def test_cleanup_rejects_symlinked_state_root_without_touching_external_files(
    tmp_path: Path,
) -> None:
    repository = tmp_path / "repository"
    external = tmp_path / "external-state"
    (repository / ".phase1").mkdir(parents=True)
    external.mkdir()
    (repository / ".phase1" / "runs").symlink_to(external, target_is_directory=True)
    run_id = _run_id()
    external_run = external / run_id
    external_run.mkdir()
    manifest = _manifest(run_id)
    manifest_path = external_run / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    compose_path = external_run / "compose.env"
    compose_path.write_text("EXTERNAL_MUST_SURVIVE=true\n", encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="symbolic link"):
        dev_environment.cleanup_run(repository, run_id, docker)

    assert manifest_path.is_file()
    assert compose_path.read_text(encoding="utf-8") == "EXTERNAL_MUST_SURVIVE=true\n"
    assert docker.commands == []


def test_private_run_files_are_owner_read_write_only(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "connection.env"

    dev_environment._write_private(target, "SYNTHETIC=true\n")

    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_manifest_guard_rejects_changed_cleanup_scope() -> None:
    run_id = _run_id()
    manifest = _manifest(run_id)
    manifest["compose_project"] = "wvpc-p1-006-deadbeefdead"

    with pytest.raises(dev_environment.EnvironmentError, match="ownership mismatch"):
        dev_environment.validate_manifest(manifest, run_id)


def test_manifest_guard_covers_the_exact_resource_inventory() -> None:
    run_id = _run_id()
    manifest = _manifest(run_id)
    resources = manifest["docker_resources"]
    assert isinstance(resources, dict)
    containers = resources["containers"]
    assert isinstance(containers, list) and isinstance(containers[0], dict)
    containers[0]["id"] = "different-container"

    with pytest.raises(dev_environment.EnvironmentError, match="cleanup guard"):
        dev_environment.validate_manifest(manifest, run_id)


@pytest.mark.parametrize("field", ["service_resources", "connection_env_sha256"])
def test_manifest_guard_covers_every_verification_input(field: str) -> None:
    run_id = _run_id()
    manifest = _manifest(run_id)
    manifest[field] = (
        {"redirect": "http://example.invalid"} if field == "service_resources" else "f" * 64
    )

    with pytest.raises(dev_environment.EnvironmentError, match="cleanup guard"):
        dev_environment.validate_manifest(manifest, run_id)


@pytest.mark.parametrize(
    ("section", "extra_key"),
    [
        ("service_resources", "credential_dump"),
        ("postgresql", "password"),
        ("postgresql.seed_ids", "token"),
        ("aws_emulator", "secret_value"),
        ("object_storage", "password"),
        ("secret_manager", "secret_value"),
        ("authentication", "token"),
        ("docker_resource", "password"),
    ],
)
def test_recomputed_manifest_rejects_unexpected_resource_fields_before_docker_access(
    tmp_path: Path,
    section: str,
    extra_key: str,
) -> None:
    run_id = _run_id()
    run_dir, manifest = _ready_run(tmp_path, run_id)
    services = manifest["service_resources"]
    assert isinstance(services, dict)
    if section == "service_resources":
        services[extra_key] = {"value": "synthetic-sensitive"}
    elif section == "postgresql.seed_ids":
        postgresql = services["postgresql"]
        assert isinstance(postgresql, dict) and isinstance(postgresql["seed_ids"], dict)
        postgresql["seed_ids"][extra_key] = "synthetic-sensitive"
    elif section == "docker_resource":
        docker_resources = manifest["docker_resources"]
        assert isinstance(docker_resources, dict)
        containers = docker_resources["containers"]
        assert isinstance(containers, list) and isinstance(containers[0], dict)
        containers[0][extra_key] = "synthetic-sensitive"
    else:
        target = services[section]
        assert isinstance(target, dict)
        target[extra_key] = "synthetic-sensitive"
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="schema|invalid containers"):
        dev_environment.verify_run(tmp_path, run_id, docker)

    assert docker.commands == []


@pytest.mark.parametrize(
    "field_path",
    [
        "postgresql.host",
        "postgresql.port",
        "postgresql.database",
        "postgresql.user",
        "postgresql.seed_schema",
        "postgresql.seed_ids.organization",
        "postgresql.seed_ids.facility",
        "postgresql.seed_ids.agent",
        "aws_emulator.endpoint_url",
        "aws_emulator.region",
        "object_storage.bucket",
        "object_storage.object_key",
        "object_storage.object_sha256",
        "secret_manager.secret_name",
        "secret_manager.secret_arn",
        "secret_manager.secret_sha256",
        "authentication.mode",
        "authentication.invite_only",
        "authentication.user_pool_id",
        "authentication.client_id",
        "authentication.synthetic_username",
        "authentication.token_issued_during_verification",
        "authentication.password_or_token_persisted",
    ],
)
@pytest.mark.parametrize(
    "replacement",
    [
        {"password": "embedded-sensitive"},
        ["embedded-sensitive"],
    ],
    ids=("object", "list"),
)
def test_recomputed_manifest_rejects_nested_service_leaf_before_docker_access(
    tmp_path: Path,
    field_path: str,
    replacement: object,
) -> None:
    run_id = _run_id()
    run_dir, manifest = _ready_run(tmp_path, run_id)
    target = manifest["service_resources"]
    assert isinstance(target, dict)
    parts = field_path.split(".")
    for part in parts[:-1]:
        target = target[part]
        assert isinstance(target, dict)
    target[parts[-1]] = replacement
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="invalid value"):
        dev_environment.verify_run(tmp_path, run_id, docker)

    assert docker.commands == []


def test_verify_rejects_connection_file_tampering_before_docker_access(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir, manifest = _ready_run(tmp_path, run_id)
    connection_path = run_dir / "connection.env"
    connection_path.write_text(
        connection_path.read_text(encoding="utf-8").replace(
            "@127.0.0.1:15432", "@198.51.100.20:5432"
        ),
        encoding="utf-8",
    )
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="digest does not match"):
        dev_environment.verify_run(tmp_path, run_id, docker)

    assert docker.commands == []


def test_verify_rejects_rehashed_arbitrary_database_endpoint(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir, manifest = _ready_run(tmp_path, run_id)
    connection_path = run_dir / "connection.env"
    changed = connection_path.read_text(encoding="utf-8").replace(
        "@127.0.0.1:15432", "@198.51.100.20:5432"
    )
    connection_path.write_text(changed, encoding="utf-8")
    manifest["connection_env_sha256"] = hashlib.sha256(changed.encode()).hexdigest()
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="disagree with the live run"):
        dev_environment.verify_run(tmp_path, run_id, docker)


def test_verify_rejects_rehashed_arbitrary_service_endpoint(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir, manifest = _ready_run(tmp_path, run_id)
    services = manifest["service_resources"]
    assert isinstance(services, dict) and isinstance(services["aws_emulator"], dict)
    services["aws_emulator"]["endpoint_url"] = "http://198.51.100.20:5000"
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="AWS emulator endpoint inventory"):
        dev_environment.verify_run(tmp_path, run_id, docker)


def test_postgres_password_cannot_override_owned_connection_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = _run_id()
    password = "x@198.51.100.20/evil?application_name="  # noqa: S105 - injection fixture
    settings = {
        "P1_POSTGRES_DATABASE": "warehouse_vpc_test",
        "P1_POSTGRES_USER": "warehouse_vpc_test",
        "P1_POSTGRES_PASSWORD": password,
    }
    seed_ids = {name: str(uuid.uuid4()) for name in ("organization", "facility", "agent")}
    expected_row = (
        uuid.UUID(run_id),
        uuid.UUID(seed_ids["organization"]),
        uuid.UUID(seed_ids["facility"]),
        uuid.UUID(seed_ids["agent"]),
        True,
    )
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class Cursor:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_arguments: object) -> None:
            return None

        def execute(self, sql: str) -> None:
            assert "SELECT run_id" in sql

        def fetchall(self) -> list[tuple[object, ...]]:
            return [expected_row]

    class Connection:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_arguments: object) -> None:
            return None

        def cursor(self) -> Cursor:
            return Cursor()

    def connect(*arguments: object, **keywords: object) -> Connection:
        calls.append((arguments, keywords))
        return Connection()

    monkeypatch.setattr("warehouse_vpc.cloud.dev_environment.psycopg.connect", connect)

    dev_environment._verify_postgres_seed(run_id, 15432, settings, {"seed_ids": seed_ids})

    assert calls == [
        (
            (),
            {
                "host": "127.0.0.1",
                "port": 15432,
                "dbname": "warehouse_vpc_test",
                "user": "warehouse_vpc_test",
                "password": password,
            },
        )
    ]
    exported = dev_environment._database_url(settings, 15432)
    assert "x%40198.51.100.20%2Fevil%3Fapplication_name%3D" in exported
    assert exported.count("@") == 1
    assert "@127.0.0.1:15432/warehouse_vpc_test" in exported


def test_postgres_verification_rejects_additional_seed_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = _run_id()
    seed_ids = {name: str(uuid.uuid4()) for name in ("organization", "facility", "agent")}
    row = (
        uuid.UUID(run_id),
        uuid.UUID(seed_ids["organization"]),
        uuid.UUID(seed_ids["facility"]),
        uuid.UUID(seed_ids["agent"]),
        True,
    )

    class Cursor:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_arguments: object) -> None:
            return None

        def execute(self, _sql: str) -> None:
            return None

        def fetchall(self) -> list[tuple[object, ...]]:
            return [row, row]

    class Connection:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_arguments: object) -> None:
            return None

        def cursor(self) -> Cursor:
            return Cursor()

    monkeypatch.setattr(
        "warehouse_vpc.cloud.dev_environment.psycopg.connect",
        lambda **_keywords: Connection(),
    )

    with pytest.raises(dev_environment.EnvironmentError, match="exactly the intended"):
        dev_environment._verify_postgres_seed(
            run_id,
            15432,
            {
                "P1_POSTGRES_DATABASE": "warehouse_vpc_test",
                "P1_POSTGRES_USER": "warehouse_vpc_test",
                "P1_POSTGRES_PASSWORD": "synthetic",
            },
            {"seed_ids": seed_ids},
        )


def test_aws_verification_accepts_exact_claimed_synthetic_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = _run_id()
    manifest, state = _synthetic_aws_state(run_id)
    client = _SyntheticAws(state)
    monkeypatch.setattr(
        dev_environment,
        "_aws_clients",
        lambda _endpoint: {name: client for name in ("s3", "secretsmanager", "cognito-idp")},
    )

    dev_environment._verify_aws_seed(run_id, "http://127.0.0.1:15000", manifest)


def test_aws_verification_rejects_recomputed_non_canary_secret_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = _run_id()
    manifest, state = _synthetic_aws_state(run_id)
    replacement = "synthetic-but-not-a-run-bound-canary"
    secret_inventory = cast(dict[str, object], manifest["service_resources"])["secret_manager"]
    assert isinstance(secret_inventory, dict)
    secret_inventory["secret_sha256"] = hashlib.sha256(replacement.encode()).hexdigest()
    state["secret"]["SecretString"] = replacement
    client = _SyntheticAws(state)
    monkeypatch.setattr(
        dev_environment,
        "_aws_clients",
        lambda _endpoint: {name: client for name in ("s3", "secretsmanager", "cognito-idp")},
    )

    with pytest.raises(dev_environment.EnvironmentError, match="secret state"):
        dev_environment._verify_aws_seed(run_id, "http://127.0.0.1:15000", manifest)


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("object_metadata", "object content or metadata"),
        ("invite_only", "invite-only"),
        ("client_flow", "client settings"),
        ("disabled_user", "enabled and confirmed"),
    ],
)
def test_aws_verification_rejects_incomplete_claimed_synthetic_state(
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    message: str,
) -> None:
    run_id = _run_id()
    manifest, state = _synthetic_aws_state(run_id)
    if case == "object_metadata":
        state["object"]["Metadata"] = {"run-id": run_id}
    elif case == "invite_only":
        state["pool"]["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"] = False
    elif case == "client_flow":
        state["client"]["ExplicitAuthFlows"] = ["ALLOW_ADMIN_USER_PASSWORD_AUTH"]
    else:
        state["user"]["Enabled"] = False
    client = _SyntheticAws(state)
    monkeypatch.setattr(
        dev_environment,
        "_aws_clients",
        lambda _endpoint: {name: client for name in ("s3", "secretsmanager", "cognito-idp")},
    )

    with pytest.raises(dev_environment.EnvironmentError, match=message):
        dev_environment._verify_aws_seed(run_id, "http://127.0.0.1:15000", manifest)


def test_cleanup_removes_only_manifest_recorded_resources(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir = dev_environment.resolve_run_directory(tmp_path, run_id)
    run_dir.mkdir(parents=True)
    manifest = _manifest(run_id)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "compose.env").write_text("P1_POSTGRES_USER=test\n", encoding="utf-8")
    (run_dir / "connection.env").write_text("SYNTHETIC=true\n", encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    dev_environment.cleanup_run(tmp_path, run_id, docker)

    removal_commands = [
        command
        for command in docker.commands
        if command[:2] in (["container", "rm"], ["volume", "rm"], ["network", "rm"])
    ]
    assert removal_commands == [
        ["container", "rm", "--force", "container-postgres"],
        ["container", "rm", "--force", "container-aws"],
        ["volume", "rm", "volume-data"],
        ["network", "rm", "network-isolated"],
    ]
    assert not run_dir.exists()


def test_cleanup_recovers_and_removes_crash_gap_resources(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir, manifest = _empty_failed_run(tmp_path, run_id)
    docker = RecordingDocker(str(manifest["compose_project"]))

    dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not run_dir.exists()
    assert docker.removed == {
        ("container", "container-postgres"),
        ("container", "container-aws"),
        ("volume", "volume-data"),
        ("network", "network-isolated"),
    }


@pytest.mark.parametrize(
    "live_resources",
    [
        frozenset({("container", "container-postgres")}),
        frozenset(
            {
                ("container", "container-aws"),
                ("volume", "volume-data"),
            }
        ),
        frozenset({("network", "network-isolated")}),
    ],
)
def test_cleanup_recovers_any_canonical_partial_live_subset(
    tmp_path: Path,
    live_resources: frozenset[tuple[str, str]],
) -> None:
    class PartialDocker(RecordingDocker):
        def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
            command = list(arguments)
            kind = command[0]
            if kind == "container" and command[1:3] == ["ls", "--all"]:
                return "\n".join(
                    identifier
                    for resource_kind, identifier in live_resources
                    if resource_kind == "container"
                    and (resource_kind, identifier) not in self.removed
                )
            if kind in {"volume", "network"} and command[1:3] == ["ls", "--quiet"]:
                return "\n".join(
                    identifier
                    for resource_kind, identifier in live_resources
                    if resource_kind == kind and (resource_kind, identifier) not in self.removed
                )
            return super().run(arguments, allow_missing=allow_missing)

    run_id = _run_id()
    run_dir, manifest = _empty_failed_run(tmp_path, run_id)
    docker = PartialDocker(str(manifest["compose_project"]))

    dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not run_dir.exists()
    assert docker.removed == set(live_resources)


def test_cleanup_persists_exact_partial_subset_and_retry_completes(tmp_path: Path) -> None:
    class InterruptingPostgresOnlyDocker(RecordingDocker):
        def __init__(self, project: str) -> None:
            super().__init__(project)
            self.interrupted = False

        def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
            command = list(arguments)
            if command[0:3] == ["container", "ls", "--all"]:
                return (
                    ""
                    if ("container", "container-postgres") in self.removed
                    else "container-postgres"
                )
            if command[0] in {"volume", "network"} and command[1:3] == ["ls", "--quiet"]:
                return ""
            if command[:3] == ["container", "rm", "--force"] and not self.interrupted:
                self.interrupted = True
                raise dev_environment.EnvironmentError("simulated partial cleanup interruption")
            return super().run(arguments, allow_missing=allow_missing)

    run_id = _run_id()
    run_dir, manifest = _empty_failed_run(tmp_path, run_id)
    docker = InterruptingPostgresOnlyDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="partial cleanup interruption"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    persisted = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    dev_environment.validate_manifest(persisted, run_id)
    assert persisted["status"] == "failed"
    assert persisted["docker_resources"] == {
        "containers": [
            {
                "id": "container-postgres",
                "name": "postgres",
                "project": manifest["compose_project"],
                "service": "postgres",
                "resource": "postgres",
            }
        ],
        "volumes": [],
        "networks": [],
    }

    dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not run_dir.exists()
    assert docker.removed == {("container", "container-postgres")}


def test_cleanup_persists_recovered_inventory_before_deletion(tmp_path: Path) -> None:
    class FailingRemovalDocker(RecordingDocker):
        def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
            if list(arguments)[:3] == ["container", "rm", "--force"]:
                raise dev_environment.EnvironmentError("simulated removal interruption")
            return super().run(arguments, allow_missing=allow_missing)

    run_id = _run_id()
    run_dir, manifest = _empty_failed_run(tmp_path, run_id)
    docker = FailingRemovalDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="removal interruption"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    persisted = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    dev_environment.validate_manifest(persisted, run_id)
    assert len(persisted["docker_resources"]["containers"]) == 2
    assert persisted["docker_resources"]["volumes"][0]["resource"] == "postgres-data"


def test_cleanup_reconciles_partial_inventory_and_retry_completes(tmp_path: Path) -> None:
    class InterruptAfterFirstRemoval(RecordingDocker):
        def __init__(self, project: str) -> None:
            super().__init__(project)
            self.interrupted = False

        def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
            command = list(arguments)
            if (
                command[:3] == ["container", "rm", "--force"]
                and self.removed
                and not self.interrupted
            ):
                self.interrupted = True
                raise dev_environment.EnvironmentError("simulated cleanup interruption")
            return super().run(arguments, allow_missing=allow_missing)

    run_id = _run_id()
    run_dir = dev_environment.resolve_run_directory(tmp_path, run_id)
    run_dir.mkdir(parents=True)
    manifest = _manifest(run_id)
    resources = manifest["docker_resources"]
    assert isinstance(resources, dict) and isinstance(resources["containers"], list)
    resources["containers"] = resources["containers"][:1]
    resources["volumes"] = []
    resources["networks"] = []
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = InterruptAfterFirstRemoval(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="cleanup interruption"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    persisted = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    dev_environment.validate_manifest(persisted, run_id)
    assert {item["resource"] for item in persisted["docker_resources"]["containers"]} == {
        "postgres",
        "aws",
    }
    assert persisted["docker_resources"]["volumes"][0]["resource"] == "postgres-data"
    assert persisted["docker_resources"]["networks"][0]["resource"] == "isolated"

    dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not run_dir.exists()
    assert docker.removed == {
        ("container", "container-postgres"),
        ("container", "container-aws"),
        ("volume", "volume-data"),
        ("network", "network-isolated"),
    }


def test_cleanup_rejects_recomputed_extra_inventory_before_docker_access(
    tmp_path: Path,
) -> None:
    run_id = _run_id()
    run_dir = dev_environment.resolve_run_directory(tmp_path, run_id)
    run_dir.mkdir(parents=True)
    manifest = _manifest(run_id)
    resources = manifest["docker_resources"]
    assert isinstance(resources, dict) and isinstance(resources["containers"], list)
    resources["containers"].append(
        {
            "id": "unrelated-container",
            "name": "unrelated",
            "project": manifest["compose_project"],
            "service": "unrelated",
            "resource": "unrelated",
        }
    )
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="outside the Compose definition"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert docker.commands == []


def test_cleanup_rejects_live_logical_resource_id_substitution_before_delete(
    tmp_path: Path,
) -> None:
    class SubstitutionDocker(RecordingDocker):
        def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
            command = list(arguments)
            if command[0:3] == ["container", "ls", "--all"]:
                return "container-postgres-replacement\ncontainer-aws"
            if command[:3] == ["container", "inspect", "container-postgres-replacement"]:
                return json.dumps(
                    [
                        {
                            "Id": "container-postgres-replacement",
                            "Name": "/postgres-replacement",
                            "Config": {
                                "Labels": {
                                    "com.docker.compose.project": self.project,
                                    "com.docker.compose.service": "postgres",
                                }
                            },
                            "State": {"Health": {"Status": "healthy"}},
                        }
                    ]
                )
            return super().run(arguments, allow_missing=allow_missing)

    run_id = _run_id()
    run_dir = dev_environment.resolve_run_directory(tmp_path, run_id)
    run_dir.mkdir(parents=True)
    manifest = _manifest(run_id)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = SubstitutionDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="substituted"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not any(command[1:2] == ["rm"] for command in docker.commands)


def test_cleanup_recovery_rejects_resources_with_unrelated_owner(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir, manifest = _empty_failed_run(tmp_path, run_id)
    docker = RecordingDocker(
        str(manifest["compose_project"]), live_project="unrelated-compose-project"
    )

    with pytest.raises(dev_environment.EnvironmentError, match="invalid ownership"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    persisted = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert persisted["docker_resources"] == {
        "containers": [],
        "volumes": [],
        "networks": [],
    }
    assert not any(command[1:2] == ["rm"] for command in docker.commands)


def test_cleanup_refuses_a_live_resource_with_another_owner(tmp_path: Path) -> None:
    run_id = _run_id()
    run_dir = dev_environment.resolve_run_directory(tmp_path, run_id)
    run_dir.mkdir(parents=True)
    manifest = _manifest(run_id)
    resources = manifest["docker_resources"]
    assert isinstance(resources, dict)
    containers = resources["containers"]
    assert isinstance(containers, list) and isinstance(containers[0], dict)
    containers[0]["project"] = "another-project"
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="ownership"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not any(command[:2] == ["container", "rm"] for command in docker.commands)


@pytest.mark.parametrize(
    ("collection", "replacement"),
    [
        ("containers", "unrelated-container"),
        ("volumes", "unrelated-volume"),
        ("networks", "unrelated-network"),
    ],
)
def test_cleanup_rejects_recomputed_manifest_with_live_id_name_mismatch(
    tmp_path: Path,
    collection: str,
    replacement: str,
) -> None:
    run_id = _run_id()
    run_dir = dev_environment.resolve_run_directory(tmp_path, run_id)
    run_dir.mkdir(parents=True)
    manifest = _manifest(run_id)
    resources = manifest["docker_resources"]
    assert isinstance(resources, dict)
    items = resources[collection]
    assert isinstance(items, list) and isinstance(items[0], dict)
    items[0]["name"] = replacement
    manifest["cleanup_guard"] = dev_environment.manifest_guard(manifest)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    docker = RecordingDocker(str(manifest["compose_project"]))

    with pytest.raises(dev_environment.EnvironmentError, match="identity"):
        dev_environment.cleanup_run(tmp_path, run_id, docker)

    assert not any(command[1:2] == ["rm"] for command in docker.commands)
    assert not any(command[1:3] == ["rm", "--force"] for command in docker.commands)


def test_make_run_id_transport_does_not_reparse_shell_metacharacters(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[3]
    marker = tmp_path / "make-injection-marker"
    payload = f'{_run_id()}"; touch "{marker}"; #'

    completed = subprocess.run(
        [
            "make",
            "--no-print-directory",
            "phase1-env-clean",
            f"RUN_ID={payload}",
        ],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode != 0
    assert "UUIDv4" in completed.stderr
    assert not marker.exists()
    assert "$(RUN_ID)" not in (repository / "Makefile").read_text(encoding="utf-8")


def test_compose_stack_is_pinned_loopback_only_and_health_checked() -> None:
    repository = Path(__file__).resolve().parents[3]
    compose = (repository / dev_environment.COMPOSE_FILE).read_text(encoding="utf-8")

    assert compose.count("@sha256:") == 2
    assert ":latest" not in compose
    assert compose.count("host_ip: 127.0.0.1") == 2
    assert "published: ${P1_POSTGRES_PORT:?generated run setting required}" in compose
    assert "published: ${P1_AWS_PORT:?generated run setting required}" in compose
    assert compose.count("healthcheck:") == 2
    assert compose.count("- isolated") == 2
    assert "network_mode: host" not in compose
    assert "/var/run/docker.sock" not in compose
    assert "AWS_ACCESS_KEY_ID" not in compose
    assert "AWS_SECRET_ACCESS_KEY" not in compose


def test_generated_connection_settings_are_explicitly_test_only() -> None:
    services: dict[str, object] = {
        "authentication": {
            "user_pool_id": "pool-synthetic",
            "client_id": "client-synthetic",
            "synthetic_username": "user-synthetic",
        },
        "object_storage": {"bucket": "bucket-synthetic"},
        "secret_manager": {"secret_name": "secret-synthetic"},
    }

    generated = dev_environment._connection_env(
        _run_id(),
        15432,
        "http://127.0.0.1:15000",
        {
            "P1_POSTGRES_USER": "test",
            "P1_POSTGRES_PASSWORD": "synthetic",
            "P1_POSTGRES_DATABASE": "test",
        },
        services,
    )

    assert "WAREHOUSE_VPC_ENVIRONMENT=test" in generated
    assert "WAREHOUSE_VPC_AUTH_MODE=test" in generated
    assert "AWS_ACCESS_KEY_ID=p1-006-synthetic-access" in generated
    assert "prod" not in generated.lower()
    assert "token=" not in generated.lower()


def test_live_port_resolution_rejects_non_loopback_publication() -> None:
    class PublicPortDocker(dev_environment.Docker):
        def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
            del arguments, allow_missing
            return "0.0.0.0:15432"

    with pytest.raises(dev_environment.EnvironmentError, match="loopback"):
        dev_environment._host_port(PublicPortDocker(), ["compose"], "postgres", 5432)


def test_loopback_port_selection_releases_distinct_kernel_reservations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Reservation:
        def __init__(self, port: int) -> None:
            self.port = port
            self.bound = False
            self.closed = False

        def bind(self, address: tuple[str, int]) -> None:
            assert address == ("127.0.0.1", 0)
            self.bound = True

        def getsockname(self) -> tuple[str, int]:
            return ("127.0.0.1", self.port)

        def close(self) -> None:
            self.closed = True

    reservations = [Reservation(45101), Reservation(45102)]
    monkeypatch.setattr("socket.socket", lambda *_arguments: reservations.pop(0))

    ports = dev_environment._available_loopback_ports(2)

    assert ports == [45101, 45102]
