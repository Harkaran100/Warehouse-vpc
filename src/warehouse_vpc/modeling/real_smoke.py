"""Exact, network-denied P4-009 YOLO26s runtime smoke."""

from __future__ import annotations

import contextlib
import hashlib
import os
import platform
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, cast

import psutil
from pydantic import Field, Strict, StringConstraints, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.annotations import SourceAdapterMetadata
from warehouse_vpc.modeling.intake import (
    ModelInputAdmissionError,
    open_modeling_workspace,
    verify_admitted_input,
)
from warehouse_vpc.modeling.manifests import ManifestKind, ManifestReference
from warehouse_vpc.modeling.source_adapters import SourceAdapterError, YoloDirectorySourceAdapter
from warehouse_vpc.modeling.training import NetworkIsolationMode

RUNTIME_SMOKE_SCHEMA_VERSION = 1
MAX_RUNTIME_SMOKE_REPORT_BYTES = 64 * 1024
RUNTIME_SMOKE_WALL_TIME_SECONDS = 600
RUNTIME_SMOKE_MAX_DETECTIONS = 100
MAX_RUNTIME_RUNNER_FILE_BYTES = 2 * 1024 * 1024
P4_009_MODEL_SHA256 = "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"
P4_009_MODEL_SOURCE_MANIFEST_SHA256 = (
    "21c7184997a189207c35df8f7546cf455c5752bb0a8ac5118bf785aaec944e30"
)
P4_009_DATASET_SHA256 = "f7bed14c48a8dc30f2ae3c9ca7f0e5b83fd498da3c334ae48674a4c3c3b8e901"
P4_009_DATASET_SOURCE_MANIFEST_SHA256 = (
    "899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb"
)
P4_009_CLASS_NAMES = ("AMR", "cart", "forklift", "ladder", "pallet", "palletjack", "person")
P4_009_TORCH_VERSION = "2.13.0"
P4_009_ULTRALYTICS_VERSION = "8.4.114"
_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"
_SANDBOX_PROFILE_SHA256 = "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_009_NETWORK_SANDBOX"
_RUNNER_SOURCE_PATHS = (
    PurePosixPath("scripts/phase4_mac_mps_smoke.py"),
    PurePosixPath("src/warehouse_vpc/modeling/annotations.py"),
    PurePosixPath("src/warehouse_vpc/modeling/intake.py"),
    PurePosixPath("src/warehouse_vpc/modeling/real_smoke.py"),
    PurePosixPath("src/warehouse_vpc/modeling/source_adapters.py"),
)

type RuntimeVersion = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9.+-]+$"),
]
type PositiveDimension = Annotated[int, Strict(), Field(ge=1, le=32_768)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]


class RuntimeSmokeOutcome(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class RuntimeSmokeFailureCode(StrEnum):
    HOST_MISMATCH = "host-mismatch"
    INPUT_VERIFICATION_FAILED = "input-verification-failed"
    DATASET_SLICE_INVALID = "dataset-slice-invalid"
    MPS_UNAVAILABLE = "mps-unavailable"
    FRAMEWORK_MISMATCH = "framework-mismatch"
    MODEL_LOAD_FAILED = "model-load-failed"
    INFERENCE_FAILED = "inference-failed"
    WALL_TIME_EXCEEDED = "wall-time-exceeded"
    SANDBOX_EXECUTION_FAILED = "sandbox-execution-failed"
    REPORT_PERSISTENCE_FAILED = "report-persistence-failed"
    TEMPORARY_CLEANUP_FAILED = "temporary-cleanup-failed"


class MacMpsRuntimeSmokeReportV1(ContractModel):
    schema_version: Literal[1] = 1
    command_id: Literal["phase4-mac-mps-runtime-smoke"] = "phase4-mac-mps-runtime-smoke"
    authorization_reference: Literal["p4-009.g4-input"] = "p4-009.g4-input"
    outcome: RuntimeSmokeOutcome
    failure_code: RuntimeSmokeFailureCode | None = None
    model_sha256: Literal["646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"] = (
        "646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b"
    )
    model_source_manifest_sha256: Literal[
        "21c7184997a189207c35df8f7546cf455c5752bb0a8ac5118bf785aaec944e30"
    ] = "21c7184997a189207c35df8f7546cf455c5752bb0a8ac5118bf785aaec944e30"
    dataset_sha256: Literal["f7bed14c48a8dc30f2ae3c9ca7f0e5b83fd498da3c334ae48674a4c3c3b8e901"] = (
        "f7bed14c48a8dc30f2ae3c9ca7f0e5b83fd498da3c334ae48674a4c3c3b8e901"
    )
    dataset_source_manifest_sha256: Literal[
        "899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb"
    ] = "899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb"
    runner_bundle_sha256: Sha256Digest | None = None
    network_profile_sha256: Literal[
        "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    ] = "80de7c41c4cac0234db39d259c29450b17c4e5768f24bc7dd9f9f8c75d2c12a3"
    source_media_sha256: Sha256Digest | None = None
    platform_os: Literal["darwin"] | None = None
    platform_architecture: Literal["arm64"] | None = None
    accelerator: Literal["mps"] | None = None
    network_isolation: Literal[NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL] = (
        NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL
    )
    torch_version: RuntimeVersion | None = None
    ultralytics_version: RuntimeVersion | None = None
    input_width: PositiveDimension | None = None
    input_height: PositiveDimension | None = None
    detections_observed: NonNegativeCount | None = None
    wall_time_milliseconds: NonNegativeCount | None = None
    process_resident_bytes: NonNegativeCount | None = None
    mps_driver_allocated_bytes: NonNegativeCount | None = None

    @model_validator(mode="after")
    def _validate_outcome(self) -> MacMpsRuntimeSmokeReportV1:
        observations = (
            self.runner_bundle_sha256,
            self.source_media_sha256,
            self.platform_os,
            self.platform_architecture,
            self.accelerator,
            self.torch_version,
            self.ultralytics_version,
            self.input_width,
            self.input_height,
            self.detections_observed,
            self.wall_time_milliseconds,
            self.process_resident_bytes,
            self.mps_driver_allocated_bytes,
        )
        if self.outcome is RuntimeSmokeOutcome.SUCCEEDED:
            if self.failure_code is not None or any(value is None for value in observations):
                raise ValueError("successful runtime smoke requires complete observations")
            if self.wall_time_milliseconds == 0:
                raise ValueError("successful runtime smoke requires a positive duration")
        elif self.failure_code is None or any(value is not None for value in observations):
            raise ValueError("failed runtime smoke requires only one safe failure code")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=MAX_RUNTIME_SMOKE_REPORT_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> MacMpsRuntimeSmokeReportV1:
        value = parse_json_strict(raw, max_bytes=MAX_RUNTIME_SMOKE_REPORT_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("runtime smoke report version is invalid")
        return cls.model_validate(value)


def _failed(code: RuntimeSmokeFailureCode) -> MacMpsRuntimeSmokeReportV1:
    return MacMpsRuntimeSmokeReportV1(outcome=RuntimeSmokeOutcome.FAILED, failure_code=code)


class _TemporaryCleanupError(Exception):
    pass


def _stable_runner_file(repository_root: Path, relative: PurePosixPath) -> bytes:
    current = repository_root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise ValueError("runtime smoke runner cannot traverse a symbolic link")
    try:
        path = current.resolve(strict=True)
        path.relative_to(repository_root)
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_RUNTIME_RUNNER_FILE_BYTES:
                raise ValueError("runtime smoke runner file is invalid")
            content = handle.read(MAX_RUNTIME_RUNNER_FILE_BYTES + 1)
            after = os.fstat(handle.fileno())
        current_state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise ValueError("runtime smoke runner file is unavailable") from error
    signatures = {
        (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )
        for value in (before, after, current_state)
    }
    if len(content) != before.st_size or len(signatures) != 1:
        raise ValueError("runtime smoke runner file changed while it was read")
    return content


def runtime_smoke_runner_digest(repository_root: Path) -> str:
    """Bind a smoke report to the exact bounded source files that executed it."""

    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise ValueError("runtime smoke repository root is invalid")
    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise ValueError("runtime smoke repository root is unavailable") from error
    if not root.is_dir():
        raise ValueError("runtime smoke repository root must be a directory")
    digest = hashlib.sha256()
    for relative in _RUNNER_SOURCE_PATHS:
        encoded_path = relative.as_posix().encode("utf-8")
        content = _stable_runner_file(root, relative)
        digest.update(len(encoded_path).to_bytes(4, "big"))
        digest.update(encoded_path)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


@contextlib.contextmanager
def _temporary_runtime_directory(parent: Path) -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="p4-009-runtime-", dir=parent))
    root.chmod(0o700)
    try:
        yield root
    finally:
        try:
            shutil.rmtree(root)
        except OSError as error:
            raise _TemporaryCleanupError from error
        if root.exists():
            raise _TemporaryCleanupError


def build_sandboxed_runtime_smoke_command(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> tuple[str, ...]:
    """Build the only supported real-smoke invocation: macOS deny-network first."""

    values = (python_executable, entry_point, repository_root, storage_volume)
    if any(not value.is_absolute() for value in values):
        raise ValueError("runtime smoke paths must be absolute")
    return (
        "/usr/bin/sandbox-exec",
        "-p",
        _SANDBOX_PROFILE,
        os.fspath(python_executable),
        os.fspath(entry_point),
        "--inside-network-sandbox",
        "--repository-root",
        os.fspath(repository_root),
        "--storage-volume",
        os.fspath(storage_volume),
    )


def _sample_image_path(payload: Path, sample_id: str) -> Path:
    candidates: list[tuple[str, Path]] = []
    for partition in ("test", "train", "valid"):
        image_root = payload / partition / "images"
        for path in image_root.iterdir():
            if path.name.startswith(".") or not path.is_file() or path.is_symlink():
                continue
            relative = PurePosixPath(partition, "images", path.name)
            identity = f"sample-{hashlib.sha256(relative.as_posix().encode('utf-8')).hexdigest()}"
            candidates.append((identity, path))
    selected = next((path for identity, path in sorted(candidates) if identity == sample_id), None)
    if selected is None:
        raise SourceAdapterError("bounded source sample media is unavailable")
    return selected


def _timeout(_signum: int, _frame: object) -> None:
    raise TimeoutError


def execute_network_denied_runtime_smoke(
    *, repository_root: Path, storage_volume: Path
) -> MacMpsRuntimeSmokeReportV1:
    """Execute one admitted-image inference; caller must be the deny-network wrapper."""

    if os.environ.get(_SANDBOX_MARKER) != "1":
        return _failed(RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED)
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        return _failed(RuntimeSmokeFailureCode.HOST_MISMATCH)

    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(RUNTIME_SMOKE_WALL_TIME_SECONDS)
    stage = RuntimeSmokeFailureCode.INPUT_VERIFICATION_FAILED
    started = time.monotonic_ns()
    try:
        runner_bundle_sha256 = runtime_smoke_runner_digest(repository_root)
        workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
        model = verify_admitted_input(workspace, P4_009_MODEL_SHA256)
        dataset = verify_admitted_input(workspace, P4_009_DATASET_SHA256)
        if (
            model.record.source_asset.manifest_digest != P4_009_MODEL_SOURCE_MANIFEST_SHA256
            or dataset.record.source_asset.manifest_digest != P4_009_DATASET_SOURCE_MANIFEST_SHA256
        ):
            return _failed(RuntimeSmokeFailureCode.INPUT_VERIFICATION_FAILED)

        stage = RuntimeSmokeFailureCode.DATASET_SLICE_INVALID
        adapter = YoloDirectorySourceAdapter(
            metadata=SourceAdapterMetadata(
                source_asset=ManifestReference(
                    manifest_kind=ManifestKind.SOURCE_ASSET,
                    manifest_digest=P4_009_DATASET_SOURCE_MANIFEST_SHA256,
                ),
                source_namespace="addverb-warehouse",
                source_version="1-yolo26",
            ),
            dataset_root=dataset.directory / "payload",
            class_names=P4_009_CLASS_NAMES,
        )
        sample = next(iter(adapter.iter_samples()))
        image_path = _sample_image_path(dataset.directory / "payload", sample.source_sample_id)

        with _temporary_runtime_directory(workspace.runs) as temporary_root:
            model_path = temporary_root / "yolo26s.pt"
            shutil.copyfile(model.directory / "source.blob", model_path)
            model_path.chmod(0o600)
            if hashlib.sha256(model_path.read_bytes()).hexdigest() != P4_009_MODEL_SHA256:
                return _failed(RuntimeSmokeFailureCode.INPUT_VERIFICATION_FAILED)
            image_copy = temporary_root / f"source{image_path.suffix.lower()}"
            shutil.copyfile(image_path, image_copy)
            image_copy.chmod(0o600)
            if hashlib.sha256(image_copy.read_bytes()).hexdigest() != sample.source_media_sha256:
                return _failed(RuntimeSmokeFailureCode.DATASET_SLICE_INVALID)
            settings_root = temporary_root / "ultralytics-settings"
            settings_root.mkdir(mode=0o700)
            os.environ["YOLO_CONFIG_DIR"] = os.fspath(settings_root)
            os.environ["YOLO_OFFLINE"] = "True"

            stage = RuntimeSmokeFailureCode.FRAMEWORK_MISMATCH
            with (
                Path(os.devnull).open("w") as sink,
                contextlib.redirect_stdout(sink),
                contextlib.redirect_stderr(sink),
            ):
                import torch
                import ultralytics
                from ultralytics import YOLO  # type: ignore[attr-defined]

                torch_version = torch.__version__.split("+")[0]
                ultralytics_version = ultralytics.__version__
                if (
                    torch_version != P4_009_TORCH_VERSION
                    or ultralytics_version != P4_009_ULTRALYTICS_VERSION
                ):
                    return _failed(RuntimeSmokeFailureCode.FRAMEWORK_MISMATCH)
                stage = RuntimeSmokeFailureCode.MPS_UNAVAILABLE
                if not torch.backends.mps.is_built() or not torch.backends.mps.is_available():
                    return _failed(RuntimeSmokeFailureCode.MPS_UNAVAILABLE)

                stage = RuntimeSmokeFailureCode.MODEL_LOAD_FAILED
                detector = YOLO(os.fspath(model_path), task="detect")
                stage = RuntimeSmokeFailureCode.INFERENCE_FAILED
                raw_results: Any = detector.predict(
                    source=os.fspath(image_copy),
                    device="mps",
                    imgsz=640,
                    conf=0.25,
                    max_det=RUNTIME_SMOKE_MAX_DETECTIONS,
                    save=False,
                    verbose=False,
                )
                torch.mps.synchronize()
            results: list[Any] = list(raw_results)
            if len(results) != 1 or getattr(results[0], "boxes", None) is None:
                return _failed(RuntimeSmokeFailureCode.INFERENCE_FAILED)
            detections = len(results[0].boxes)
            if detections > RUNTIME_SMOKE_MAX_DETECTIONS:
                return _failed(RuntimeSmokeFailureCode.INFERENCE_FAILED)
            elapsed_ms = max(1, (time.monotonic_ns() - started) // 1_000_000)
            process_bytes = psutil.Process().memory_info().rss
            mps_bytes = torch.mps.driver_allocated_memory()
            return MacMpsRuntimeSmokeReportV1(
                outcome=RuntimeSmokeOutcome.SUCCEEDED,
                runner_bundle_sha256=runner_bundle_sha256,
                source_media_sha256=sample.source_media_sha256,
                platform_os="darwin",
                platform_architecture="arm64",
                accelerator="mps",
                torch_version=torch_version,
                ultralytics_version=ultralytics_version,
                input_width=sample.width,
                input_height=sample.height,
                detections_observed=detections,
                wall_time_milliseconds=elapsed_ms,
                process_resident_bytes=process_bytes,
                mps_driver_allocated_bytes=mps_bytes,
            )
    except TimeoutError:
        return _failed(RuntimeSmokeFailureCode.WALL_TIME_EXCEEDED)
    except ModelInputAdmissionError:
        return _failed(RuntimeSmokeFailureCode.INPUT_VERIFICATION_FAILED)
    except SourceAdapterError:
        return _failed(RuntimeSmokeFailureCode.DATASET_SLICE_INVALID)
    except _TemporaryCleanupError:
        return _failed(RuntimeSmokeFailureCode.TEMPORARY_CLEANUP_FAILED)
    except Exception:  # noqa: BLE001 - real code must emit only a safe bounded diagnosis
        return _failed(stage)
    finally:
        signal.alarm(0)


def persist_runtime_smoke_report(
    report: MacMpsRuntimeSmokeReportV1, *, repository_root: Path, storage_volume: Path
) -> Path:
    """Retain an immutable, content-addressed safe report outside Git."""

    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    report_root = workspace.runs / "p4-009-runtime-smoke"
    report_root.mkdir(mode=0o700, exist_ok=True)
    report_root_state = report_root.stat(follow_symlinks=False)
    if (
        report_root.is_symlink()
        or not stat.S_ISDIR(report_root_state.st_mode)
        or report_root_state.st_uid != os.getuid()
        or report_root_state.st_mode & 0o077
    ):
        raise ValueError("runtime smoke report directory is unsafe")
    payload = report.canonical_bytes()
    destination = report_root / f"{report.content_digest}.json"
    if destination.exists():
        destination_state = destination.stat(follow_symlinks=False)
        if (
            destination.is_symlink()
            or not stat.S_ISREG(destination_state.st_mode)
            or destination_state.st_uid != os.getuid()
            or stat.S_IMODE(destination_state.st_mode) != 0o600
            or destination_state.st_size != len(payload)
            or destination.read_bytes() != payload
        ):
            raise ValueError("runtime smoke report identity conflicts with existing bytes")
        return destination
    descriptor, temporary_name = tempfile.mkstemp(prefix=".report-", suffix=".tmp", dir=report_root)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            destination_state = destination.stat(follow_symlinks=False)
            if (
                destination.is_symlink()
                or not stat.S_ISREG(destination_state.st_mode)
                or destination_state.st_uid != os.getuid()
                or stat.S_IMODE(destination_state.st_mode) != 0o600
                or destination_state.st_size != len(payload)
                or destination.read_bytes() != payload
            ):
                raise ValueError("runtime smoke report identity conflicts with existing bytes")
        temporary.unlink()
        directory_descriptor = os.open(report_root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def run_sandboxed_runtime_smoke(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> MacMpsRuntimeSmokeReportV1:
    """Launch, parse and retain the real smoke without exposing child output."""

    command = build_sandboxed_runtime_smoke_command(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=storage_volume,
    )
    environment = dict(os.environ)
    environment[_SANDBOX_MARKER] = "1"
    try:
        runner_digest_before = runtime_smoke_runner_digest(repository_root)
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=RUNTIME_SMOKE_WALL_TIME_SECONDS + 30,
            env=environment,
        )
        if completed.returncode != 0 or completed.stderr or not completed.stdout:
            report = _failed(RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED)
        else:
            report = MacMpsRuntimeSmokeReportV1.from_json(completed.stdout)
            runner_digest_after = runtime_smoke_runner_digest(repository_root)
            if report.outcome is RuntimeSmokeOutcome.SUCCEEDED and (
                report.runner_bundle_sha256 != runner_digest_before
                or report.runner_bundle_sha256 != runner_digest_after
            ):
                report = _failed(RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED)
        persist_runtime_smoke_report(
            report, repository_root=repository_root, storage_volume=storage_volume
        )
        return report
    except (OSError, subprocess.TimeoutExpired, TypeError, ValueError):
        report = _failed(RuntimeSmokeFailureCode.SANDBOX_EXECUTION_FAILED)
        try:
            persist_runtime_smoke_report(
                report, repository_root=repository_root, storage_volume=storage_volume
            )
        except (OSError, ValueError, ModelInputAdmissionError):
            return _failed(RuntimeSmokeFailureCode.REPORT_PERSISTENCE_FAILED)
        return report


__all__ = [
    "MAX_RUNTIME_RUNNER_FILE_BYTES",
    "MAX_RUNTIME_SMOKE_REPORT_BYTES",
    "P4_009_DATASET_SHA256",
    "P4_009_DATASET_SOURCE_MANIFEST_SHA256",
    "P4_009_MODEL_SHA256",
    "P4_009_MODEL_SOURCE_MANIFEST_SHA256",
    "RUNTIME_SMOKE_SCHEMA_VERSION",
    "MacMpsRuntimeSmokeReportV1",
    "RuntimeSmokeFailureCode",
    "RuntimeSmokeOutcome",
    "build_sandboxed_runtime_smoke_command",
    "execute_network_denied_runtime_smoke",
    "persist_runtime_smoke_report",
    "run_sandboxed_runtime_smoke",
    "runtime_smoke_runner_digest",
]
