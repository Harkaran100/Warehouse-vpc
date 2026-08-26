"""Build immutable P2-026 ARM64 Lambda and static-web artifacts locally."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
BUILD_ROOT = REPOSITORY_ROOT / "build" / "phase2-aws"
LOCK_FILE = REPOSITORY_ROOT / "deployment" / "requirements-cloud.lock"
SOURCE_ROOT = REPOSITORY_ROOT / "src" / "warehouse_vpc"
ZIP_TIMESTAMP = (2020, 1, 1, 0, 0, 0)
LAMBDA_PYTHON_PLATFORM = "aarch64-manylinux_2_28"


class PackagingError(RuntimeError):
    """The immutable deployment package could not be built safely."""


def _run(arguments: list[str], *, cwd: Path = REPOSITORY_ROOT) -> str:
    completed = subprocess.run(
        arguments,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _source_commit() -> str:
    commit = _run(["git", "rev-parse", "HEAD"])
    if len(commit) != 40 or any(character not in "0123456789abcdef" for character in commit):
        raise PackagingError("source commit is unavailable")
    if _run(["git", "status", "--porcelain"]):
        raise PackagingError("deployment packaging requires a clean reviewed commit")
    return commit


def _copy_application(target: Path) -> None:
    package = target / "warehouse_vpc"
    package.mkdir(parents=True)
    shutil.copy2(SOURCE_ROOT / "__init__.py", package / "__init__.py")
    # cloud imports the review and zone data models. Their package initializers
    # are intentionally lightweight so Lambda does not expand into unrelated
    # edge capture, rendering, and local-store modules.
    for directory in ("cloud", "contracts", "observability", "review", "zones"):
        shutil.copytree(
            SOURCE_ROOT / directory,
            package / directory,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    shutil.copy2(REPOSITORY_ROOT / "alembic.ini", target / "alembic.ini")
    shutil.copytree(REPOSITORY_ROOT / "migrations", target / "migrations")


def _write_deterministic_zip(source: Path, destination: Path) -> str:
    digest = hashlib.sha256()
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(item for item in source.rglob("*") if item.is_file()):
            relative = path.relative_to(source).as_posix()
            info = zipfile.ZipInfo(relative, ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            content = path.read_bytes()
            archive.writestr(info, content)
    with destination.open("rb") as artifact:
        for chunk in iter(lambda: artifact.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build() -> dict[str, str]:
    commit = _source_commit()
    output = BUILD_ROOT / commit
    if output.exists():
        raise PackagingError("the immutable output directory already exists")
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-p2-package-") as temporary:
        root = Path(temporary)
        application = root / "application"
        application.mkdir()
        _run(
            [
                "uv", "pip", "install", "--requirements", str(LOCK_FILE),
                "--target", str(application), "--python-platform", LAMBDA_PYTHON_PLATFORM,
                "--python-version", "3.12", "--only-binary", ":all:", "--strict",
            ]
        )
        _copy_application(application)
        _run(["npm", "run", "build", "--workspace", "@warehouse-vpc/web"])
        web_output = REPOSITORY_ROOT / "web" / "out"
        if not (web_output / "index.html").is_file():
            raise PackagingError("static administration export is unavailable")

        application_zip = output / "application.zip"
        web_zip = output / "web.zip"
        application_digest = _write_deterministic_zip(application, application_zip)
        web_digest = _write_deterministic_zip(web_output, web_zip)

    manifest = {
        "application_sha256": application_digest,
        "application_zip": application_zip.relative_to(REPOSITORY_ROOT).as_posix(),
        "source_commit": commit,
        "web_sha256": web_digest,
        "web_zip": web_zip.relative_to(REPOSITORY_ROOT).as_posix(),
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        manifest = build()
    except (OSError, PackagingError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"P2-026 package failed: {error}") from None
    print(json.dumps(manifest, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
