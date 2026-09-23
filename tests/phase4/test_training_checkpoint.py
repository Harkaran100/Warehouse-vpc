from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.manifests import (
    BlobIdentity,
    CanonicalRecordIdentity,
    SeedSet,
)
from warehouse_vpc.modeling.training_checkpoint import (
    MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES,
    CheckpointAccelerator,
    CheckpointBundleReferenceV1,
    CheckpointComponentKind,
    CheckpointSelectionMetricV1,
    CheckpointStateComponentV1,
    EarlyStoppingStateV1,
    ResumeEquivalenceObservationV1,
    ResumeInterruptionEvidenceV1,
    ResumeQualificationOutcome,
    ResumeQualificationReportV1,
    TrainingCheckpointArtifact,
    TrainingCheckpointBundleIndexV1,
    TrainingCheckpointBundleV1,
    TrainingCheckpointError,
    TrainingProgressStateV1,
    build_resume_qualification_report,
    checkpoint_component_aggregate_blob,
    freeze_training_checkpoint_bundle,
    freeze_training_checkpoint_bundle_index,
    load_training_checkpoint_bundle,
    load_training_checkpoint_bundle_index,
)


def _record(value: str) -> CanonicalRecordIdentity:
    payload = value.encode()
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


def _record_payload(value: JsonValue) -> CanonicalRecordIdentity:
    payload = canonical_bytes(value)
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


def _blob_payload(payload: bytes) -> BlobIdentity:
    return BlobIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        media_type="application/json",
    )


def _component(kind: CheckpointComponentKind) -> CheckpointStateComponentV1:
    return CheckpointStateComponentV1(
        kind=kind,
        blob=_blob_payload(canonical_bytes(cast(JsonValue, {"value": kind.value}))),
    )


def _required_components() -> tuple[CheckpointStateComponentV1, ...]:
    return tuple(
        _component(kind)
        for kind in (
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
    )


def _bundle(
    *,
    components: tuple[CheckpointStateComponentV1, ...] | None = None,
    accelerator: CheckpointAccelerator = CheckpointAccelerator.CPU,
    cuda_device_count: int = 0,
) -> TrainingCheckpointBundleV1:
    selected_components = _required_components() if components is None else components
    return TrainingCheckpointBundleV1(
        plan=_record("plan"),
        source_request=_record("request"),
        run_id="seed-1",
        source_attempt=1,
        checkpoint_artifact_id="checkpoint-2",
        checkpoint_step=2,
        checkpoint_blob=checkpoint_component_aggregate_blob(selected_components),
        checkpoint_format="warehouse-checkpoint-set-v1",
        seeds=SeedSet(python=1, numpy=2, framework=3, data_order=4),
        training_membership=_record("train-membership"),
        validation_membership=_record("validation-membership"),
        partial_label_policy_sha256=hashlib.sha256(b"policy").hexdigest(),
        class_order=(CanonicalClass.PERSON, CanonicalClass.FORKLIFT),
        training_parameters=_record("parameters"),
        execution_environment=_record("environment"),
        container_image=_record("container-image"),
        accelerator=accelerator,
        ema_enabled=True,
        gradient_scaler_enabled=True,
        cuda_device_count=cuda_device_count,
        progress=TrainingProgressStateV1(
            completed_epochs=2,
            active_epoch=3,
            next_batch_index=0,
            global_step=20,
            samples_consumed=160,
        ),
        early_stopping=EarlyStoppingStateV1(
            metric_id="trainer-fitness",
            direction="MINIMIZE",
            best_metric=0.25,
            best_epoch=2,
            patience_epochs=15,
            epochs_without_improvement=0,
        ),
        selection_metric=CheckpointSelectionMetricV1(
            metric_id="validation.minimum-gate-margin",
            metric_value=0.25,
            metric_evidence=_record("metric-evidence"),
        ),
        components=selected_components,
    )


def _artifact(payload: bytes) -> TrainingCheckpointArtifact:
    return TrainingCheckpointArtifact(
        payload=payload,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
        ),
    )


def test_checkpoint_bundle_is_canonical_bounded_and_strictly_reloadable() -> None:
    bundle = _bundle()
    artifact = freeze_training_checkpoint_bundle(bundle)

    assert load_training_checkpoint_bundle(artifact) == bundle
    assert len(artifact.payload) < 16_384

    indented = bundle.model_dump_json(indent=2).encode()
    with pytest.raises(TrainingCheckpointError, match="not canonical"):
        load_training_checkpoint_bundle(_artifact(indented))

    duplicate = artifact.payload.replace(
        b'"schema_version":1',
        b'"schema_version":1,"schema_version":1',
        1,
    )
    future = artifact.payload.replace(b'"schema_version":1', b'"schema_version":2', 1)
    for payload in (duplicate, future):
        with pytest.raises(TrainingCheckpointError, match="invalid"):
            load_training_checkpoint_bundle(_artifact(payload))

    oversized = b"x" * (MAX_TRAINING_CHECKPOINT_BUNDLE_BYTES + 1)
    with pytest.raises(ValueError, match="invalid byte size"):
        _artifact(oversized)


def test_checkpoint_bundle_index_is_canonical_and_rejects_unsafe_bytes() -> None:
    index = TrainingCheckpointBundleIndexV1(
        checkpoints=(
            CheckpointBundleReferenceV1(
                checkpoint_artifact_id="checkpoint-1",
                bundle=_record("checkpoint-bundle"),
            ),
        )
    )
    artifact = freeze_training_checkpoint_bundle_index(index)
    assert load_training_checkpoint_bundle_index(artifact) == index

    indented = index.model_dump_json(indent=2).encode()
    with pytest.raises(TrainingCheckpointError, match="not canonical"):
        load_training_checkpoint_bundle_index(_artifact(indented))

    duplicate_key = artifact.payload.replace(
        b'"schema_version":1',
        b'"schema_version":1,"schema_version":1',
        1,
    )
    future = artifact.payload.replace(b'"schema_version":1', b'"schema_version":2', 1)
    duplicate_checkpoint = canonical_bytes(
        cast(
            JsonValue,
            {
                "checkpoints": [
                    index.checkpoints[0].model_dump(mode="json"),
                    index.checkpoints[0].model_dump(mode="json"),
                ],
                "schema_version": 1,
            },
        )
    )
    for payload in (duplicate_key, future, duplicate_checkpoint):
        with pytest.raises(TrainingCheckpointError, match="invalid"):
            load_training_checkpoint_bundle_index(_artifact(payload))


def test_checkpoint_contract_has_no_framework_network_or_filesystem_dependency() -> None:
    module_path = (
        Path(__file__).parents[2] / "src" / "warehouse_vpc" / "modeling" / "training_checkpoint.py"
    )
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported = {
        node.names[0].name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert imported.isdisjoint(
        {
            "boto3",
            "botocore",
            "numpy",
            "os",
            "pathlib",
            "requests",
            "socket",
            "subprocess",
            "torch",
            "ultralytics",
            "urllib",
        }
    )


@pytest.mark.parametrize(
    "missing",
    [
        CheckpointComponentKind.MODEL_WEIGHTS,
        CheckpointComponentKind.OPTIMIZER_STATE,
        CheckpointComponentKind.LR_SCHEDULER_STATE,
        CheckpointComponentKind.PYTHON_RNG_STATE,
        CheckpointComponentKind.NUMPY_RNG_STATE,
        CheckpointComponentKind.TORCH_CPU_RNG_STATE,
        CheckpointComponentKind.DATA_SAMPLER_STATE,
        CheckpointComponentKind.DATALOADER_GENERATOR_STATE,
    ],
)
def test_checkpoint_bundle_rejects_every_missing_required_state(
    missing: CheckpointComponentKind,
) -> None:
    components = tuple(item for item in _required_components() if item.kind is not missing)
    with pytest.raises(ValidationError, match="missing required continuation state"):
        _bundle(components=components)


def test_checkpoint_bundle_enforces_conditional_ema_scaler_and_cuda_state() -> None:
    without_ema = tuple(
        item
        for item in _required_components()
        if item.kind is not CheckpointComponentKind.EMA_WEIGHTS
    )
    with pytest.raises(ValidationError, match="EMA flag"):
        _bundle(components=without_ema)

    cuda_states = tuple(
        CheckpointStateComponentV1(
            kind=CheckpointComponentKind.TORCH_CUDA_RNG_STATE,
            replica_index=index,
            blob=_blob_payload(f"cuda-{index}".encode()),
        )
        for index in range(2)
    )
    complete = _bundle(
        components=(*_required_components(), *cuda_states),
        accelerator=CheckpointAccelerator.CUDA,
        cuda_device_count=2,
    )
    assert complete.cuda_device_count == 2

    with pytest.raises(ValidationError, match="every CUDA RNG"):
        _bundle(
            components=(*_required_components(), cuda_states[0]),
            accelerator=CheckpointAccelerator.CUDA,
            cuda_device_count=2,
        )

    with pytest.raises(ValidationError, match="MPS checkpoint requires"):
        _bundle(
            accelerator=CheckpointAccelerator.MPS,
        )
    mps = _bundle(
        components=(
            *_required_components(),
            _component(CheckpointComponentKind.TORCH_MPS_RNG_STATE),
        ),
        accelerator=CheckpointAccelerator.MPS,
    )
    assert mps.accelerator is CheckpointAccelerator.MPS


@dataclass(frozen=True, slots=True)
class _FixtureState:
    completed_epochs: int = 0
    global_step: int = 0
    samples_consumed: int = 0
    model: int = 17
    ema: int = 17
    optimizer: int = 0
    scheduler: int = 100
    scaler: int = 256
    python_rng: int = 11
    numpy_rng: int = 13
    torch_rng: int = 19
    sampler: int = 0
    loader: int = 23
    early_stopping_metric_id: str = "trainer-fitness"
    early_stopping_direction: str = "MINIMIZE"
    best_metric: float = 10_000.0
    best_epoch: int = 0
    bad_epochs: int = 0
    patience: int = 20


def _next_rng(value: int, multiplier: int, increment: int) -> int:
    return (value * multiplier + increment) % 2_147_483_647


def _run_fixture(
    state: _FixtureState,
    *,
    target_step: int,
    sample_order: tuple[int, ...] = (),
    metric_trace: tuple[int, ...] = (),
    checkpoint_trace: tuple[BlobIdentity, ...] = (),
) -> tuple[_FixtureState, tuple[int, ...], tuple[int, ...], tuple[BlobIdentity, ...]]:
    current = state
    samples = list(sample_order)
    metrics = list(metric_trace)
    checkpoints = list(checkpoint_trace)
    while current.completed_epochs < target_step:
        python_rng = _next_rng(current.python_rng, 48_271, 0)
        numpy_rng = _next_rng(current.numpy_rng, 16_807, 3)
        torch_rng = _next_rng(current.torch_rng, 69_069, 1)
        loader = (current.loader * 37 + torch_rng) % 997
        sample = (current.sampler + loader + python_rng + numpy_rng) % 31
        optimizer = (current.optimizer * 7 + sample + torch_rng % 101) % 1_000_003
        scheduler = max(1, current.scheduler - 3)
        scaler = (current.scaler * 2 + (python_rng % 5)) % 65_521
        model = (current.model + optimizer * scheduler + scaler) % 1_000_003
        ema = (current.ema * 9 + model) // 10
        completed_epochs = current.completed_epochs + 1
        global_step = current.global_step + 10
        sampler = (current.sampler + 1) % 31
        samples.append(sample)
        metrics.append((model + ema + completed_epochs) % 10_001)
        metric = float(metrics[-1])
        checkpoints.append(
            _blob_payload(
                canonical_bytes(
                    cast(
                        JsonValue,
                        {
                            "epoch": completed_epochs,
                            "metric": metrics[-1],
                            "model": model,
                            "ema": ema,
                        },
                    )
                )
            )
        )
        if metric < current.best_metric:
            best_metric = metric
            best_epoch = completed_epochs
            bad_epochs = 0
        else:
            best_metric = current.best_metric
            best_epoch = current.best_epoch
            bad_epochs = current.bad_epochs + 1
        current = _FixtureState(
            completed_epochs=completed_epochs,
            global_step=global_step,
            samples_consumed=current.samples_consumed + 32,
            model=model,
            ema=ema,
            optimizer=optimizer,
            scheduler=scheduler,
            scaler=scaler,
            python_rng=python_rng,
            numpy_rng=numpy_rng,
            torch_rng=torch_rng,
            sampler=sampler,
            loader=loader,
            early_stopping_metric_id=current.early_stopping_metric_id,
            early_stopping_direction=current.early_stopping_direction,
            best_metric=best_metric,
            best_epoch=best_epoch,
            bad_epochs=bad_epochs,
            patience=current.patience,
        )
    return current, tuple(samples), tuple(metrics), tuple(checkpoints)


def _fixture_components(
    state: _FixtureState,
) -> tuple[tuple[CheckpointStateComponentV1, ...], dict[CheckpointComponentKind, bytes]]:
    values = {
        CheckpointComponentKind.MODEL_WEIGHTS: state.model,
        CheckpointComponentKind.EMA_WEIGHTS: state.ema,
        CheckpointComponentKind.OPTIMIZER_STATE: state.optimizer,
        CheckpointComponentKind.LR_SCHEDULER_STATE: state.scheduler,
        CheckpointComponentKind.GRADIENT_SCALER_STATE: state.scaler,
        CheckpointComponentKind.PYTHON_RNG_STATE: state.python_rng,
        CheckpointComponentKind.NUMPY_RNG_STATE: state.numpy_rng,
        CheckpointComponentKind.TORCH_CPU_RNG_STATE: state.torch_rng,
        CheckpointComponentKind.DATA_SAMPLER_STATE: state.sampler,
        CheckpointComponentKind.DATALOADER_GENERATOR_STATE: state.loader,
    }
    payloads = {
        kind: canonical_bytes(cast(JsonValue, {"value": value})) for kind, value in values.items()
    }
    components = tuple(
        CheckpointStateComponentV1(kind=kind, blob=_blob_payload(payload))
        for kind, payload in payloads.items()
    )
    return components, payloads


def _restore_fixture(
    bundle: TrainingCheckpointBundleV1,
    payloads: dict[CheckpointComponentKind, bytes],
) -> _FixtureState:
    values: dict[CheckpointComponentKind, int] = {}
    for component in bundle.components:
        payload = payloads[component.kind]
        assert _blob_payload(payload) == component.blob
        values[component.kind] = int(json.loads(payload)["value"])
    return _FixtureState(
        completed_epochs=bundle.progress.completed_epochs,
        global_step=bundle.progress.global_step,
        samples_consumed=bundle.progress.samples_consumed,
        model=values[CheckpointComponentKind.MODEL_WEIGHTS],
        ema=values[CheckpointComponentKind.EMA_WEIGHTS],
        optimizer=values[CheckpointComponentKind.OPTIMIZER_STATE],
        scheduler=values[CheckpointComponentKind.LR_SCHEDULER_STATE],
        scaler=values[CheckpointComponentKind.GRADIENT_SCALER_STATE],
        python_rng=values[CheckpointComponentKind.PYTHON_RNG_STATE],
        numpy_rng=values[CheckpointComponentKind.NUMPY_RNG_STATE],
        torch_rng=values[CheckpointComponentKind.TORCH_CPU_RNG_STATE],
        sampler=values[CheckpointComponentKind.DATA_SAMPLER_STATE],
        loader=values[CheckpointComponentKind.DATALOADER_GENERATOR_STATE],
        early_stopping_metric_id=bundle.early_stopping.metric_id,
        early_stopping_direction=bundle.early_stopping.direction,
        best_metric=bundle.early_stopping.best_metric,
        best_epoch=bundle.early_stopping.best_epoch,
        bad_epochs=bundle.early_stopping.epochs_without_improvement,
        patience=bundle.early_stopping.patience_epochs,
    )


def _observation(
    state: _FixtureState,
    sample_order: tuple[int, ...],
    metric_trace: tuple[int, ...],
    checkpoint_trace: tuple[BlobIdentity, ...],
) -> ResumeEquivalenceObservationV1:
    if (
        len(metric_trace) != len(checkpoint_trace)
        or state.best_epoch < 1
        or state.best_epoch > len(checkpoint_trace)
    ):
        raise AssertionError("fixture checkpoint selection state is inconsistent")
    return ResumeEquivalenceObservationV1(
        progress=TrainingProgressStateV1(
            completed_epochs=state.completed_epochs,
            active_epoch=state.completed_epochs + 1,
            next_batch_index=0,
            global_step=state.global_step,
            samples_consumed=state.samples_consumed,
        ),
        early_stopping=EarlyStoppingStateV1(
            metric_id=state.early_stopping_metric_id,
            direction=cast(
                Literal["MINIMIZE", "MAXIMIZE"],
                state.early_stopping_direction,
            ),
            best_metric=state.best_metric,
            best_epoch=state.best_epoch,
            patience_epochs=state.patience,
            epochs_without_improvement=state.bad_epochs,
        ),
        model_state=_blob_payload(canonical_bytes(cast(JsonValue, state.model))),
        ema_state=_blob_payload(canonical_bytes(cast(JsonValue, state.ema))),
        optimizer_state=_blob_payload(canonical_bytes(cast(JsonValue, state.optimizer))),
        scheduler_state=_blob_payload(canonical_bytes(cast(JsonValue, state.scheduler))),
        scaler_state=_blob_payload(canonical_bytes(cast(JsonValue, state.scaler))),
        rng_state=_record_payload(
            cast(
                JsonValue,
                [state.python_rng, state.numpy_rng, state.torch_rng],
            )
        ),
        data_order_state=_record_payload(cast(JsonValue, [state.sampler, state.loader])),
        sample_order=_record_payload(cast(JsonValue, list(sample_order))),
        metric_trace=_record_payload(cast(JsonValue, list(metric_trace))),
        selected_checkpoint=checkpoint_trace[state.best_epoch - 1],
    )


def _interruption_evidence(
    *,
    restored_bundle: CanonicalRecordIdentity | None = None,
    prior_trace: CanonicalRecordIdentity | None = None,
) -> ResumeInterruptionEvidenceV1:
    return ResumeInterruptionEvidenceV1(
        fixture_runner=_record("deterministic-fixture-runner-v1"),
        restored_bundle=restored_bundle or _record("fixture-checkpoint-bundle"),
        prior_trace=prior_trace or _record("fixture-prior-trace"),
        interruption_completed_epochs=4,
        target_completed_epochs=8,
    )


def test_interrupted_resume_fixture_matches_uninterrupted_terminal_state() -> None:
    control_state, control_samples, control_metrics, control_checkpoints = _run_fixture(
        _FixtureState(),
        target_step=8,
    )
    interrupted, partial_samples, partial_metrics, partial_checkpoints = _run_fixture(
        _FixtureState(),
        target_step=4,
    )
    components, payloads = _fixture_components(interrupted)
    template = _bundle(components=components)
    bundle = template.model_copy(
        update={
            "checkpoint_step": interrupted.completed_epochs,
            "checkpoint_blob": checkpoint_component_aggregate_blob(components),
            "progress": TrainingProgressStateV1(
                completed_epochs=interrupted.completed_epochs,
                active_epoch=interrupted.completed_epochs + 1,
                next_batch_index=0,
                global_step=interrupted.global_step,
                samples_consumed=interrupted.samples_consumed,
            ),
            "early_stopping": EarlyStoppingStateV1(
                metric_id="trainer-fitness",
                direction="MINIMIZE",
                best_metric=interrupted.best_metric,
                best_epoch=interrupted.best_epoch,
                patience_epochs=interrupted.patience,
                epochs_without_improvement=interrupted.bad_epochs,
            ),
        }
    )
    frozen = freeze_training_checkpoint_bundle(bundle)
    restored = _restore_fixture(load_training_checkpoint_bundle(frozen), payloads)
    prior_trace_payload = canonical_bytes(
        cast(
            JsonValue,
            {
                "metric_trace": list(partial_metrics),
                "sample_order": list(partial_samples),
                "checkpoint_trace": [item.model_dump(mode="json") for item in partial_checkpoints],
            },
        )
    )
    restored_trace = json.loads(prior_trace_payload)
    resumed_state, resumed_samples, resumed_metrics, resumed_checkpoints = _run_fixture(
        restored,
        target_step=8,
        sample_order=tuple(restored_trace["sample_order"]),
        metric_trace=tuple(restored_trace["metric_trace"]),
        checkpoint_trace=tuple(
            BlobIdentity.model_validate(item) for item in restored_trace["checkpoint_trace"]
        ),
    )
    evidence = _interruption_evidence(
        restored_bundle=frozen.identity,
        prior_trace=_record_payload(cast(JsonValue, restored_trace)),
    )

    report = build_resume_qualification_report(
        interruption_evidence=evidence,
        control=_observation(
            control_state,
            control_samples,
            control_metrics,
            control_checkpoints,
        ),
        interrupted_then_resumed=_observation(
            resumed_state,
            resumed_samples,
            resumed_metrics,
            resumed_checkpoints,
        ),
    )

    assert report.outcome is ResumeQualificationOutcome.EQUIVALENT
    assert report.mismatch_fields == ()
    assert report.spot_training_authorized is False
    assert control_state.best_epoch < control_state.completed_epochs
    assert report.control.selected_checkpoint == control_checkpoints[control_state.best_epoch - 1]
    assert report.control.selected_checkpoint != control_checkpoints[-1]

    corrupted_state, corrupted_samples, corrupted_metrics, corrupted_checkpoints = _run_fixture(
        replace(restored, scheduler=restored.scheduler + 1),
        target_step=8,
        sample_order=tuple(restored_trace["sample_order"]),
        metric_trace=tuple(restored_trace["metric_trace"]),
        checkpoint_trace=tuple(
            BlobIdentity.model_validate(item) for item in restored_trace["checkpoint_trace"]
        ),
    )
    corrupted = build_resume_qualification_report(
        interruption_evidence=evidence,
        control=_observation(
            control_state,
            control_samples,
            control_metrics,
            control_checkpoints,
        ),
        interrupted_then_resumed=_observation(
            corrupted_state,
            corrupted_samples,
            corrupted_metrics,
            corrupted_checkpoints,
        ),
    )
    assert corrupted.outcome is ResumeQualificationOutcome.NOT_EQUIVALENT
    assert "model_state" in corrupted.mismatch_fields
    assert "scheduler_state" in corrupted.mismatch_fields


def test_checkpoint_bundle_binds_exact_component_inventory_and_epoch_boundary() -> None:
    bundle = _bundle()
    with pytest.raises(ValidationError, match="exact canonical component inventory"):
        TrainingCheckpointBundleV1.model_validate(
            {
                **bundle.model_dump(mode="python"),
                "checkpoint_blob": _blob_payload(b"unbound-checkpoint-archive"),
            }
        )
    with pytest.raises(ValidationError, match="epoch boundary"):
        TrainingProgressStateV1(
            completed_epochs=2,
            active_epoch=3,
            next_batch_index=1,
            global_step=20,
            samples_consumed=160,
        )


@pytest.mark.parametrize(
    ("field", "replacement", "expected_mismatch"),
    (
        ("global_step", 81, "progress"),
        ("samples_consumed", 257, "progress"),
        ("model", 1, "model_state"),
        ("ema", 1, "ema_state"),
        ("optimizer", 1, "optimizer_state"),
        ("scheduler", 1, "scheduler_state"),
        ("scaler", 1, "scaler_state"),
        ("python_rng", 1, "rng_state"),
        ("numpy_rng", 1, "rng_state"),
        ("torch_rng", 1, "rng_state"),
        ("sampler", 1, "data_order_state"),
        ("loader", 1, "data_order_state"),
        ("early_stopping_metric_id", "other-fitness", "early_stopping"),
        ("early_stopping_direction", "MAXIMIZE", "early_stopping"),
        ("best_metric", 1.0, "early_stopping"),
        ("best_epoch", 1, "early_stopping"),
        ("bad_epochs", 1, "early_stopping"),
        ("patience", 19, "early_stopping"),
    ),
)
def test_resume_qualification_detects_each_continuation_state_category(
    field: str,
    replacement: object,
    expected_mismatch: str,
) -> None:
    state, samples, metrics, checkpoints = _run_fixture(_FixtureState(), target_step=8)
    control = _observation(state, samples, metrics, checkpoints)
    corrupted = _observation(
        replace(state, **cast(Any, {field: replacement})),
        samples,
        metrics,
        checkpoints,
    )

    report = build_resume_qualification_report(
        interruption_evidence=_interruption_evidence(),
        control=control,
        interrupted_then_resumed=corrupted,
    )

    assert report.outcome is ResumeQualificationOutcome.NOT_EQUIVALENT
    assert expected_mismatch in report.mismatch_fields


def test_resume_qualification_cannot_claim_equivalence_for_different_state() -> None:
    state, samples, metrics, checkpoints = _run_fixture(_FixtureState(), target_step=8)
    control = _observation(state, samples, metrics, checkpoints)
    resumed = control.model_copy(update={"scheduler_state": _blob_payload(b"changed")})

    with pytest.raises(ValidationError, match="outcome and mismatches disagree"):
        ResumeQualificationReportV1(
            interruption_evidence=_interruption_evidence(),
            control=control,
            interrupted_then_resumed=resumed,
            outcome=ResumeQualificationOutcome.EQUIVALENT,
            mismatch_fields=(),
        )


def test_resume_qualification_requires_the_bound_target_horizon() -> None:
    state, samples, metrics, checkpoints = _run_fixture(_FixtureState(), target_step=8)
    control = _observation(state, samples, metrics, checkpoints)
    short = _observation(
        replace(state, completed_epochs=7),
        samples,
        metrics,
        checkpoints,
    )

    with pytest.raises(ValidationError, match="bound target horizon"):
        build_resume_qualification_report(
            interruption_evidence=_interruption_evidence(),
            control=control,
            interrupted_then_resumed=short,
        )
