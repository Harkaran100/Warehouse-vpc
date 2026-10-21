"""Build and locally verify the immutable P4-016 Linux/CUDA container."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from warehouse_vpc.modeling.cuda_training import (
    P4_016_CUDA_BASE_IMAGE,
    P4_016_CUDA_SCANNER_IMAGE,
    P4_016_CUDA_UV_IMAGE,
    build_cuda_container_contract,
)

LOCAL_IMAGE = "warehouse-vpc-p4-016-cuda:checkpoint-2c"
DOCKERFILE = Path("containers/p4-016-cuda/Dockerfile")

_SECURITY_PACKAGE_VERSIONS = (
    "bsdutils=1:2.39.3-9ubuntu6.6",
    "coreutils=9.4-3ubuntu6.3",
    "gzip=1.12-1ubuntu3.2",
    "libattr1=1:2.5.2-1ubuntu0.1",
    "libblkid1=2.39.3-9ubuntu6.6",
    "libc-bin=2.39-0ubuntu8.9",
    "libc6=2.39-0ubuntu8.9",
    "libexpat1=2.6.1-2ubuntu0.6",
    "libmount1=2.39.3-9ubuntu6.6",
    "libpython3.12-minimal=3.12.3-1ubuntu0.17",
    "libpython3.12-stdlib=3.12.3-1ubuntu0.17",
    "libpython3.12t64=3.12.3-1ubuntu0.17",
    "libsmartcols1=2.39.3-9ubuntu6.6",
    "libssl3t64=3.0.13-0ubuntu3.16",
    "libuuid1=2.39.3-9ubuntu6.6",
    "mount=2.39.3-9ubuntu6.6",
    "openssl=3.0.13-0ubuntu3.16",
    "perl-base=5.38.2-3.2ubuntu0.6",
    "python3.12-minimal=3.12.3-1ubuntu0.17",
    "python3.12=3.12.3-1ubuntu0.17",
    "util-linux=2.39.3-9ubuntu6.6",
    "zlib1g=1:1.3.dfsg-3.1ubuntu2.2",
)
_CUDA_OPENCV_DEPENDENCY = "opencv-python-headless==5.0.0.93"
_CUDA_RUNTIME_IMPORT_PROBE = "RUN .venv/bin/python -m warehouse_vpc.cuda_entrypoint build-probe"
_CUDA_RUNTIME_CLEANUP = "&& rm -rf /tmp/warehouse-vpc-runtime /tmp/Ultralytics"
_CUDA_RUNTIME_ROOT = "/tmp/warehouse-vpc-runtime"
_CUDA_FALLBACK_RUNTIME_ROOT = "/tmp/Ultralytics"
_CUDA_RUNTIME_ENVIRONMENT = {
    f"HOME={_CUDA_RUNTIME_ROOT}/home",
    f"MPLCONFIGDIR={_CUDA_RUNTIME_ROOT}/matplotlib",
    "SM_MODEL_DIR=/opt/ml/model",
    "SM_OUTPUT_DIR=/opt/ml/output/data",
    f"TMPDIR={_CUDA_RUNTIME_ROOT}/tmp",
    f"TORCH_HOME={_CUDA_RUNTIME_ROOT}/torch",
    f"XDG_CACHE_HOME={_CUDA_RUNTIME_ROOT}/xdg-cache",
    f"XDG_CONFIG_HOME={_CUDA_RUNTIME_ROOT}/xdg-config",
    f"YOLO_CONFIG_DIR={_CUDA_RUNTIME_ROOT}/yolo",
}


class CudaContainerVerificationError(RuntimeError):
    """The local CUDA image contract or verification failed."""


def verify_dockerfile(repository_root: Path) -> None:
    contract = build_cuda_container_contract(repository_root=repository_root)
    payload = (repository_root / DOCKERFILE).read_text(encoding="utf-8")
    project = tomllib.loads((repository_root / "pyproject.toml").read_text(encoding="utf-8"))
    cuda_dependencies = project.get("project", {}).get("optional-dependencies", {}).get("cuda")
    if cuda_dependencies != [_CUDA_OPENCV_DEPENDENCY]:
        raise CudaContainerVerificationError("CUDA image headless OpenCV dependency is not exact")
    lines = tuple(line.strip() for line in payload.splitlines() if line.strip())
    from_lines = tuple(line for line in lines if line.casefold().startswith("from "))
    if from_lines != (
        f"FROM {P4_016_CUDA_UV_IMAGE} AS uv",
        f"FROM {P4_016_CUDA_BASE_IMAGE}",
    ):
        raise CudaContainerVerificationError("CUDA image bases are not exact immutable digests")
    lower = payload.casefold()
    forbidden = (
        "\nadd ",
        "apt-get upgrade",
        "apt-get dist-upgrade",
        "apt-get full-upgrade",
        "curl ",
        "wget ",
        "git clone",
        "python -m pip",
        "\nrun pip ",
        "expose ",
    )
    if any(token in lower for token in forbidden):
        raise CudaContainerVerificationError("CUDA Dockerfile contains a forbidden instruction")
    if (
        lower.count("apt-get update") != 1
        or lower.count("apt-get install") != 1
        or "apt-get install --yes --no-install-recommends --only-upgrade" not in lower
        or lower.count("apt-get purge") != 1
        or any(
            payload.count(f"\n        {package} \\") != 1 for package in _SECURITY_PACKAGE_VERSIONS
        )
    ):
        raise CudaContainerVerificationError(
            "CUDA Dockerfile security refresh is incomplete or unbounded"
        )
    entrypoint = (
        'ENTRYPOINT ["/opt/warehouse-vpc/.venv/bin/python", "-m", '
        + '"warehouse_vpc.cuda_entrypoint"]'
    )
    required = (
        (
            "uv export --quiet --frozen --no-dev --extra cuda --no-emit-project "
            "--format requirements-txt"
        ),
        "--no-emit-package opencv-python",
        "uv pip install --python .venv/bin/python --no-deps --require-hashes",
        "--reinstall-package pillow",
        (
            "uv pip uninstall --python /usr/bin/python --break-system-packages "
            "certifi pillow pyjwt urllib3 uv"
        ),
        ("apt-get purge --yes libc6-dev libc-dev-bin linux-libc-dev python3-pip python3-wheel"),
        "ARG WAREHOUSE_VPC_REPOSITORY_COMMIT",
        "LABEL org.opencontainers.image.revision=$WAREHOUSE_VPC_REPOSITORY_COMMIT",
        "ENV PYTHONPATH=/opt/warehouse-vpc/src",
        "USER 0:0",
        *tuple(sorted(_CUDA_RUNTIME_ENVIRONMENT)),
        _CUDA_RUNTIME_IMPORT_PROBE,
        _CUDA_RUNTIME_CLEANUP,
        entrypoint,
        'CMD ["build-probe"]',
    )
    if any(token not in payload for token in required):
        raise CudaContainerVerificationError("CUDA Dockerfile is missing a required control")
    if contract.runtime_network_allowed or contract.automatic_downloads_allowed:
        raise CudaContainerVerificationError("CUDA build contract permits runtime network use")


def _run(arguments: Sequence[str], *, cwd: Path, timeout: int) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            arguments,
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CudaContainerVerificationError("local container verifier was unavailable") from error


def clean_repository_commit(repository_root: Path) -> str:
    status = _run(
        ("git", "status", "--porcelain=v1", "--untracked-files=all"),
        cwd=repository_root,
        timeout=30,
    )
    commit = _run(("git", "rev-parse", "HEAD"), cwd=repository_root, timeout=30)
    value = commit.stdout.strip()
    if (
        status.returncode != 0
        or status.stdout
        or commit.returncode != 0
        or len(value) != 40
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise CudaContainerVerificationError(
            "CUDA image verification requires one clean exact repository commit"
        )
    return value


def build_local_image(
    repository_root: Path, *, repository_commit: str, image: str = LOCAL_IMAGE
) -> None:
    result = _run(
        (
            "docker",
            "buildx",
            "build",
            "--platform",
            "linux/amd64",
            "--load",
            "--provenance=false",
            "--sbom=false",
            "--tag",
            image,
            "--build-arg",
            f"WAREHOUSE_VPC_REPOSITORY_COMMIT={repository_commit}",
            "--file",
            DOCKERFILE.as_posix(),
            ".",
        ),
        cwd=repository_root,
        timeout=3_600,
    )
    if result.returncode != 0:
        raise CudaContainerVerificationError("local CUDA image build failed")


def inspect_local_image(
    repository_root: Path, *, repository_commit: str, image: str = LOCAL_IMAGE
) -> str:
    result = _run(("docker", "image", "inspect", image), cwd=repository_root, timeout=60)
    if result.returncode != 0:
        raise CudaContainerVerificationError("local CUDA image is unavailable")
    try:
        values = json.loads(result.stdout)
        item: dict[str, Any] = values[0]
        config: dict[str, Any] = item["Config"]
    except (IndexError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise CudaContainerVerificationError("local CUDA image metadata is invalid") from error
    image_id = item.get("Id")
    labels = config.get("Labels")
    if (
        not isinstance(image_id, str)
        or not image_id.startswith("sha256:")
        or len(image_id) != 71
        or any(character not in "0123456789abcdef" for character in image_id[7:])
        or item.get("Os") != "linux"
        or item.get("Architecture") != "amd64"
        or config.get("User") != "0:0"
        or config.get("Entrypoint")
        != [
            "/opt/warehouse-vpc/.venv/bin/python",
            "-m",
            "warehouse_vpc.cuda_entrypoint",
        ]
        or config.get("Cmd") != ["build-probe"]
        or config.get("ExposedPorts")
        or not isinstance(labels, dict)
        or labels.get("org.opencontainers.image.revision") != repository_commit
    ):
        raise CudaContainerVerificationError("local CUDA image configuration changed")
    environment = set(config.get("Env") or ())
    if not (
        _CUDA_RUNTIME_ENVIRONMENT
        | {
            "PYTHONDONTWRITEBYTECODE=1",
            "PYTHONUNBUFFERED=1",
            "YOLO_OFFLINE=true",
        }
    ).issubset(environment):
        raise CudaContainerVerificationError("local CUDA image offline settings are incomplete")
    return image_id


def run_build_probe(repository_root: Path, *, image: str = LOCAL_IMAGE) -> None:
    for path in (_CUDA_RUNTIME_ROOT, _CUDA_FALLBACK_RUNTIME_ROOT):
        baked_runtime = _run(
            (
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--read-only",
                "--entrypoint",
                "/usr/bin/test",
                image,
                "!",
                "-e",
                path,
            ),
            cwd=repository_root,
            timeout=60,
        )
        if baked_runtime.returncode != 0:
            raise CudaContainerVerificationError("CUDA image contains build-time runtime state")
    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-p4-016-input-") as raw:
        input_root = Path(raw)
        training = input_root / "training"
        control = input_root / "control"
        training.mkdir(mode=0o755)
        control.mkdir(mode=0o755)
        common = (
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--cap-add",
            "CHOWN",
            "--cap-add",
            "DAC_OVERRIDE",
            "--cap-add",
            "FOWNER",
            "--cap-add",
            "SETGID",
            "--cap-add",
            "SETUID",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=0755,uid=0,gid=0",
            "--tmpfs",
            "/opt/ml/model:rw,noexec,nosuid,nodev,size=64m,mode=700,uid=0,gid=0",
            "--tmpfs",
            ("/opt/ml/output/data:rw,noexec,nosuid,nodev,size=64m,mode=700,uid=0,gid=0"),
            "--tmpfs",
            ("/opt/ml/checkpoints:rw,noexec,nosuid,nodev,size=64m,mode=700,uid=0,gid=0"),
            "--mount",
            f"type=bind,src={training},dst=/opt/ml/input/data/training,readonly",
            "--mount",
            f"type=bind,src={control},dst=/opt/ml/input/data/control,readonly",
        )
        result = _run(
            (*common, image, "runtime-contract-probe"),
            cwd=repository_root,
            timeout=300,
        )
        expected = (
            '{"event":"p4-016.cuda-build-probe-passed"}',
            '{"event":"p4-016.cuda-runtime-contract-passed"}',
        )
        lines = tuple(line.strip() for line in result.stdout.splitlines() if line.strip())
        if result.returncode != 0 or lines[-2:] != expected:
            raise CudaContainerVerificationError(
                "local SageMaker-compatible CUDA runtime probe failed"
            )

        rejected = _run(
            (*common, "--user", "65532:65532", image, "runtime-contract-probe"),
            cwd=repository_root,
            timeout=300,
        )
        diagnostic = (
            '{"code":"BOOTSTRAP_USER_UNSAFE","event":"p4-016.cuda-runtime-bootstrap-failed"}'
        )
        rejected_lines = tuple(
            line.strip() for line in rejected.stdout.splitlines() if line.strip()
        )
        if rejected.returncode == 0 or rejected_lines[-1:] != (diagnostic,):
            raise CudaContainerVerificationError(
                "local verifier did not reject the former non-root bootstrap"
            )


def scan_local_image(repository_root: Path, *, image: str = LOCAL_IMAGE) -> None:
    cache = Path(tempfile.gettempdir()) / "warehouse-vpc-p4-016-trivy-cache"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = _run(
        (
            "docker",
            "run",
            "--rm",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--volume",
            "/var/run/docker.sock:/var/run/docker.sock:ro",
            "--volume",
            f"{cache}:/root/.cache/",
            P4_016_CUDA_SCANNER_IMAGE,
            "image",
            "--scanners",
            "vuln",
            "--severity",
            "HIGH,CRITICAL",
            "--exit-code",
            "1",
            "--no-progress",
            image,
        ),
        cwd=repository_root,
        timeout=1_200,
    )
    if result.returncode != 0:
        raise CudaContainerVerificationError(
            "local CUDA image scan found a high/critical issue or could not complete"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--image", default=LOCAL_IMAGE)
    arguments = parser.parse_args()
    repository_root = Path(__file__).resolve().parents[1]
    try:
        repository_commit = clean_repository_commit(repository_root)
        verify_dockerfile(repository_root)
        if arguments.build:
            build_local_image(
                repository_root,
                repository_commit=repository_commit,
                image=arguments.image,
            )
        image_id = inspect_local_image(
            repository_root,
            repository_commit=repository_commit,
            image=arguments.image,
        )
        run_build_probe(repository_root, image=image_id)
        scan_local_image(repository_root, image=image_id)
    except CudaContainerVerificationError as error:
        print(str(error))
        return 1
    print("P4-016 local CUDA container verification passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
