from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.cuda_resume import (
    CudaResumeArchiveError,
    load_cuda_resume_archive,
    write_cuda_resume_archive,
)
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity, SeedSet
from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointAccelerator,
    CheckpointComponentKind,
    CheckpointSelectionMetricV1,
    CheckpointStateComponentV1,
    EarlyStoppingStateV1,
    TrainingCheckpointBundleV1,
    TrainingProgressStateV1,
    checkpoint_component_aggregate_blob,
)


def _record(value: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(sha256=hashlib.sha256(value).hexdigest(), byte_size=len(value))


def _blob(value: bytes) -> BlobIdentity:
    return BlobIdentity(
        sha256=hashlib.sha256(value).hexdigest(),
        byte_size=len(value),
        media_type="application/octet-stream",
    )


def _archive_fixture() -> tuple[
    TrainingCheckpointBundleV1,
    dict[tuple[CheckpointComponentKind, int | None], bytes],
]:
    kinds = (
        CheckpointComponentKind.MODEL_WEIGHTS,
        CheckpointComponentKind.EMA_WEIGHTS,
        CheckpointComponentKind.OPTIMIZER_STATE,
        CheckpointComponentKind.LR_SCHEDULER_STATE,
        CheckpointComponentKind.GRADIENT_SCALER_STATE,
        CheckpointComponentKind.PYTHON_RNG_STATE,
        CheckpointComponentKind.NUMPY_RNG_STATE,
        CheckpointComponentKind.TORCH_CPU_RNG_STATE,
        CheckpointComponentKind.DATA_SAMPLER_STATE,
        CheckpointComponentKind.DATALOADER_GENERATOR_STATE,
    )
    payloads = {(kind, None): f"payload:{kind.value}".encode() for kind in kinds}
    payloads[(CheckpointComponentKind.TORCH_CUDA_RNG_STATE, 0)] = b"payload:cuda:0"
    components = tuple(
        CheckpointStateComponentV1(kind=kind, replica_index=replica, blob=_blob(payload))
        for (kind, replica), payload in payloads.items()
    )
    bundle = TrainingCheckpointBundleV1(
        plan=_record(b"plan"),
        source_request=_record(b"request"),
        run_id="cuda-resume-qualification",
        source_attempt=1,
        checkpoint_artifact_id="interruption-epoch-1",
        checkpoint_step=1,
        checkpoint_blob=checkpoint_component_aggregate_blob(components),
        seeds=SeedSet(python=4_016_001, numpy=4_016_001, framework=4_016_001, data_order=4_016_001),
        training_membership=_record(b"training-membership"),
        validation_membership=_record(b"validation-membership"),
        partial_label_policy_sha256=hashlib.sha256(b"policy").hexdigest(),
        class_order=(CanonicalClass.PERSON, CanonicalClass.FORKLIFT),
        training_parameters=_record(b"parameters"),
        execution_environment=_record(b"environment"),
        container_image=_record(b"container-image"),
        accelerator=CheckpointAccelerator.CUDA,
        ema_enabled=True,
        gradient_scaler_enabled=True,
        cuda_device_count=1,
        progress=TrainingProgressStateV1(
            completed_epochs=1,
            active_epoch=2,
            next_batch_index=0,
            global_step=16,
            samples_consumed=64,
        ),
        early_stopping=EarlyStoppingStateV1(
            metric_id="trainer-fitness",
            direction="MAXIMIZE",
            best_metric=0.1,
            best_epoch=1,
            patience_epochs=15,
            epochs_without_improvement=0,
        ),
        selection_metric=CheckpointSelectionMetricV1(
            metric_id="trainer-fitness",
            metric_value=0.1,
        ),
        components=components,
    )
    return bundle, payloads


def test_cuda_resume_archive_round_trips_only_exact_component_bytes(tmp_path: Path) -> None:
    bundle, payloads = _archive_fixture()
    archive = write_cuda_resume_archive(root=tmp_path / "resume", bundle=bundle, component_payloads=payloads)

    assert archive.bundle == bundle
    assert set(archive.component_paths) == set(payloads)
    assert {
        key: path.read_bytes() for key, path in archive.component_paths.items()
    } == payloads
    assert load_cuda_resume_archive(root=archive.root).bundle == bundle


def test_cuda_resume_archive_rejects_mutation_and_extra_entries(tmp_path: Path) -> None:
    bundle, payloads = _archive_fixture()
    archive = write_cuda_resume_archive(root=tmp_path / "resume", bundle=bundle, component_payloads=payloads)
    model_path = archive.component_paths[(CheckpointComponentKind.MODEL_WEIGHTS, None)]
    model_path.write_bytes(b"changed")
    with pytest.raises(CudaResumeArchiveError, match="identity changed"):
        load_cuda_resume_archive(root=archive.root)

    second = write_cuda_resume_archive(
        root=tmp_path / "resume-extra", bundle=bundle, component_payloads=payloads
    )
    (second.root / "unexpected").write_bytes(b"unexpected")
    with pytest.raises(CudaResumeArchiveError, match="unexpected entry"):
        load_cuda_resume_archive(root=second.root)


def test_cuda_resume_archive_rejects_incomplete_payload_inventory(tmp_path: Path) -> None:
    bundle, payloads = _archive_fixture()
    payloads.pop(next(iter(payloads)))
    with pytest.raises(CudaResumeArchiveError, match="component set is incomplete"):
        write_cuda_resume_archive(root=tmp_path / "resume", bundle=bundle, component_payloads=payloads)
