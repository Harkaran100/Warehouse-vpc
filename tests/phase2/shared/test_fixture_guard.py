from __future__ import annotations

from pathlib import Path

import pytest

from tests.phase2.shared.fixture_guard import assert_phase2_fixture_safety


def _fixture_repository(tmp_path: Path, content: str, suffix: str = ".py") -> Path:
    target = tmp_path / "tests" / "phase2" / "cloud" / f"fixture{suffix}"
    target.parent.mkdir(parents=True)
    target.write_text(content, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    ("content", "suffix", "message"),
    [
        ('SOURCE = "' + "rtsp" + '://camera.invalid/live"\n', ".py", "live source URI"),
        ('KEY = "' + "AK" + "IA" + "0123456789ABCDEF" + '"\n', ".py", "credential material"),
        ("synthetic bytes", ".mp4", "video fixture"),
        ('SOURCE = "' + "https" + '://camera.invalid/live"\n', ".py", "non-loopback endpoint"),
        ('SOURCE = "' + "rtsp" + '://camera.invalid/live"\n', ".tsx", "live source URI"),
        ('key: "' + "AK" + "IA" + '0123456789ABCDEF"\n', ".yaml", "credential material"),
        (
            "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nsynthetic\n",
            ".md",
            "credential material",
        ),
    ],
)
def test_fixture_guard_rejects_real_material(
    tmp_path: Path, content: str, suffix: str, message: str
) -> None:
    repository = _fixture_repository(tmp_path, content, suffix)

    with pytest.raises(pytest.fail.Exception, match=message):
        assert_phase2_fixture_safety(repository)


def test_fixture_guard_allows_only_the_exact_svg_namespace_identifier(
    tmp_path: Path,
) -> None:
    repository = _fixture_repository(
        tmp_path,
        'IMAGE = \'<svg xmlns="http://www.w3.org/2000/svg"></svg>\'\n',
    )

    assert_phase2_fixture_safety(repository)

    target = repository / "tests" / "phase2" / "cloud" / "fixture.py"
    target.write_text(
        'IMAGE = \'<svg xmlns="http' + '://www.w3.org/2000/svg/unsafe"></svg>\'\n',
        encoding="utf-8",
    )
    with pytest.raises(pytest.fail.Exception, match="non-loopback endpoint"):
        assert_phase2_fixture_safety(repository)


def test_fixture_guard_includes_phase2_documentation_material(tmp_path: Path) -> None:
    target = tmp_path / "docs" / "build" / "PHASE_02_UNSAFE_FIXTURE.md"
    target.parent.mkdir(parents=True)
    target.write_text(
        "camera source: " + "rtsp" + "://camera.invalid/live\n",
        encoding="utf-8",
    )

    with pytest.raises(pytest.fail.Exception, match="live source URI"):
        assert_phase2_fixture_safety(tmp_path)
