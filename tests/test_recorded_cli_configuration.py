"""Recorded CLI passes selected configuration paths into the runtime."""
from unittest.mock import patch

from scripts.agent import main
from warehouse_vpc.agent.agent import AgentFatalError


def test_recorded_cli_passes_camera_and_profile_paths(tmp_path, monkeypatch):
    clip = tmp_path / "upload.mp4"
    clip.touch()
    monkeypatch.setattr("sys.argv", [
        "agent.py", "--clips", str(clip), "--camera-id", "sample",
        "--wall-start", "2026-08-03T09:00:00-04:00",
        "--db", str(tmp_path / "review.db"),
        "--events-dir", str(tmp_path / "events"),
        "--camera-config", "camera.json", "--profile-config", "profile.json",
    ])
    with patch("scripts.agent.SiteAgent.from_config", side_effect=AgentFatalError("stop")) as create:
        assert main() == 2
    assert create.call_args.kwargs["camera_config"] == "camera.json"
    assert create.call_args.kwargs["profile_config"] == "profile.json"
