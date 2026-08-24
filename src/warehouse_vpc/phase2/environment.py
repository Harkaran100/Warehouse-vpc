"""Run-scoped, synthetic-only local services for Phase 2 verification.

This module deliberately reuses the Phase 1 Docker command wrapper but owns a
separate manifest root, Compose project prefix, generated settings, and cleanup
scope. It never reads ambient AWS credentials or accepts a source endpoint.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import socket
import stat
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn, cast
from urllib.parse import quote

from warehouse_vpc.cloud.dev_environment import Docker, EnvironmentError, validate_run_id

MANIFEST_VERSION = 1
TICKET = "P2-003"
ENVIRONMENT = "test"
AWS_REGION = "us-east-1"
STATE_ROOT = Path(".phase2/runs")
COMPOSE_FILE = Path("compose.phase2.yaml")
_PROJECT_PATTERN = re.compile(r"^wvpc-p2-003-[0-9a-f]{20}$")
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_CANARY_PATTERN = re.compile(
    r"^WVPC_P2_CANARY_[0-9a-f-]{36}_(RTSP_URI|RTSP_USER|RTSP_PASSWORD)_[0-9a-f]{24}$"
)
_COMPOSE_KEYS = frozenset(
    {
        "P2_POSTGRES_DATABASE",
        "P2_POSTGRES_USER",
        "P2_POSTGRES_PASSWORD",
        "P2_POSTGRES_PORT",
        "P2_AWS_PORT",
    }
)
_CONNECTION_KEYS = frozenset(
    {
        "WAREHOUSE_VPC_ENVIRONMENT",
        "WAREHOUSE_VPC_PHASE2_RUN_ID",
        "WAREHOUSE_VPC_DATABASE_URL",
        "WAREHOUSE_VPC_AWS_REGION",
        "WAREHOUSE_VPC_AWS_ENDPOINT_URL",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "WAREHOUSE_VPC_OBJECT_BUCKET",
        "WAREHOUSE_VPC_P2_RTSP_URI_CANARY",
        "WAREHOUSE_VPC_P2_RTSP_USER_CANARY",
        "WAREHOUSE_VPC_P2_RTSP_PASSWORD_CANARY",
    }
)
_MANIFEST_KEYS = frozenset(
    {
        "manifest_version",
        "ticket",
        "environment",
        "run_id",
        "compose_project",
        "created_at",
        "status",
        "compose_file_sha256",
        "compose_env_sha256",
        "connection_env_sha256",
        "cleanup_guard",
    }
)


def new_run_id() -> str:
    """Create a canonical UUIDv4 isolated-run identifier."""

    import uuid

    return str(uuid.uuid4())


def utc_now() -> str:
    """Return a normalized UTC timestamp for a non-sensitive local manifest."""

    return datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")


def compose_project(run_id: str) -> str:
    """Return a bounded Docker project name distinct from every Phase 1 run."""

    return f"wvpc-p2-003-{validate_run_id(run_id).replace('-', '')[:20]}"


def resolve_run_directory(repository: Path, run_id: str) -> Path:
    """Resolve one Phase 2 state directory without following symlinks."""

    repository_root = repository.resolve()
    if STATE_ROOT.is_absolute() or ".." in STATE_ROOT.parts:
        raise EnvironmentError("Phase 2 state root must be repository-relative")
    current = repository_root
    for part in (*STATE_ROOT.parts, validate_run_id(run_id)):
        current /= part
        if current.is_symlink():
            raise EnvironmentError("Phase 2 state path contains a symbolic link")
    root = (repository_root / STATE_ROOT).resolve()
    try:
        root.relative_to(repository_root)
    except ValueError as error:
        raise EnvironmentError("Phase 2 state root escaped the repository") from error
    candidate = (repository_root / STATE_ROOT / run_id).resolve()
    if candidate.parent != root:
        raise EnvironmentError("Phase 2 run directory escaped the isolated state root")
    return candidate


def _canonical_json(value: Mapping[str, object]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _manifest_payload(manifest: Mapping[str, object]) -> dict[str, object]:
    return {key: manifest[key] for key in _MANIFEST_KEYS - {"cleanup_guard"}}


def manifest_guard(manifest: Mapping[str, object]) -> str:
    """Bind the complete declared cleanup scope without storing a secret."""

    return hashlib.sha256(_canonical_json(_manifest_payload(manifest))).hexdigest()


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
        raise EnvironmentError("cannot read Phase 2 run manifest") from error
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise EnvironmentError("Phase 2 run manifest must be a JSON object")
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
        if separator != "=" or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise EnvironmentError("generated Phase 2 settings are malformed")
        result[key] = value
    return result


def _load_bound_env(path: Path, expected_digest: object) -> tuple[str, dict[str, str]]:
    if not isinstance(expected_digest, str) or _DIGEST_PATTERN.fullmatch(expected_digest) is None:
        raise EnvironmentError("generated Phase 2 settings digest is missing")
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise EnvironmentError("cannot read generated Phase 2 settings") from error
    if not secrets.compare_digest(hashlib.sha256(raw).hexdigest(), expected_digest):
        raise EnvironmentError("generated Phase 2 settings digest does not match")
    return text, _parse_env(text)


def _validate_manifest(manifest: Mapping[str, object], run_id: str) -> None:
    validated_run_id = validate_run_id(run_id)
    if set(manifest) != _MANIFEST_KEYS:
        raise EnvironmentError("Phase 2 manifest has an unexpected schema")
    expected = {
        "manifest_version": MANIFEST_VERSION,
        "ticket": TICKET,
        "environment": ENVIRONMENT,
        "run_id": validated_run_id,
        "compose_project": compose_project(validated_run_id),
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise EnvironmentError(f"Phase 2 manifest ownership mismatch: {key}")
    if manifest.get("status") not in {"starting", "ready", "failed"}:
        raise EnvironmentError("Phase 2 manifest has an invalid status")
    created_at = manifest.get("created_at")
    if not isinstance(created_at, str) or not created_at.endswith("Z"):
        raise EnvironmentError("Phase 2 manifest has no valid creation timestamp")
    for key in ("compose_file_sha256", "compose_env_sha256"):
        value = manifest.get(key)
        if not isinstance(value, str) or _DIGEST_PATTERN.fullmatch(value) is None:
            raise EnvironmentError(f"Phase 2 manifest has no valid {key}")
    connection_digest = manifest.get("connection_env_sha256")
    if connection_digest is not None and (
        not isinstance(connection_digest, str) or _DIGEST_PATTERN.fullmatch(connection_digest) is None
    ):
        raise EnvironmentError("Phase 2 manifest has an invalid connection settings digest")
    if manifest.get("status") == "ready" and connection_digest is None:
        raise EnvironmentError("ready Phase 2 manifest has no connection settings digest")
    guard = manifest.get("cleanup_guard")
    if not isinstance(guard, str) or not secrets.compare_digest(guard, manifest_guard(manifest)):
        raise EnvironmentError("Phase 2 manifest cleanup guard is missing or invalid")


def _available_loopback_ports(count: int) -> list[int]:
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


def _compose_settings(postgres_port: int, aws_port: int) -> dict[str, str]:
    return {
        "P2_POSTGRES_DATABASE": "warehouse_vpc_phase2_test",
        "P2_POSTGRES_USER": "warehouse_vpc_phase2_test",
        "P2_POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "P2_POSTGRES_PORT": str(postgres_port),
        "P2_AWS_PORT": str(aws_port),
    }


def _validate_compose_settings(settings: Mapping[str, str]) -> None:
    if set(settings) != _COMPOSE_KEYS:
        raise EnvironmentError("generated Phase 2 Compose settings have unexpected keys")
    if settings["P2_POSTGRES_DATABASE"] != "warehouse_vpc_phase2_test":
        raise EnvironmentError("generated Phase 2 database name is invalid")
    if settings["P2_POSTGRES_USER"] != "warehouse_vpc_phase2_test":
        raise EnvironmentError("generated Phase 2 database user is invalid")
    if not settings["P2_POSTGRES_PASSWORD"]:
        raise EnvironmentError("generated Phase 2 database password is missing")
    for key in ("P2_POSTGRES_PORT", "P2_AWS_PORT"):
        if not settings[key].isdigit() or not 1 <= int(settings[key]) <= 65535:
            raise EnvironmentError("generated Phase 2 loopback port is invalid")


def _env_text(comment: str, values: Mapping[str, str]) -> str:
    return comment + "\n" + "".join(f"{key}={value}\n" for key, value in values.items())


def _connection_env(run_id: str, settings: Mapping[str, str]) -> str:
    password = quote(settings["P2_POSTGRES_PASSWORD"], safe="")
    user = quote(settings["P2_POSTGRES_USER"], safe="")
    database = quote(settings["P2_POSTGRES_DATABASE"], safe="")
    suffix = run_id.replace("-", "")[:20]
    canaries = {
        kind: f"WVPC_P2_CANARY_{run_id}_{kind}_{secrets.token_hex(12)}"
        for kind in ("RTSP_URI", "RTSP_USER", "RTSP_PASSWORD")
    }
    values = {
        "WAREHOUSE_VPC_ENVIRONMENT": ENVIRONMENT,
        "WAREHOUSE_VPC_PHASE2_RUN_ID": run_id,
        "WAREHOUSE_VPC_DATABASE_URL": (
            f"postgresql://{user}:{password}@127.0.0.1:{settings['P2_POSTGRES_PORT']}/{database}"
        ),
        "WAREHOUSE_VPC_AWS_REGION": AWS_REGION,
        "WAREHOUSE_VPC_AWS_ENDPOINT_URL": f"http://127.0.0.1:{settings['P2_AWS_PORT']}",
        "AWS_ACCESS_KEY_ID": "p2-003-synthetic-access",
        "AWS_SECRET_ACCESS_KEY": "p2-003-synthetic-secret",
        "WAREHOUSE_VPC_OBJECT_BUCKET": f"wvpc-p2-003-{suffix}",
        "WAREHOUSE_VPC_P2_RTSP_URI_CANARY": canaries["RTSP_URI"],
        "WAREHOUSE_VPC_P2_RTSP_USER_CANARY": canaries["RTSP_USER"],
        "WAREHOUSE_VPC_P2_RTSP_PASSWORD_CANARY": canaries["RTSP_PASSWORD"],
    }
    return _env_text("# Generated synthetic P2-003 settings. Do not commit.", values)


def _validate_connection_settings(settings: Mapping[str, str], run_id: str) -> None:
    if set(settings) != _CONNECTION_KEYS:
        raise EnvironmentError("generated Phase 2 connection settings have unexpected keys")
    if settings["WAREHOUSE_VPC_ENVIRONMENT"] != ENVIRONMENT:
        raise EnvironmentError("generated Phase 2 environment is invalid")
    if settings["WAREHOUSE_VPC_PHASE2_RUN_ID"] != run_id:
        raise EnvironmentError("generated Phase 2 run identity is invalid")
    if settings["WAREHOUSE_VPC_AWS_REGION"] != AWS_REGION:
        raise EnvironmentError("generated Phase 2 AWS region is invalid")
    endpoint_match = re.fullmatch(
        r"http://127\.0\.0\.1:([0-9]{1,5})", settings["WAREHOUSE_VPC_AWS_ENDPOINT_URL"]
    )
    if endpoint_match is None or not 1 <= int(endpoint_match.group(1)) <= 65535:
        raise EnvironmentError("generated Phase 2 AWS endpoint is not loopback-only")
    for key in (
        "WAREHOUSE_VPC_P2_RTSP_URI_CANARY",
        "WAREHOUSE_VPC_P2_RTSP_USER_CANARY",
        "WAREHOUSE_VPC_P2_RTSP_PASSWORD_CANARY",
    ):
        if _CANARY_PATTERN.fullmatch(settings[key]) is None:
            raise EnvironmentError("generated Phase 2 source canary is invalid")


def _expected_services(docker: Docker, compose: Sequence[str]) -> set[str]:
    return {line for line in docker.run([*compose, "ps", "--status", "running", "--services"]).splitlines() if line}


def _manifest(
    run_id: str,
    compose_file: Path,
    compose_text: str,
) -> dict[str, object]:
    return {
        "manifest_version": MANIFEST_VERSION,
        "ticket": TICKET,
        "environment": ENVIRONMENT,
        "run_id": run_id,
        "compose_project": compose_project(run_id),
        "created_at": utc_now(),
        "status": "starting",
        "compose_file_sha256": hashlib.sha256(compose_file.read_bytes()).hexdigest(),
        "compose_env_sha256": hashlib.sha256(compose_text.encode("utf-8")).hexdigest(),
        "connection_env_sha256": None,
        "cleanup_guard": "",
    }


def load_connection_settings(repository: Path, run_id: str) -> dict[str, str]:
    """Load validated private local settings for a future P2 cloud test fixture."""

    run_dir = resolve_run_directory(repository.resolve(), run_id)
    manifest = _load_json(run_dir / "manifest.json")
    _validate_manifest(manifest, run_id)
    if manifest["status"] != "ready":
        raise EnvironmentError("Phase 2 run is not ready for test settings")
    _, settings = _load_bound_env(run_dir / "connection.env", manifest["connection_env_sha256"])
    _validate_connection_settings(settings, run_id)
    return settings


def verify_run(repository: Path, run_id: str, docker: Docker | None = None) -> None:
    """Verify one exact Phase 2 local run without contacting real AWS."""

    repository = repository.resolve()
    run_dir = resolve_run_directory(repository, run_id)
    manifest = _load_json(run_dir / "manifest.json")
    _validate_manifest(manifest, run_id)
    if manifest["status"] != "ready":
        raise EnvironmentError("Phase 2 run is not ready for verification")
    compose_file = repository / COMPOSE_FILE
    if not compose_file.is_file() or not secrets.compare_digest(
        hashlib.sha256(compose_file.read_bytes()).hexdigest(), str(manifest["compose_file_sha256"])
    ):
        raise EnvironmentError("Phase 2 Compose definition changed after startup")
    _, compose_settings = _load_bound_env(run_dir / "compose.env", manifest["compose_env_sha256"])
    _validate_compose_settings(compose_settings)
    connection_settings = load_connection_settings(repository, run_id)
    if connection_settings["WAREHOUSE_VPC_AWS_ENDPOINT_URL"] != (
        f"http://127.0.0.1:{compose_settings['P2_AWS_PORT']}"
    ):
        raise EnvironmentError("Phase 2 AWS endpoint disagrees with generated Compose settings")
    expected_database_fragment = (
        f"@127.0.0.1:{compose_settings['P2_POSTGRES_PORT']}/{compose_settings['P2_POSTGRES_DATABASE']}"
    )
    if expected_database_fragment not in connection_settings["WAREHOUSE_VPC_DATABASE_URL"]:
        raise EnvironmentError("Phase 2 database URL disagrees with generated Compose settings")
    client = docker or Docker()
    services = _expected_services(
        client,
        _compose_arguments(repository, run_dir, str(manifest["compose_project"])),
    )
    if services != {"postgres", "aws"}:
        raise EnvironmentError("Phase 2 local services are not both healthy and isolated")


def start_run(
    repository: Path,
    docker: Docker | None = None,
    *,
    run_id: str | None = None,
    ports: tuple[int, int] | None = None,
) -> str:
    """Create, start, and verify one P2-specific synthetic Docker environment."""

    repository = repository.resolve()
    compose_file = repository / COMPOSE_FILE
    if not compose_file.is_file():
        raise EnvironmentError(f"missing Phase 2 Compose definition: {compose_file}")
    generated_run_id = validate_run_id(run_id) if run_id is not None else new_run_id()
    run_dir = resolve_run_directory(repository, generated_run_id)
    run_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    postgres_port, aws_port = ports if ports is not None else tuple(_available_loopback_ports(2))
    if not all(isinstance(port, int) and 1 <= port <= 65535 for port in (postgres_port, aws_port)):
        raise EnvironmentError("Phase 2 loopback ports are invalid")
    settings = _compose_settings(postgres_port, aws_port)
    compose_text = _env_text("# Generated synthetic P2-003 Compose settings. Do not commit.", settings)
    _write_private(run_dir / "compose.env", compose_text)
    manifest = _manifest(generated_run_id, compose_file, compose_text)
    _write_manifest(run_dir / "manifest.json", manifest)
    client = docker or Docker()
    compose = _compose_arguments(repository, run_dir, str(manifest["compose_project"]))
    try:
        client.run([*compose, "up", "--detach", "--wait", "--wait-timeout", "120"])
        connection_text = _connection_env(generated_run_id, settings)
        _write_private(run_dir / "connection.env", connection_text)
        manifest["connection_env_sha256"] = hashlib.sha256(connection_text.encode("utf-8")).hexdigest()
        manifest["status"] = "ready"
        _write_manifest(run_dir / "manifest.json", manifest)
        verify_run(repository, generated_run_id, client)
    except BaseException:
        manifest["status"] = "failed"
        _write_manifest(run_dir / "manifest.json", manifest)
        raise
    return generated_run_id


def cleanup_run(repository: Path, run_id: str, docker: Docker | None = None) -> None:
    """Remove only the exact P2 Compose project named by a validated manifest."""

    repository = repository.resolve()
    run_dir = resolve_run_directory(repository, run_id)
    manifest_path = run_dir / "manifest.json"
    manifest = _load_json(manifest_path)
    _validate_manifest(manifest, run_id)
    project = str(manifest["compose_project"])
    if _PROJECT_PATTERN.fullmatch(project) is None:
        raise EnvironmentError("Phase 2 Compose project is invalid")
    compose_file = repository / COMPOSE_FILE
    if not compose_file.is_file() or not secrets.compare_digest(
        hashlib.sha256(compose_file.read_bytes()).hexdigest(), str(manifest["compose_file_sha256"])
    ):
        raise EnvironmentError("Phase 2 Compose definition changed; refusing cleanup")
    client = docker or Docker()
    compose = _compose_arguments(repository, run_dir, project)
    client.run([*compose, "down", "--volumes", "--remove-orphans"], allow_missing=True)
    if _expected_services(client, compose):
        raise EnvironmentError("Phase 2 cleanup is incomplete; local services remain")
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
    subparsers.add_parser("up", help="start and verify a new synthetic local run")
    for name in ("verify", "cleanup"):
        command = subparsers.add_parser(name)
        command.add_argument("--run-id")
    return parser


def _fail(message: str) -> NoReturn:
    print(f"P2-003 environment error: {message}", file=sys.stderr)
    raise SystemExit(1)


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the P2 environment CLI with only run IDs and local paths in output."""

    options = _parser().parse_args(arguments)
    repository = _repository_from_script()
    try:
        if options.command == "up":
            run_id = start_run(repository)
            print(f"P2-003 isolated environment ready: {run_id}")
            print(f"Connection settings: {STATE_ROOT / run_id / 'connection.env'}")
            print(f"Verify: make phase2-env-verify RUN_ID={run_id}")
            print(f"Cleanup: make phase2-env-clean RUN_ID={run_id}")
        else:
            run_id = options.run_id or os.environ.get("RUN_ID", "")
            if options.command == "verify":
                verify_run(repository, run_id)
                print(f"P2-003 isolated environment verified: {run_id}")
            else:
                cleanup_run(repository, run_id)
                print(f"P2-003 isolated environment cleaned: {run_id}")
    except (EnvironmentError, OSError, TypeError, ValueError) as error:
        _fail(str(error))
    return 0
