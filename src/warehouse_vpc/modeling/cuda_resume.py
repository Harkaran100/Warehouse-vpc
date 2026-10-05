"""Immutable CUDA resume archive admission for P4-016."""

from __future__ import annotations

import hashlib
import hmac
import io
import math
import os
import random
import stat
from base64 import b64decode, b64encode
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeGuard, cast

import numpy as np
import torch

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointComponentKind,
    CheckpointStateComponentV1,
    EarlyStoppingStateV1,
    ResumeEquivalenceObservationV1,
    TrainingCheckpointArtifact,
    TrainingCheckpointBundleV1,
    TrainingProgressStateV1,
    freeze_training_checkpoint_bundle,
    load_training_checkpoint_bundle,
)

CUDA_RESUME_BUNDLE_NAME = "resume-bundle.json"
CUDA_RESUME_COMPONENT_DIRECTORY = "components"
CUDA_RESUME_COMPONENT_MAX_BYTES = 2 * 1024 * 1024 * 1024
_SAGEMAKER_CHECKPOINT_MARKER_SUFFIXES = (
    ".sagemaker-uploading",
    ".sagemaker-uploaded",
)
CUDA_TRAINING_TRACE_MAGIC = b"WAREHOUSE-VPC-CUDA-TRACE-V1\n"
CUDA_TRAINING_TRACE_MAX_SAMPLES = 80 * 14_296
CUDA_TRAINING_TRACE_MAX_METRICS = 80
P4_016_CUDA_REQUIRED_RESUME_COMPONENTS = frozenset(
    {
        (CheckpointComponentKind.MODEL_WEIGHTS, None),
        (CheckpointComponentKind.MODEL_GRADIENTS, None),
        (CheckpointComponentKind.EMA_WEIGHTS, None),
        (CheckpointComponentKind.OPTIMIZER_STATE, None),
        (CheckpointComponentKind.LR_SCHEDULER_STATE, None),
        (CheckpointComponentKind.PYTHON_RNG_STATE, None),
        (CheckpointComponentKind.NUMPY_RNG_STATE, None),
        (CheckpointComponentKind.TORCH_CPU_RNG_STATE, None),
        (CheckpointComponentKind.TORCH_CUDA_RNG_STATE, 0),
        (CheckpointComponentKind.DATA_SAMPLER_STATE, None),
        (CheckpointComponentKind.DATALOADER_GENERATOR_STATE, None),
        (CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE, None),
        (CheckpointComponentKind.TRAINER_STATE, None),
        (CheckpointComponentKind.TRAINING_TRACE_STATE, None),
    }
)


class CudaResumeArchiveError(ValueError):
    """A CUDA resume archive is incomplete, mutable, or identity-invalid."""


@dataclass(frozen=True, slots=True)
class VerifiedCudaResumeArchive:
    root: Path
    bundle: TrainingCheckpointBundleV1
    component_paths: dict[tuple[CheckpointComponentKind, int | None], Path]


@dataclass(frozen=True, slots=True)
class CudaTrainerStateSnapshot:
    components: tuple[CheckpointStateComponentV1, ...]
    component_payloads: dict[tuple[CheckpointComponentKind, int | None], bytes]
    observation: ResumeEquivalenceObservationV1


@dataclass(frozen=True, slots=True)
class RestoredCudaTrainerState:
    last_optimizer_step: int
    accumulation_steps: int
    sample_order: tuple[str, ...]
    metric_trace: tuple[dict[str, float], ...]
    selected_checkpoint: BlobIdentity


def _component_key(
    component: CheckpointStateComponentV1,
) -> tuple[CheckpointComponentKind, int | None]:
    return component.kind, component.replica_index


def _component_name(component: CheckpointStateComponentV1) -> str:
    suffix = "" if component.replica_index is None else f"-{component.replica_index:02d}"
    return f"{component.kind.value.lower().replace('_', '-')}{suffix}.bin"


def _blob(payload: bytes, *, media_type: str) -> BlobIdentity:
    return BlobIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        media_type=media_type,
    )


def _identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


def _encode_training_trace(
    sample_order: tuple[str, ...], metric_trace: tuple[dict[str, float], ...]
) -> bytes:
    """Frame a large deterministic trace without escaping canonical JSON collection bounds."""

    if (
        not sample_order
        or len(sample_order) > CUDA_TRAINING_TRACE_MAX_SAMPLES
        or not metric_trace
        or len(metric_trace) > CUDA_TRAINING_TRACE_MAX_METRICS
    ):
        raise CudaResumeArchiveError("CUDA training trace size is invalid")
    buffer = io.BytesIO()
    buffer.write(CUDA_TRAINING_TRACE_MAGIC)
    buffer.write(f"{len(sample_order)}\n".encode("ascii"))
    for value in sample_order:
        try:
            encoded = value.encode("utf-8")
        except (AttributeError, UnicodeError) as error:
            raise CudaResumeArchiveError("CUDA training sample trace is invalid") from error
        if (
            not encoded
            or len(encoded) > 512
            or b"\n" in encoded
            or b"\r" in encoded
            or b"\x00" in encoded
        ):
            raise CudaResumeArchiveError("CUDA training sample trace is invalid")
        buffer.write(encoded)
        buffer.write(b"\n")
    buffer.write(f"{len(metric_trace)}\n".encode("ascii"))
    for item in metric_trace:
        if not item or not all(
            isinstance(key, str)
            and type(value) is float
            and math.isfinite(value)
            for key, value in item.items()
        ):
            raise CudaResumeArchiveError("CUDA training metric trace is invalid")
        try:
            rendered = canonical_bytes(cast(JsonValue, item))
        except (TypeError, ValueError) as error:
            raise CudaResumeArchiveError("CUDA training metric trace is invalid") from error
        buffer.write(rendered)
        buffer.write(b"\n")
    payload = buffer.getvalue()
    if len(payload) > CUDA_RESUME_COMPONENT_MAX_BYTES:
        raise CudaResumeArchiveError("CUDA training trace exceeds its component bound")
    return payload


def _decode_training_trace(
    payload: bytes,
) -> tuple[tuple[str, ...], tuple[dict[str, float], ...]]:
    """Admit one exact line-framed training trace."""

    if (
        not payload.endswith(b"\n")
        or len(payload) > CUDA_RESUME_COMPONENT_MAX_BYTES
    ):
        raise CudaResumeArchiveError("CUDA training trace framing is invalid")
    stream = io.BytesIO(payload)
    if stream.readline() != CUDA_TRAINING_TRACE_MAGIC:
        raise CudaResumeArchiveError("CUDA training trace framing is invalid")

    def read_line(*, label: str) -> bytes:
        raw = stream.readline()
        if not raw.endswith(b"\n"):
            raise CudaResumeArchiveError(f"CUDA training {label} is incomplete")
        return raw[:-1]

    def read_count(*, maximum: int) -> int:
        try:
            raw = read_line(label="trace count").decode("ascii")
            value = int(raw)
        except (UnicodeError, ValueError) as error:
            raise CudaResumeArchiveError("CUDA training trace count is invalid") from error
        if value < 1 or value > maximum or raw != str(value):
            raise CudaResumeArchiveError("CUDA training trace count is invalid")
        return value

    sample_count = read_count(maximum=CUDA_TRAINING_TRACE_MAX_SAMPLES)
    sample_values: list[str] = []
    for _ in range(sample_count):
        raw = read_line(label="sample inventory")
        try:
            sample_value = raw.decode("utf-8")
        except UnicodeError as error:
            raise CudaResumeArchiveError("CUDA training sample trace is invalid") from error
        if not raw or len(raw) > 512 or b"\r" in raw or b"\x00" in raw:
            raise CudaResumeArchiveError("CUDA training sample trace is invalid")
        sample_values.append(sample_value)
    metric_count = read_count(maximum=CUDA_TRAINING_TRACE_MAX_METRICS)
    metric_values: list[dict[str, float]] = []
    for _ in range(metric_count):
        raw = read_line(label="metric trace")
        try:
            metric_value = parse_json_strict(raw, max_bytes=64 * 1024)
        except (TypeError, ValueError) as error:
            raise CudaResumeArchiveError("CUDA training metric trace is invalid") from error
        if (
            not isinstance(metric_value, dict)
            or not metric_value
            or canonical_bytes(metric_value) != raw
            or not all(
                isinstance(key, str)
                and _is_finite_number(item)
                for key, item in metric_value.items()
            )
        ):
            raise CudaResumeArchiveError("CUDA training metric trace is invalid")
        safe_metric = cast(dict[str, int | float], metric_value)
        metric_values.append({key: float(item) for key, item in safe_metric.items()})
    if stream.read(1):
        raise CudaResumeArchiveError("CUDA training trace contains trailing data")
    return tuple(sample_values), tuple(metric_values)


def _trace_identity(
    label: bytes, values: Iterable[bytes], *, expected_count: int
) -> CanonicalRecordIdentity:
    count = f"{expected_count}\n".encode("ascii")
    digest = hashlib.sha256()
    digest.update(label)
    digest.update(count)
    byte_size = len(label) + len(count)
    observed_count = 0
    for value in values:
        digest.update(value)
        digest.update(b"\n")
        byte_size += len(value) + 1
        observed_count += 1
    if observed_count != expected_count:
        raise CudaResumeArchiveError("CUDA training trace identity count changed")
    return CanonicalRecordIdentity(sha256=digest.hexdigest(), byte_size=byte_size)


def _is_finite_number(value: object) -> TypeGuard[int | float]:
    return type(value) in {int, float} and math.isfinite(float(cast(int | float, value)))


def _freeze_torch_state(value: object) -> bytes:
    buffer = io.BytesIO()
    try:
        torch.save(value, buffer)
    except Exception as error:
        raise CudaResumeArchiveError("CUDA trainer state could not be serialized") from error
    payload = buffer.getvalue()
    if not payload or len(payload) > CUDA_RESUME_COMPONENT_MAX_BYTES:
        raise CudaResumeArchiveError("CUDA trainer state serialization is invalid")
    return payload


def _load_torch_state(path: Path) -> object:
    try:
        return torch.load(path, map_location="cpu", weights_only=True)
    except Exception as error:
        raise CudaResumeArchiveError("CUDA trainer state could not be restored safely") from error


def _tensor_bytes(value: torch.Tensor) -> str:
    tensor = value.detach().cpu().contiguous().view(torch.uint8)
    return b64encode(bytes(tensor.tolist())).decode("ascii")


def _state_tensor(value: object, *, label: str) -> torch.Tensor:
    if not isinstance(value, str):
        raise CudaResumeArchiveError(f"CUDA {label} state is invalid")
    try:
        payload = b64decode(value, validate=True)
    except ValueError as error:
        raise CudaResumeArchiveError(f"CUDA {label} state is invalid") from error
    if not payload:
        raise CudaResumeArchiveError(f"CUDA {label} state is empty")
    return torch.tensor(tuple(payload), dtype=torch.uint8)


def _python_rng_payload() -> bytes:
    version, state, gauss_next = random.getstate()
    return canonical_bytes(
        cast(
            JsonValue,
            {"gauss_next": gauss_next, "state": list(state), "version": version},
        )
    )


def _numpy_rng_payload() -> bytes:
    algorithm, keys, position, has_gauss, cached_gaussian = np.random.get_state()
    return canonical_bytes(
        cast(
            JsonValue,
            {
                "algorithm": algorithm,
                "cached_gaussian": float(cached_gaussian),
                "has_gauss": int(has_gauss),
                "keys": [int(value) for value in keys],
                "position": int(position),
            },
        )
    )


def _rng_tensor_payload(value: torch.Tensor) -> bytes:
    return canonical_bytes(cast(JsonValue, {"state_base64": _tensor_bytes(value)}))


def _parse_object(payload: bytes, *, label: str) -> dict[str, JsonValue]:
    try:
        value = parse_json_strict(payload, max_bytes=CUDA_RESUME_COMPONENT_MAX_BYTES)
    except (TypeError, ValueError) as error:
        raise CudaResumeArchiveError(f"CUDA {label} state is invalid") from error
    if not isinstance(value, dict):
        raise CudaResumeArchiveError(f"CUDA {label} state is invalid")
    return value


def _hash_file(path: Path) -> BlobIdentity:
    try:
        metadata = path.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA selected checkpoint is unavailable") from error
    if (
        path.is_symlink()
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_size < 1
        or metadata.st_size > CUDA_RESUME_COMPONENT_MAX_BYTES
    ):
        raise CudaResumeArchiveError("CUDA selected checkpoint is not exact")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return BlobIdentity(
        sha256=digest.hexdigest(),
        byte_size=metadata.st_size,
        media_type="application/vnd.pytorch",
    )


def _aggregate_blob(
    values: tuple[tuple[str, BlobIdentity], ...], *, media_type: str
) -> BlobIdentity:
    payload = canonical_bytes(
        cast(
            JsonValue,
            {"components": {name: blob.model_dump(mode="json") for name, blob in values}},
        )
    )
    return _blob(payload, media_type=media_type)


def _write_exact(path: Path, payload: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        written = 0
        while written < len(payload):
            count = os.write(descriptor, payload[written:])
            if count <= 0:
                raise OSError("short resume archive write")
            written += count
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_cuda_resume_archive(
    *,
    root: Path,
    bundle: TrainingCheckpointBundleV1,
    component_payloads: dict[tuple[CheckpointComponentKind, int | None], bytes],
) -> VerifiedCudaResumeArchive:
    """Persist one exact component inventory without overwriting an existing path."""

    if root.exists() or root.is_symlink():
        raise CudaResumeArchiveError("CUDA resume archive destination already exists")
    frozen = freeze_training_checkpoint_bundle(bundle)
    expected = {_component_key(component): component for component in bundle.components}
    required = set(P4_016_CUDA_REQUIRED_RESUME_COMPONENTS)
    if bundle.gradient_scaler_enabled:
        required.add((CheckpointComponentKind.GRADIENT_SCALER_STATE, None))
    if not required.issubset(expected):
        raise CudaResumeArchiveError("CUDA resume bundle omits required continuation state")
    if set(component_payloads) != set(expected):
        raise CudaResumeArchiveError("CUDA resume component set is incomplete")
    for key, payload in component_payloads.items():
        if (
            type(payload) is not bytes
            or not payload
            or len(payload) > CUDA_RESUME_COMPONENT_MAX_BYTES
        ):
            raise CudaResumeArchiveError("CUDA resume component payload is invalid")
        component = expected[key]
        if len(payload) != component.blob.byte_size or not hmac.compare_digest(
            hashlib.sha256(payload).hexdigest(), component.blob.sha256
        ):
            raise CudaResumeArchiveError("CUDA resume component identity changed")

    try:
        root.mkdir(mode=0o700, parents=False)
        components_root = root / CUDA_RESUME_COMPONENT_DIRECTORY
        components_root.mkdir(mode=0o700)
        _write_exact(root / CUDA_RESUME_BUNDLE_NAME, frozen.payload)
        for component in bundle.components:
            _write_exact(
                components_root / _component_name(component),
                component_payloads[_component_key(component)],
            )
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive could not be persisted") from error
    return load_cuda_resume_archive(root=root)


def _read_regular_file(path: Path, *, maximum_bytes: int) -> bytes:
    try:
        metadata = path.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive file is unavailable") from error
    if (
        path.is_symlink()
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_nlink != 1
        or metadata.st_size < 1
        or metadata.st_size > maximum_bytes
    ):
        raise CudaResumeArchiveError("CUDA resume archive file is not exact")
    try:
        return path.read_bytes()
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive file is unreadable") from error


def _checkpoint_inventory(
    directory: Path,
    *,
    expected: set[str],
    marker_targets: set[str] | None = None,
) -> set[str]:
    """Ignore only SageMaker's exact per-file checkpoint synchronization markers."""

    admitted_marker_targets = expected if marker_targets is None else marker_targets
    observed: set[str] = set()
    try:
        entries = tuple(directory.iterdir())
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive inventory is unreadable") from error
    for path in entries:
        marker_target: str | None = None
        for suffix in _SAGEMAKER_CHECKPOINT_MARKER_SUFFIXES:
            if path.name.endswith(suffix):
                marker_target = path.name[: -len(suffix)]
                break
        if marker_target is None:
            observed.add(path.name)
            continue
        if marker_target not in admitted_marker_targets:
            raise CudaResumeArchiveError("CUDA resume archive contains an unexpected entry")
        try:
            metadata = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            # SageMaker may remove a transient upload marker during inventory.
            continue
        except OSError as error:
            raise CudaResumeArchiveError("CUDA resume archive inventory is unreadable") from error
        if path.is_symlink() or not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise CudaResumeArchiveError("CUDA resume archive contains an unexpected entry")
    return observed


def load_cuda_resume_archive(*, root: Path) -> VerifiedCudaResumeArchive:
    """Admit only a closed, canonical resume bundle and its exact component bytes."""

    try:
        metadata = root.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume archive root is unavailable") from error
    if root.is_symlink() or not stat.S_ISDIR(metadata.st_mode):
        raise CudaResumeArchiveError("CUDA resume archive root is not exact")
    bundle_payload = _read_regular_file(root / CUDA_RESUME_BUNDLE_NAME, maximum_bytes=1024 * 1024)
    try:
        bundle = load_training_checkpoint_bundle(
            TrainingCheckpointArtifact(
                payload=bundle_payload,
                identity=freeze_training_checkpoint_bundle(
                    TrainingCheckpointBundleV1.from_json(bundle_payload)
                ).identity,
            )
        )
    except (TypeError, ValueError) as error:
        raise CudaResumeArchiveError("CUDA resume bundle is invalid") from error
    components_root = root / CUDA_RESUME_COMPONENT_DIRECTORY
    try:
        components_metadata = components_root.stat(follow_symlinks=False)
    except OSError as error:
        raise CudaResumeArchiveError("CUDA resume component directory is unavailable") from error
    if components_root.is_symlink() or not stat.S_ISDIR(components_metadata.st_mode):
        raise CudaResumeArchiveError("CUDA resume component directory is not exact")

    expected_names = {_component_name(component) for component in bundle.components}
    observed_names = _checkpoint_inventory(components_root, expected=expected_names)
    root_expected = {
        CUDA_RESUME_BUNDLE_NAME,
        CUDA_RESUME_COMPONENT_DIRECTORY,
    }
    root_names = _checkpoint_inventory(
        root,
        expected=root_expected,
        marker_targets={CUDA_RESUME_BUNDLE_NAME},
    )
    if observed_names != expected_names or root_names != {
        CUDA_RESUME_BUNDLE_NAME,
        CUDA_RESUME_COMPONENT_DIRECTORY,
    }:
        raise CudaResumeArchiveError("CUDA resume archive contains an unexpected entry")

    component_paths: dict[tuple[CheckpointComponentKind, int | None], Path] = {}
    for component in bundle.components:
        path = components_root / _component_name(component)
        payload = _read_regular_file(path, maximum_bytes=CUDA_RESUME_COMPONENT_MAX_BYTES)
        if len(payload) != component.blob.byte_size or not hmac.compare_digest(
            hashlib.sha256(payload).hexdigest(), component.blob.sha256
        ):
            raise CudaResumeArchiveError("CUDA resume component identity changed")
        component_paths[_component_key(component)] = path
    required = set(P4_016_CUDA_REQUIRED_RESUME_COMPONENTS)
    if bundle.gradient_scaler_enabled:
        required.add((CheckpointComponentKind.GRADIENT_SCALER_STATE, None))
    if not required.issubset(component_paths):
        raise CudaResumeArchiveError("CUDA resume bundle omits required continuation state")
    return VerifiedCudaResumeArchive(root=root, bundle=bundle, component_paths=component_paths)


def capture_cuda_trainer_state(
    *,
    trainer: Any,
    completed_epochs: int,
    global_step: int,
    samples_consumed: int,
    last_optimizer_step: int,
    sample_order: tuple[str, ...],
    metric_trace: tuple[dict[str, float], ...],
    selected_checkpoint: Path,
) -> CudaTrainerStateSnapshot:
    """Freeze every state category required to continue one CUDA trainer exactly."""

    from ultralytics.utils.torch_utils import unwrap_model

    if (
        type(completed_epochs) is not int
        or completed_epochs < 1
        or type(global_step) is not int
        or global_step < 1
        or type(samples_consumed) is not int
        or samples_consumed < 1
        or type(last_optimizer_step) is not int
        or last_optimizer_step < -1
        or len(metric_trace) != completed_epochs
        or getattr(trainer, "device", None) != torch.device("cuda:0")
        or torch.cuda.device_count() != 1
    ):
        raise CudaResumeArchiveError("CUDA trainer continuation position is invalid")
    try:
        training_samples_per_epoch = len(trainer.train_loader.dataset)
    except (AttributeError, TypeError) as error:
        raise CudaResumeArchiveError("CUDA trainer membership size is unavailable") from error
    if (
        type(training_samples_per_epoch) is not int
        or training_samples_per_epoch < 1
        or len(sample_order) != completed_epochs * training_samples_per_epoch
        or samples_consumed != len(sample_order)
    ):
        raise CudaResumeArchiveError("CUDA trainer continuation sample position is invalid")
    _hash_file(
        selected_checkpoint
    )  # Require the framework artifact without hashing its timestamp metadata.
    loader_generator = getattr(trainer.train_loader, "generator", None)
    sampler_generator = getattr(trainer.train_loader.sampler, "generator", None)
    if not isinstance(loader_generator, torch.Generator) or not isinstance(
        sampler_generator, torch.Generator
    ):
        raise CudaResumeArchiveError("CUDA trainer data-order generators are unavailable")

    model = unwrap_model(trainer.model)
    ema = unwrap_model(trainer.ema.ema)
    criterion = getattr(model, "criterion", None)
    criterion_updates = getattr(criterion, "updates", None)
    criterion_o2m = getattr(criterion, "o2m", None)
    criterion_o2o = getattr(criterion, "o2o", None)
    accumulation_steps = getattr(trainer, "accumulate", None)
    ema_updates = getattr(trainer.ema, "updates", None)
    best_fitness = getattr(trainer, "best_fitness", None)
    fitness = getattr(trainer, "fitness", None)
    if (
        criterion is None
        or type(criterion_updates) is not int
        or criterion_updates < 0
        or not _is_finite_number(criterion_o2m)
        or not _is_finite_number(criterion_o2o)
        or type(ema_updates) is not int
        or ema_updates < 0
        or not _is_finite_number(best_fitness)
        or not _is_finite_number(fitness)
        or type(accumulation_steps) is not int
        or accumulation_steps < 1
    ):
        raise CudaResumeArchiveError("CUDA trainer scalar continuation state is invalid")
    model_payload = _freeze_torch_state(model.state_dict())
    gradient_payload = _freeze_torch_state(
        {
            name: None if parameter.grad is None else parameter.grad.detach().cpu()
            for name, parameter in model.named_parameters()
        }
    )
    ema_payload = _freeze_torch_state(ema.state_dict())
    optimizer_payload = _freeze_torch_state(trainer.optimizer.state_dict())
    scheduler_payload = _freeze_torch_state(trainer.scheduler.state_dict())
    scaler_enabled = bool(trainer.scaler.is_enabled())
    scaler_payload = _freeze_torch_state(trainer.scaler.state_dict()) if scaler_enabled else None
    python_rng_payload = _python_rng_payload()
    numpy_rng_payload = _numpy_rng_payload()
    torch_rng_payload = _rng_tensor_payload(torch.get_rng_state())
    cuda_states = tuple(torch.cuda.get_rng_state_all())
    if len(cuda_states) != 1:
        raise CudaResumeArchiveError("CUDA trainer RNG device count changed")
    cuda_rng_payload = _rng_tensor_payload(cuda_states[0])
    from warehouse_vpc.modeling.cuda_training import (
        P4_016_CUDA_LOADER_SEED,
        P4_016_CUDA_SAMPLER_SEED,
    )

    next_sampler = torch.Generator().manual_seed(
        P4_016_CUDA_SAMPLER_SEED + 2 * completed_epochs
    )
    next_loader = torch.Generator().manual_seed(
        P4_016_CUDA_LOADER_SEED + 2 * completed_epochs
    )
    sampler_payload = _rng_tensor_payload(next_sampler.get_state())
    loader_payload = _rng_tensor_payload(next_loader.get_state())
    accumulation_payload = canonical_bytes(
        cast(
            JsonValue,
            {
                "accumulation_steps": accumulation_steps,
                "last_optimizer_step": last_optimizer_step,
            },
        )
    )
    trainer_payload = canonical_bytes(
        cast(
            JsonValue,
            {
                "best_fitness": float(best_fitness),
                "criterion": {
                    "o2m": float(criterion_o2m),
                    "o2o": float(criterion_o2o),
                    "type": f"{type(criterion).__module__}.{type(criterion).__qualname__}",
                    "updates": criterion_updates,
                },
                "ema_updates": ema_updates,
                "fitness": float(fitness),
            },
        )
    )
    trace_payload = _encode_training_trace(sample_order, metric_trace)
    payloads: dict[tuple[CheckpointComponentKind, int | None], bytes] = {
        (CheckpointComponentKind.MODEL_WEIGHTS, None): model_payload,
        (CheckpointComponentKind.MODEL_GRADIENTS, None): gradient_payload,
        (CheckpointComponentKind.EMA_WEIGHTS, None): ema_payload,
        (CheckpointComponentKind.OPTIMIZER_STATE, None): optimizer_payload,
        (CheckpointComponentKind.LR_SCHEDULER_STATE, None): scheduler_payload,
        (CheckpointComponentKind.PYTHON_RNG_STATE, None): python_rng_payload,
        (CheckpointComponentKind.NUMPY_RNG_STATE, None): numpy_rng_payload,
        (CheckpointComponentKind.TORCH_CPU_RNG_STATE, None): torch_rng_payload,
        (CheckpointComponentKind.TORCH_CUDA_RNG_STATE, 0): cuda_rng_payload,
        (CheckpointComponentKind.DATA_SAMPLER_STATE, None): sampler_payload,
        (CheckpointComponentKind.DATALOADER_GENERATOR_STATE, None): loader_payload,
        (CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE, None): accumulation_payload,
        (CheckpointComponentKind.TRAINER_STATE, None): trainer_payload,
        (CheckpointComponentKind.TRAINING_TRACE_STATE, None): trace_payload,
    }
    if scaler_payload is not None:
        payloads[(CheckpointComponentKind.GRADIENT_SCALER_STATE, None)] = scaler_payload
    torch_kinds = {
        CheckpointComponentKind.MODEL_WEIGHTS,
        CheckpointComponentKind.MODEL_GRADIENTS,
        CheckpointComponentKind.EMA_WEIGHTS,
        CheckpointComponentKind.OPTIMIZER_STATE,
        CheckpointComponentKind.LR_SCHEDULER_STATE,
        CheckpointComponentKind.GRADIENT_SCALER_STATE,
    }
    components = tuple(
        CheckpointStateComponentV1(
            kind=kind,
            replica_index=replica,
            blob=_blob(
                payload,
                media_type=(
                    "application/vnd.pytorch" if kind in torch_kinds else "application/json"
                ),
            ),
        )
        for (kind, replica), payload in payloads.items()
    )
    by_key = {_component_key(component): component for component in components}
    stopper = trainer.stopper
    best_epoch = int(stopper.best_epoch)
    early_stopping = EarlyStoppingStateV1(
        metric_id="trainer-fitness",
        direction="MAXIMIZE",
        best_metric=float(stopper.best_fitness),
        best_epoch=best_epoch,
        patience_epochs=int(stopper.patience),
        epochs_without_improvement=max(completed_epochs - best_epoch, 0),
    )
    model_state = _aggregate_blob(
        (
            ("gradients", by_key[(CheckpointComponentKind.MODEL_GRADIENTS, None)].blob),
            ("weights", by_key[(CheckpointComponentKind.MODEL_WEIGHTS, None)].blob),
        ),
        media_type="application/vnd.warehouse-vpc.model-state+json",
    )
    rng_keys = (
        (CheckpointComponentKind.PYTHON_RNG_STATE, None),
        (CheckpointComponentKind.NUMPY_RNG_STATE, None),
        (CheckpointComponentKind.TORCH_CPU_RNG_STATE, None),
        (CheckpointComponentKind.TORCH_CUDA_RNG_STATE, 0),
    )
    rng_payload = canonical_bytes(
        cast(
            JsonValue,
            {"components": [by_key[key].model_dump(mode="json") for key in rng_keys]},
        )
    )
    order_keys = (
        (CheckpointComponentKind.DATA_SAMPLER_STATE, None),
        (CheckpointComponentKind.DATALOADER_GENERATOR_STATE, None),
        (CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE, None),
    )
    order_payload = canonical_bytes(
        cast(
            JsonValue,
            {"components": [by_key[key].model_dump(mode="json") for key in order_keys]},
        )
    )
    observation = ResumeEquivalenceObservationV1(
        progress=TrainingProgressStateV1(
            completed_epochs=completed_epochs,
            active_epoch=completed_epochs + 1,
            next_batch_index=0,
            global_step=global_step,
            samples_consumed=samples_consumed,
        ),
        early_stopping=early_stopping,
        model_state=model_state,
        ema_state=by_key[(CheckpointComponentKind.EMA_WEIGHTS, None)].blob,
        optimizer_state=by_key[(CheckpointComponentKind.OPTIMIZER_STATE, None)].blob,
        scheduler_state=by_key[(CheckpointComponentKind.LR_SCHEDULER_STATE, None)].blob,
        scaler_state=(
            by_key[(CheckpointComponentKind.GRADIENT_SCALER_STATE, None)].blob
            if scaler_enabled
            else None
        ),
        rng_state=_identity(rng_payload),
        data_order_state=_identity(order_payload),
        sample_order=_trace_identity(
            b"WAREHOUSE-VPC-SAMPLE-ORDER-V1\n",
            (value.encode("utf-8") for value in sample_order),
            expected_count=len(sample_order),
        ),
        metric_trace=_trace_identity(
            b"WAREHOUSE-VPC-METRIC-TRACE-V1\n",
            (canonical_bytes(cast(JsonValue, value)) for value in metric_trace),
            expected_count=len(metric_trace),
        ),
        selected_checkpoint=by_key[(CheckpointComponentKind.EMA_WEIGHTS, None)].blob,
    )
    return CudaTrainerStateSnapshot(
        components=components,
        component_payloads=payloads,
        observation=observation,
    )


def restore_cuda_trainer_state(
    *, trainer: Any, archive: VerifiedCudaResumeArchive
) -> RestoredCudaTrainerState:
    """Restore a re-admitted archive into a newly initialized CUDA trainer."""

    from ultralytics.utils.torch_utils import unwrap_model

    admitted = load_cuda_resume_archive(root=archive.root)
    admitted_components = {
        _component_key(component): component for component in admitted.bundle.components
    }
    if (
        getattr(trainer, "device", None) != torch.device("cuda:0")
        or torch.cuda.device_count() != 1
        or trainer.start_epoch != admitted.bundle.progress.completed_epochs
    ):
        raise CudaResumeArchiveError("CUDA resume trainer and bundle position disagree")

    def path(kind: CheckpointComponentKind, replica: int | None = None) -> Path:
        try:
            return admitted.component_paths[(kind, replica)]
        except KeyError as error:
            raise CudaResumeArchiveError("CUDA resume component is unavailable") from error

    model = unwrap_model(trainer.model)
    model.load_state_dict(
        cast(dict[str, Any], _load_torch_state(path(CheckpointComponentKind.MODEL_WEIGHTS))),
        strict=True,
    )
    gradients = cast(
        dict[str, torch.Tensor | None],
        _load_torch_state(path(CheckpointComponentKind.MODEL_GRADIENTS)),
    )
    parameters = dict(model.named_parameters())
    if set(gradients) != set(parameters):
        raise CudaResumeArchiveError("CUDA resume gradient inventory changed")
    for name, parameter in parameters.items():
        gradient = gradients[name]
        parameter.grad = None if gradient is None else gradient.to(parameter.device)
    unwrap_model(trainer.ema.ema).load_state_dict(
        cast(dict[str, Any], _load_torch_state(path(CheckpointComponentKind.EMA_WEIGHTS))),
        strict=True,
    )
    trainer.optimizer.load_state_dict(
        cast(dict[str, Any], _load_torch_state(path(CheckpointComponentKind.OPTIMIZER_STATE)))
    )
    trainer.scheduler.load_state_dict(
        cast(dict[str, Any], _load_torch_state(path(CheckpointComponentKind.LR_SCHEDULER_STATE)))
    )
    if admitted.bundle.gradient_scaler_enabled:
        trainer.scaler.load_state_dict(
            cast(
                dict[str, Any],
                _load_torch_state(path(CheckpointComponentKind.GRADIENT_SCALER_STATE)),
            )
        )

    python_state = _parse_object(
        path(CheckpointComponentKind.PYTHON_RNG_STATE).read_bytes(), label="Python RNG"
    )
    version = python_state.get("version")
    state = python_state.get("state")
    if (
        type(version) is not int
        or not isinstance(state, list)
        or not all(type(v) is int for v in state)
    ):
        raise CudaResumeArchiveError("CUDA Python RNG state is invalid")
    random.setstate((version, tuple(state), python_state.get("gauss_next")))
    numpy_state = _parse_object(
        path(CheckpointComponentKind.NUMPY_RNG_STATE).read_bytes(), label="NumPy RNG"
    )
    algorithm = numpy_state.get("algorithm")
    keys = numpy_state.get("keys")
    position = numpy_state.get("position")
    has_gauss = numpy_state.get("has_gauss")
    cached_gaussian = numpy_state.get("cached_gaussian")
    if (
        not isinstance(algorithm, str)
        or not isinstance(keys, list)
        or not all(type(value) is int for value in keys)
        or type(position) is not int
        or type(has_gauss) is not int
        or type(cached_gaussian) not in {int, float}
    ):
        raise CudaResumeArchiveError("CUDA NumPy RNG state is invalid")
    np.random.set_state(
        (
            algorithm,
            np.asarray(keys, dtype=np.uint32),
            position,
            has_gauss,
            float(cast(int | float, cached_gaussian)),
        )
    )

    def restore_rng(kind: CheckpointComponentKind, *, replica: int | None = None) -> torch.Tensor:
        value = _parse_object(path(kind, replica).read_bytes(), label=kind.value)
        return _state_tensor(value.get("state_base64"), label=kind.value)

    torch.set_rng_state(restore_rng(CheckpointComponentKind.TORCH_CPU_RNG_STATE))
    torch.cuda.set_rng_state(
        restore_rng(CheckpointComponentKind.TORCH_CUDA_RNG_STATE, replica=0), device=0
    )
    sampler_generator = getattr(trainer.train_loader.sampler, "generator", None)
    loader_generator = getattr(trainer.train_loader, "generator", None)
    if not isinstance(sampler_generator, torch.Generator) or not isinstance(
        loader_generator, torch.Generator
    ):
        raise CudaResumeArchiveError("CUDA resume data-order generators are unavailable")
    sampler_generator.set_state(restore_rng(CheckpointComponentKind.DATA_SAMPLER_STATE))
    loader_generator.set_state(restore_rng(CheckpointComponentKind.DATALOADER_GENERATOR_STATE))

    trainer.stopper.best_fitness = admitted.bundle.early_stopping.best_metric
    trainer.stopper.best_epoch = admitted.bundle.early_stopping.best_epoch
    trainer.stopper.patience = admitted.bundle.early_stopping.patience_epochs
    trainer.stopper.possible_stop = (
        admitted.bundle.early_stopping.epochs_without_improvement
        >= admitted.bundle.early_stopping.patience_epochs - 1
    )
    trainer_state = _parse_object(
        path(CheckpointComponentKind.TRAINER_STATE).read_bytes(),
        label="trainer state",
    )
    ema_updates = trainer_state.get("ema_updates")
    best_fitness = trainer_state.get("best_fitness")
    fitness = trainer_state.get("fitness")
    criterion_state = trainer_state.get("criterion")
    if (
        type(ema_updates) is not int
        or ema_updates < 0
        or not _is_finite_number(best_fitness)
        or not _is_finite_number(fitness)
        or not isinstance(criterion_state, dict)
    ):
        raise CudaResumeArchiveError("CUDA trainer scalar continuation state is invalid")
    criterion = getattr(model, "criterion", None)
    if criterion is None:
        init_criterion = getattr(model, "init_criterion", None)
        if not callable(init_criterion):
            raise CudaResumeArchiveError("CUDA resume loss criterion is unavailable")
        criterion = init_criterion()
        model.criterion = criterion
    criterion_type = criterion_state.get("type")
    criterion_updates = criterion_state.get("updates")
    criterion_o2m = criterion_state.get("o2m")
    criterion_o2o = criterion_state.get("o2o")
    if (
        criterion_type != f"{type(criterion).__module__}.{type(criterion).__qualname__}"
        or type(criterion_updates) is not int
        or criterion_updates < 0
        or not _is_finite_number(criterion_o2m)
        or not _is_finite_number(criterion_o2o)
        or not all(hasattr(criterion, name) for name in ("updates", "o2m", "o2o"))
    ):
        raise CudaResumeArchiveError("CUDA resume loss criterion state is invalid")
    trainer.ema.updates = ema_updates
    trainer.best_fitness = float(best_fitness)
    trainer.fitness = float(fitness)
    criterion.updates = criterion_updates
    criterion.o2m = float(criterion_o2m)
    criterion.o2o = float(criterion_o2o)
    accumulation = _parse_object(
        path(CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE).read_bytes(),
        label="gradient accumulation",
    )
    last_optimizer_step = accumulation.get("last_optimizer_step")
    accumulation_steps = accumulation.get("accumulation_steps")
    if (
        type(last_optimizer_step) is not int
        or last_optimizer_step < -1
        or type(accumulation_steps) is not int
        or accumulation_steps < 1
    ):
        raise CudaResumeArchiveError("CUDA gradient accumulation state is invalid")
    trainer.accumulate = accumulation_steps
    sample_values, metric_values = _decode_training_trace(
        path(CheckpointComponentKind.TRAINING_TRACE_STATE).read_bytes()
    )
    return RestoredCudaTrainerState(
        last_optimizer_step=last_optimizer_step,
        accumulation_steps=accumulation_steps,
        sample_order=sample_values,
        metric_trace=metric_values,
        selected_checkpoint=admitted_components[(CheckpointComponentKind.EMA_WEIGHTS, None)].blob,
    )


__all__ = [
    "CUDA_RESUME_BUNDLE_NAME",
    "CUDA_RESUME_COMPONENT_DIRECTORY",
    "P4_016_CUDA_REQUIRED_RESUME_COMPONENTS",
    "CudaResumeArchiveError",
    "CudaTrainerStateSnapshot",
    "RestoredCudaTrainerState",
    "VerifiedCudaResumeArchive",
    "capture_cuda_trainer_state",
    "load_cuda_resume_archive",
    "restore_cuda_trainer_state",
    "write_cuda_resume_archive",
]
