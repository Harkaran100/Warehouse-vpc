from __future__ import annotations

import json
import stat
from collections.abc import Sequence
from pathlib import Path

import pytest

from warehouse_vpc.cloud.dev_environment import Docker, EnvironmentError
from warehouse_vpc.phase2 import environment


class RecordingDocker(Docker):
    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.running = False

    def run(self, arguments: Sequence[str], *, allow_missing: bool = False) -> str:
        del allow_missing
        command = list(arguments)
        self.commands.append(command)
        if "up" in command:
            self.running = True
            return ""
        if "down" in command:
            self.running = False
            return ""
        if command[-3:] == ["--status", "running", "--services"]:
            return "postgres\naws" if self.running else ""
        raise AssertionError(f"unexpected Docker command: {command}")


def _repository(tmp_path: Path) -> Path:
    (tmp_path / environment.COMPOSE_FILE).write_text("services: {}\n", encoding="utf-8")
    return tmp_path


def _run_id() -> str:
    return "b391b3f2-8b44-4fe0-8b5c-087f279dd066"


def test_phase2_run_uses_distinct_private_state_and_exact_compose_project(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    docker = RecordingDocker()
    run_id = environment.start_run(repository, docker, run_id=_run_id(), ports=(15432, 15000))
    run_dir = environment.resolve_run_directory(repository, run_id)

    assert run_dir == (repository / ".phase2" / "runs" / run_id).resolve()
    assert stat.S_IMODE((run_dir / "compose.env").stat().st_mode) == 0o600
    assert stat.S_IMODE((run_dir / "connection.env").stat().st_mode) == 0o600
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["ticket"] == "P2-003"
    assert manifest["compose_project"].startswith("wvpc-p2-003-")
    assert all("compose.phase1.yaml" not in command for command in docker.commands)
    settings = environment.load_connection_settings(repository, run_id)
    assert settings["WAREHOUSE_VPC_AWS_ENDPOINT_URL"] == "http://127.0.0.1:15000"
    assert settings["WAREHOUSE_VPC_P2_RTSP_URI_CANARY"].startswith("WVPC_P2_CANARY_")


def test_phase2_cleanup_targets_only_its_validated_compose_project(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    docker = RecordingDocker()
    run_id = environment.start_run(repository, docker, run_id=_run_id(), ports=(15432, 15000))

    environment.cleanup_run(repository, run_id, docker)

    down_commands = [command for command in docker.commands if "down" in command]
    assert len(down_commands) == 1
    assert "--project-name" in down_commands[0]
    project = down_commands[0][down_commands[0].index("--project-name") + 1]
    assert project == environment.compose_project(run_id)
    assert "--volumes" in down_commands[0]
    assert not environment.resolve_run_directory(repository, run_id).exists()


def test_phase2_manifest_tampering_refuses_verification_before_docker_access(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    docker = RecordingDocker()
    run_id = environment.start_run(repository, docker, run_id=_run_id(), ports=(15432, 15000))
    manifest_path = environment.resolve_run_directory(repository, run_id) / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["compose_project"] = "wvpc-p1-006-deadbeefdead"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    docker.commands.clear()

    with pytest.raises(EnvironmentError, match="ownership mismatch"):
        environment.verify_run(repository, run_id, docker)

    assert docker.commands == []


@pytest.mark.parametrize("value", ["", "../outside", "B391B3F2-8B44-4FE0-8B5C-087F279DD066"])
def test_phase2_rejects_noncanonical_run_ids_before_path_or_docker_access(value: str) -> None:
    with pytest.raises(EnvironmentError, match="UUIDv4"):
        environment.resolve_run_directory(Path.cwd(), value)
