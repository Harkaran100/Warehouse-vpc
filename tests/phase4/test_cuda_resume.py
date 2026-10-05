from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import torch

from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.cuda_resume import (
    CudaResumeArchiveError,
    _decode_training_trace,
    _encode_training_trace,
    capture_cuda_trainer_state,
    load_cuda_resume_archive,
    restore_cuda_trainer_state,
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
        CheckpointComponentKind.MODEL_GRADIENTS,
        CheckpointComponentKind.EMA_WEIGHTS,
        CheckpointComponentKind.OPTIMIZER_STATE,
        CheckpointComponentKind.LR_SCHEDULER_STATE,
        CheckpointComponentKind.GRADIENT_SCALER_STATE,
        CheckpointComponentKind.PYTHON_RNG_STATE,
        CheckpointComponentKind.NUMPY_RNG_STATE,
        CheckpointComponentKind.TORCH_CPU_RNG_STATE,
        CheckpointComponentKind.DATA_SAMPLER_STATE,
        CheckpointComponentKind.DATALOADER_GENERATOR_STATE,
        CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE,
        CheckpointComponentKind.TRAINER_STATE,
        CheckpointComponentKind.TRAINING_TRACE_STATE,
    )
    payloads: dict[tuple[CheckpointComponentKind, int | None], bytes] = {
        (kind, None): f"payload:{kind.value}".encode() for kind in kinds
    }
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
    archive = write_cuda_resume_archive(
        root=tmp_path / "resume", bundle=bundle, component_payloads=payloads
    )

    assert archive.bundle == bundle
    assert set(archive.component_paths) == set(payloads)
    assert {key: path.read_bytes() for key, path in archive.component_paths.items()} == payloads
    assert load_cuda_resume_archive(root=archive.root).bundle == bundle


def test_cuda_resume_archive_rejects_mutation_and_extra_entries(tmp_path: Path) -> None:
    bundle, payloads = _archive_fixture()
    archive = write_cuda_resume_archive(
        root=tmp_path / "resume", bundle=bundle, component_payloads=payloads
    )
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


def test_cuda_resume_archive_ignores_only_exact_sagemaker_sync_markers(
    tmp_path: Path,
) -> None:
    bundle, payloads = _archive_fixture()
    archive = write_cuda_resume_archive(
        root=tmp_path / "resume", bundle=bundle, component_payloads=payloads
    )
    (archive.root / "resume-bundle.json.sagemaker-uploading").write_bytes(b"sync")
    component = next(iter(archive.component_paths.values()))
    component.with_name(f"{component.name}.sagemaker-uploaded").write_bytes(b"sync")

    assert load_cuda_resume_archive(root=archive.root).bundle == bundle

    orphan = archive.root / "orphan.sagemaker-uploading"
    orphan.write_bytes(b"sync")
    with pytest.raises(CudaResumeArchiveError, match="unexpected entry"):
        load_cuda_resume_archive(root=archive.root)


def test_cuda_resume_archive_rejects_incomplete_payload_inventory(tmp_path: Path) -> None:
    bundle, payloads = _archive_fixture()
    payloads.pop(next(iter(payloads)))
    with pytest.raises(CudaResumeArchiveError, match="component set is incomplete"):
        write_cuda_resume_archive(
            root=tmp_path / "resume", bundle=bundle, component_payloads=payloads
        )


def test_cuda_training_trace_round_trips_full_candidate_epoch_without_json_array_limit() -> None:
    sample_order = tuple(f"record-{index:05d}-{'a' * 48}" for index in range(14_296))
    metric_trace = ({"fitness": 0.25, "metrics.map50": 0.548},)

    payload = _encode_training_trace(sample_order, metric_trace)

    assert payload.startswith(b"WAREHOUSE-VPC-CUDA-TRACE-V1\n14296\n")
    assert _decode_training_trace(payload) == (sample_order, metric_trace)

    changed = payload.replace(b"\n14296\n", b"\n14295\n", 1)
    with pytest.raises(CudaResumeArchiveError, match="trace count"):
        _decode_training_trace(changed)


def _fake_trainer() -> Any:
    model = torch.nn.Linear(2, 1)
    model.criterion = SimpleNamespace(updates=1, o2m=0.45, o2o=0.55)  # type: ignore[assignment]
    optimizer = torch.optim.SGD(model.parameters(), lr=0.1, momentum=0.9)
    loss = model(torch.tensor([[1.0, 2.0]])).sum()
    loss.backward()
    optimizer.step()
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=lambda _: 1.0)
    generator = torch.Generator().manual_seed(17)
    sampler_generator = torch.Generator().manual_seed(19)
    return SimpleNamespace(
        device=torch.device("cuda:0"),
        model=model,
        ema=SimpleNamespace(ema=deepcopy(model), updates=7),
        optimizer=optimizer,
        scheduler=scheduler,
        scaler=torch.amp.GradScaler("cuda", enabled=False),
        train_loader=SimpleNamespace(
            generator=generator,
            dataset=tuple(range(64)),
            sampler=SimpleNamespace(generator=sampler_generator),
        ),
        stopper=SimpleNamespace(
            best_fitness=0.25,
            best_epoch=1,
            patience=15,
            possible_stop=False,
        ),
        best_fitness=0.25,
        fitness=0.25,
        accumulate=15,
        start_epoch=1,
    )


def _bundle_from_snapshot(snapshot: Any) -> TrainingCheckpointBundleV1:
    return TrainingCheckpointBundleV1(
        plan=_record(b"plan"),
        source_request=_record(b"request"),
        run_id="cuda-resume-qualification",
        source_attempt=1,
        checkpoint_artifact_id="interruption-epoch-1",
        checkpoint_step=1,
        checkpoint_blob=checkpoint_component_aggregate_blob(snapshot.components),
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
        gradient_scaler_enabled=False,
        cuda_device_count=1,
        progress=snapshot.observation.progress,
        early_stopping=snapshot.observation.early_stopping,
        selection_metric=CheckpointSelectionMetricV1(
            metric_id="trainer-fitness",
            metric_value=0.25,
        ),
        components=snapshot.components,
    )


def test_cuda_trainer_state_capture_and_restore_is_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cuda_state = {"value": torch.tensor([7, 8, 9], dtype=torch.uint8)}
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 1)
    monkeypatch.setattr(torch.cuda, "get_rng_state_all", lambda: [cuda_state["value"].clone()])
    monkeypatch.setattr(
        torch.cuda,
        "set_rng_state",
        lambda value, device=0: cuda_state.update(value=value.clone()),
    )
    np.random.seed(23)
    torch.manual_seed(29)
    trainer = _fake_trainer()
    checkpoint = tmp_path / "last.pt"
    checkpoint.write_bytes(b"exact-full-checkpoint")
    sample_order = tuple(f"sample-{index:03d}" for index in range(64))
    metric_trace = ({"fitness": 0.25, "map50": 0.1},)
    snapshot = capture_cuda_trainer_state(
        trainer=trainer,
        completed_epochs=1,
        global_step=16,
        samples_consumed=64,
        last_optimizer_step=15,
        sample_order=sample_order,
        metric_trace=metric_trace,
        selected_checkpoint=checkpoint,
    )
    bundle = _bundle_from_snapshot(snapshot)
    archive = write_cuda_resume_archive(
        root=tmp_path / "resume",
        bundle=bundle,
        component_payloads=snapshot.component_payloads,
    )

    resumed = _fake_trainer()
    resumed.ema.updates = 0
    resumed.best_fitness = -1.0
    resumed.fitness = -1.0
    resumed.model.criterion.updates = 0
    resumed.model.criterion.o2m = 0.8
    resumed.model.criterion.o2o = 0.2
    resumed.accumulate = 16
    restored = restore_cuda_trainer_state(trainer=resumed, archive=archive)
    assert restored.last_optimizer_step == 15
    assert restored.accumulation_steps == 15
    assert restored.sample_order == sample_order
    assert restored.metric_trace == metric_trace
    assert restored.selected_checkpoint == snapshot.observation.ema_state
    assert resumed.ema.updates == 7
    assert resumed.best_fitness == 0.25
    assert resumed.fitness == 0.25
    assert resumed.model.criterion.updates == 1
    assert resumed.model.criterion.o2m == 0.45
    assert resumed.model.criterion.o2o == 0.55
    assert resumed.accumulate == 15
    checkpoint.write_bytes(b"same-state-different-wall-clock-metadata")
    recaptured = capture_cuda_trainer_state(
        trainer=resumed,
        completed_epochs=1,
        global_step=16,
        samples_consumed=64,
        last_optimizer_step=restored.last_optimizer_step,
        sample_order=restored.sample_order,
        metric_trace=restored.metric_trace,
        selected_checkpoint=checkpoint,
    )
    assert recaptured.observation == snapshot.observation


def test_cuda_trainer_state_capture_accepts_exact_full_epoch_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 1)
    monkeypatch.setattr(
        torch.cuda,
        "get_rng_state_all",
        lambda: [torch.tensor([7, 8, 9], dtype=torch.uint8)],
    )
    trainer = _fake_trainer()
    trainer.train_loader.dataset = tuple(range(14_296))
    checkpoint = tmp_path / "last.pt"
    checkpoint.write_bytes(b"exact-full-candidate-checkpoint")
    sample_order = tuple(f"record-{index:05d}-{'a' * 48}" for index in range(14_296))
    metric_trace = ({"fitness": 0.25, "metrics.map50": 0.548},)

    snapshot = capture_cuda_trainer_state(
        trainer=trainer,
        completed_epochs=1,
        global_step=3_574,
        samples_consumed=14_296,
        last_optimizer_step=3_573,
        sample_order=sample_order,
        metric_trace=metric_trace,
        selected_checkpoint=checkpoint,
    )

    trace = snapshot.component_payloads[
        (CheckpointComponentKind.TRAINING_TRACE_STATE, None)
    ]
    assert _decode_training_trace(trace) == (sample_order, metric_trace)
