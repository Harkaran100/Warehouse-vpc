from __future__ import annotations

import ast
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import (
    ContractCanonicalizationError,
    JsonValue,
    canonical_bytes,
)
from warehouse_vpc.modeling import training as training_module
from warehouse_vpc.modeling.contracts import CanonicalClass, WarehouseModelTask
from warehouse_vpc.modeling.manifests import (
    ArtifactClassBinding,
    ArtifactTaskCapability,
    AssetPurpose,
    BlobIdentity,
    CanonicalRecordIdentity,
    ColorSpace,
    DatasetManifestBody,
    DatasetPartition,
    DependencyLockIdentity,
    ExecutionEnvironment,
    InterpolationMode,
    ManifestCollectionV1,
    ManifestDocumentV1,
    ManifestReference,
    MappingDisposition,
    ModelArtifactManifestBody,
    ModelArtifactStage,
    OntologyConversionManifestBody,
    PipelineIdentity,
    PreprocessingSpec,
    ProducedArtifact,
    RepositoryState,
    ResizeMode,
    RunOutcome,
    SeedSet,
    SourceAssetManifestBody,
    SourceAssetRole,
    SourceClassMapping,
    SplitManifestBody,
    SplitPartitionRecord,
    TrainingRunManifestBody,
)
from warehouse_vpc.modeling.training import (
    MAX_TRAINING_ARTIFACT_BYTES,
    MAX_TRAINING_LEDGER_BYTES,
    CheckpointContinuationPolicyV1,
    CheckpointMeasurementV1,
    CheckpointMetricDirection,
    CheckpointSelectionRuleV1,
    CheckpointTieBreaker,
    DevelopmentCalibrationBinV1,
    DevelopmentGateMetric,
    DevelopmentGateObservationV1,
    NetworkAccessDenied,
    NetworkDenyGuard,
    NetworkIsolationMode,
    PlannedTrainingRunV1,
    ResourceObservationStatus,
    ResumeCheckpointV1,
    RetryMode,
    TrainerBoundaryV1,
    TrainerReceiptBundle,
    TrainerReceiptV1,
    TrainingArtifact,
    TrainingAttemptRecordV1,
    TrainingAttemptRequestV1,
    TrainingHarnessError,
    TrainingLedgerArtifact,
    TrainingParameterV1,
    TrainingPlanOutcome,
    TrainingPlanV1,
    TrainingPurpose,
    TrainingResourceObservationV1,
    TrainingRunBoundsV1,
    TrainingRunLedgerV1,
    UnsupportedTrainingHarnessVersion,
    admit_training_receipt,
    build_development_validation_gate_margin,
    build_training_run_manifest,
    empty_training_ledger,
    execute_training_attempt,
    freeze_trainer_receipt,
    freeze_training_plan,
    load_training_ledger,
    load_training_plan_report,
    mac_mps_smoke_definition,
    plan_training_attempt,
    summarize_training_plan,
)
from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointAccelerator,
    CheckpointComponentKind,
    CheckpointSelectionMetricV1,
    CheckpointStateComponentV1,
    EarlyStoppingStateV1,
    TrainingCheckpointArtifact,
    TrainingCheckpointBundleV1,
    TrainingProgressStateV1,
    checkpoint_component_aggregate_blob,
    freeze_training_checkpoint_bundle,
    load_training_checkpoint_bundle,
    load_training_checkpoint_bundle_index,
)

_NOW = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _blob(value: str, *, media_type: str = "application/octet-stream") -> BlobIdentity:
    return BlobIdentity(
        sha256=_digest(value),
        byte_size=len(value.encode()),
        media_type=media_type,
    )


def _record(value: str) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(sha256=_digest(value), byte_size=len(value.encode()))


def _canonical_record(value: JsonValue) -> CanonicalRecordIdentity:
    payload = canonical_bytes(value)
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
    )


def _repository(*, dirty: bool = False) -> RepositoryState:
    return RepositoryState(
        repository_id="warehouse-vpc",
        commit_sha="a" * 40,
        dirty=dirty,
        dirty_diff_sha256=_digest("dirty") if dirty else None,
    )


def _environment() -> ExecutionEnvironment:
    return ExecutionEnvironment(
        python_version="3.12.11",
        platform_os="darwin",
        platform_architecture="arm64",
        accelerator="mps",
        framework_id="trainer-double",
        framework_version="1.0.0",
        dependency_locks=(DependencyLockIdentity(lock_id="uv", blob=_blob("uv-lock")),),
    )


def _pipeline() -> PipelineIdentity:
    return PipelineIdentity(
        pipeline_id="warehouse-detector",
        pipeline_version=1,
        ontology_contract_sha256=_digest("ontology-v1"),
        preprocessing=PreprocessingSpec(
            width=640,
            height=640,
            color_space=ColorSpace.RGB,
            resize_mode=ResizeMode.LETTERBOX,
            interpolation=InterpolationMode.BILINEAR,
            auto_orient=True,
            pixel_scale=1.0 / 255.0,
            channel_mean=(0.0, 0.0, 0.0),
            channel_std=(1.0, 1.0, 1.0),
            pad_value=(114, 114, 114),
        ),
        class_bindings=(
            ArtifactClassBinding(output_index=0, canonical_class_id=CanonicalClass.PERSON),
        ),
        task_capabilities=(
            ArtifactTaskCapability(
                task_id=WarehouseModelTask.PEOPLE,
                class_ids=(CanonicalClass.PERSON,),
            ),
        ),
    )


@dataclass(frozen=True)
class InputFixture:
    manifests: ManifestCollectionV1
    base: ManifestDocumentV1
    dataset: ManifestDocumentV1
    split: ManifestDocumentV1
    conversion: ManifestDocumentV1


def _input_fixture() -> InputFixture:
    base_source = ManifestDocumentV1.create(
        SourceAssetManifestBody(
            source_asset_id="synthetic-base-source",
            source_name="Generated base bytes",
            source_version="fixture-1",
            source_locator_digest=_digest("base-locator"),
            role=SourceAssetRole.BASE_MODEL,
            blob=_blob("base-weights"),
            purposes=(AssetPurpose.BASE_MODEL,),
            approval_reference="p4-008.synthetic",
        )
    )
    base = ManifestDocumentV1.create(
        ModelArtifactManifestBody(
            artifact_id="synthetic-base",
            stage=ModelArtifactStage.BASE,
            architecture="synthetic-small",
            artifact_format="fixture",
            blob=_blob("base-weights"),
            source_asset=base_source.reference,
        )
    )
    media_source = ManifestDocumentV1.create(
        SourceAssetManifestBody(
            source_asset_id="synthetic-media",
            source_name="Generated fixture media",
            source_version="fixture-1",
            source_locator_digest=_digest("media-locator"),
            role=SourceAssetRole.MEDIA,
            blob=_blob("generated-media"),
            purposes=(AssetPurpose.TRAINING, AssetPurpose.VALIDATION),
            approval_reference="p4-008.synthetic",
        )
    )
    conversion = ManifestDocumentV1.create(
        OntologyConversionManifestBody(
            conversion_id="synthetic-conversion",
            conversion_version=1,
            source_namespace="synthetic",
            source_version="fixture-1",
            ontology_contract_sha256=_digest("ontology-v1"),
            converter_source_sha256=_digest("converter"),
            class_mappings=(
                SourceClassMapping(
                    source_label="person",
                    disposition=MappingDisposition.CANONICAL,
                    canonical_class_id=CanonicalClass.PERSON,
                ),
            ),
        )
    )
    dataset = ManifestDocumentV1.create(
        DatasetManifestBody(
            dataset_id="synthetic-dataset",
            dataset_version=1,
            source_assets=(media_source.reference,),
            conversion=conversion.reference,
            canonical_annotations=_blob("annotations", media_type="application/jsonl"),
            grouping_record=_record("grouping"),
            sample_count=4,
            annotation_count=4,
            purposes=(AssetPurpose.TRAINING, AssetPurpose.VALIDATION),
        )
    )
    split = ManifestDocumentV1.create(
        SplitManifestBody(
            split_id="synthetic-split",
            split_version=1,
            dataset=dataset.reference,
            policy=_record("split-policy"),
            duplicate_report=_record("duplicate-report"),
            assignment_seed=41,
            partitions=(
                SplitPartitionRecord(
                    partition=DatasetPartition.TRAIN,
                    membership=_record("train-members"),
                    sample_count=2,
                    group_count=1,
                ),
                SplitPartitionRecord(
                    partition=DatasetPartition.VALIDATION,
                    membership=_record("validation-members"),
                    sample_count=2,
                    group_count=1,
                ),
            ),
        )
    )
    manifests = ManifestCollectionV1(
        documents=(base_source, base, media_source, conversion, dataset, split)
    )
    return InputFixture(
        manifests=manifests,
        base=base,
        dataset=dataset,
        split=split,
        conversion=conversion,
    )


def _plan(
    fixture: InputFixture,
    *,
    run_count: int = 1,
    maximum_attempts: int = 2,
    purpose: TrainingPurpose = TrainingPurpose.SYNTHETIC_SMOKE,
    direction: CheckpointMetricDirection = CheckpointMetricDirection.MAXIMIZE,
    tie_breaker: CheckpointTieBreaker = CheckpointTieBreaker.EARLIEST_STEP,
    metric_id: str = "validation-loss",
    checkpoint_continuation: bool = False,
) -> TrainingPlanV1:
    isolation = (
        NetworkIsolationMode.IN_PROCESS_TEST_GUARD
        if purpose is TrainingPurpose.SYNTHETIC_SMOKE
        else NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL
    )
    bounds = TrainingRunBoundsV1(
        max_epochs=1 if purpose is TrainingPurpose.ADMITTED_MODEL_SMOKE else 2,
        max_wall_time_seconds=30,
        max_training_samples=16,
        max_validation_samples=8,
        max_checkpoints=1 if purpose is TrainingPurpose.ADMITTED_MODEL_SMOKE else 4,
    )
    uses_gate_margin = metric_id == "validation.minimum-gate-margin"
    return TrainingPlanV1(
        plan_id="synthetic-plan",
        plan_version=1,
        purpose=purpose,
        authorization_reference="p4-008.synthetic",
        repository=_repository(),
        environment=_environment(),
        trainer=TrainerBoundaryV1(
            trainer_id="fixture-trainer",
            trainer_version="1.0.0",
            network_isolation=isolation,
        ),
        base_artifact=fixture.base.reference,
        datasets=(fixture.dataset.reference,),
        splits=(fixture.split.reference,),
        conversions=(fixture.conversion.reference,),
        consumed_partitions=(DatasetPartition.TRAIN, DatasetPartition.VALIDATION),
        pipeline=_pipeline(),
        augmentation_policy=_record("augmentation-policy"),
        partial_label_policy_sha256=(
            "0f6514cb9ac02829d9d0e74975f8c4ab23dffdcb22fcc7816aa1269a2c7af8d2"
            if uses_gate_margin
            else None
        ),
        training_membership=(
            _record("training-membership") if uses_gate_margin or checkpoint_continuation else None
        ),
        validation_membership=(
            _record("validation-membership")
            if uses_gate_margin or checkpoint_continuation
            else None
        ),
        checkpoint_continuation=(
            CheckpointContinuationPolicyV1(
                container_image=_record("fixture-container-image"),
                accelerator=CheckpointAccelerator.MPS,
                accelerator_device_count=1,
                ema_enabled=True,
                gradient_scaler_enabled=False,
                early_stopping_metric_id="trainer-fitness",
                early_stopping_direction=CheckpointMetricDirection.MINIMIZE,
                early_stopping_patience_epochs=15,
            )
            if checkpoint_continuation
            else None
        ),
        parameters=(
            TrainingParameterV1(name="batch-size", value=2),
            TrainingParameterV1(name="optimizer", value="sgd"),
        ),
        bounds=bounds,
        checkpoint_selection=CheckpointSelectionRuleV1(
            metric_id=metric_id,
            direction=direction,
            tie_breaker=tie_breaker,
        ),
        runs=tuple(
            PlannedTrainingRunV1(
                run_id=f"synthetic-seed-{index}",
                seeds=SeedSet(
                    python=index,
                    numpy=index + 10,
                    framework=index + 20,
                    data_order=index + 30,
                ),
            )
            for index in range(1, run_count + 1)
        ),
        maximum_attempts_per_run=maximum_attempts,
        trainer_failure_codes=(
            "trainer-bad-labels",
            "trainer-failed-seed",
            "trainer-interrupted",
        ),
        resumable_failure_codes=("trainer-interrupted",),
    )


def _artifact_and_request(
    *,
    plan: TrainingPlanV1 | None = None,
    checkpoint_continuation: bool = False,
) -> tuple[
    InputFixture, TrainingPlanV1, TrainingArtifact, TrainingRunLedgerV1, TrainingAttemptRequestV1
]:
    fixture = _input_fixture()
    selected_plan = (
        _plan(fixture, checkpoint_continuation=checkpoint_continuation) if plan is None else plan
    )
    artifact = freeze_training_plan(selected_plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=selected_plan.runs[0].run_id,
        requested_at=_NOW,
    )
    return fixture, selected_plan, artifact, ledger, request


def _request_identity(request: TrainingAttemptRequestV1) -> CanonicalRecordIdentity:
    payload = request.canonical_bytes()
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload)
    )


def _training_artifact(payload: bytes) -> TrainingArtifact:
    return TrainingArtifact(
        payload=payload,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
        ),
    )


def _expected_inputs(plan: TrainingPlanV1) -> tuple[ManifestReference, ...]:
    return tuple(
        sorted(
            (plan.base_artifact, *plan.datasets, *plan.splits, *plan.conversions),
            key=lambda item: (item.manifest_kind.value, item.manifest_digest),
        )
    )


def _checkpoint(
    artifact_id: str,
    step: int,
    value: float,
) -> CheckpointMeasurementV1:
    return CheckpointMeasurementV1(
        artifact_id=artifact_id,
        checkpoint_step=step,
        blob=_blob(f"{artifact_id}-bytes"),
        artifact_format="fixture",
        metric_id="validation-loss",
        metric_value=value,
    )


def _resumable_checkpoint(
    plan: TrainingPlanV1,
    request: TrainingAttemptRequestV1,
    *,
    artifact_id: str,
    step: int,
    value: float,
) -> tuple[CheckpointMeasurementV1, TrainingCheckpointArtifact]:
    continuation = plan.checkpoint_continuation
    assert continuation is not None
    class_order = tuple(
        item.canonical_class_id
        for item in sorted(
            plan.pipeline.class_bindings,
            key=lambda item: item.output_index,
        )
    )
    component_kinds = [
        CheckpointComponentKind.MODEL_WEIGHTS,
        CheckpointComponentKind.OPTIMIZER_STATE,
        CheckpointComponentKind.LR_SCHEDULER_STATE,
        CheckpointComponentKind.PYTHON_RNG_STATE,
        CheckpointComponentKind.NUMPY_RNG_STATE,
        CheckpointComponentKind.TORCH_CPU_RNG_STATE,
        CheckpointComponentKind.DATA_SAMPLER_STATE,
        CheckpointComponentKind.DATALOADER_GENERATOR_STATE,
    ]
    if continuation.ema_enabled:
        component_kinds.append(CheckpointComponentKind.EMA_WEIGHTS)
    if continuation.gradient_scaler_enabled:
        component_kinds.append(CheckpointComponentKind.GRADIENT_SCALER_STATE)
    if continuation.accelerator is CheckpointAccelerator.MPS:
        component_kinds.append(CheckpointComponentKind.TORCH_MPS_RNG_STATE)
    components = tuple(
        CheckpointStateComponentV1(
            kind=kind,
            blob=_blob(f"{artifact_id}-{kind.value.lower()}"),
        )
        for kind in component_kinds
    )
    if continuation.accelerator is CheckpointAccelerator.CUDA:
        components = (
            *components,
            *tuple(
                CheckpointStateComponentV1(
                    kind=CheckpointComponentKind.TORCH_CUDA_RNG_STATE,
                    replica_index=index,
                    blob=_blob(f"{artifact_id}-torch-cuda-rng-state-{index}"),
                )
                for index in range(continuation.accelerator_device_count)
            ),
        )
    checkpoint = _checkpoint(artifact_id, step, value).model_copy(
        update={
            "blob": checkpoint_component_aggregate_blob(components),
            "artifact_format": "warehouse-checkpoint-set-v1",
        }
    )
    bundle = freeze_training_checkpoint_bundle(
        TrainingCheckpointBundleV1(
            plan=request.plan,
            source_request=_request_identity(request),
            run_id=request.run_id,
            source_attempt=request.attempt,
            checkpoint_artifact_id=checkpoint.artifact_id,
            checkpoint_step=checkpoint.checkpoint_step,
            checkpoint_blob=checkpoint.blob,
            checkpoint_format="warehouse-checkpoint-set-v1",
            seeds=request.seeds,
            training_membership=(
                plan.training_membership or _record("fixture-training-membership")
            ),
            validation_membership=(
                plan.validation_membership or _record("fixture-validation-membership")
            ),
            partial_label_policy_sha256=plan.partial_label_policy_sha256,
            class_order=class_order,
            training_parameters=_canonical_record(
                cast(
                    JsonValue,
                    [item.model_dump(mode="json") for item in plan.parameters],
                )
            ),
            execution_environment=_canonical_record(
                cast(JsonValue, plan.environment.model_dump(mode="json"))
            ),
            container_image=continuation.container_image,
            accelerator=continuation.accelerator,
            ema_enabled=continuation.ema_enabled,
            gradient_scaler_enabled=continuation.gradient_scaler_enabled,
            cuda_device_count=(
                continuation.accelerator_device_count
                if continuation.accelerator is CheckpointAccelerator.CUDA
                else 0
            ),
            progress=TrainingProgressStateV1(
                completed_epochs=step,
                active_epoch=step + 1,
                next_batch_index=0,
                global_step=step * 10,
                samples_consumed=step * 10,
            ),
            early_stopping=EarlyStoppingStateV1(
                metric_id="trainer-fitness",
                direction="MINIMIZE",
                best_metric=value,
                best_epoch=step,
                patience_epochs=15,
                epochs_without_improvement=0,
            ),
            selection_metric=CheckpointSelectionMetricV1(
                metric_id=checkpoint.metric_id,
                metric_value=checkpoint.metric_value,
                metric_evidence=checkpoint.metric_evidence,
            ),
            components=components,
        )
    )
    return checkpoint.model_copy(update={"resume_bundle": bundle.identity}), bundle


def _gate_observations(
    *, minimum_margin_basis_points: int = 0
) -> tuple[DevelopmentGateObservationV1, ...]:
    observations: list[DevelopmentGateObservationV1] = []
    first = True
    for profile in training_module.development_task_gate_thresholds():
        for class_id in profile.classes:
            for metric_id, threshold in (
                (DevelopmentGateMetric.PRECISION, profile.minimum_precision_basis_points),
                (DevelopmentGateMetric.RECALL, profile.minimum_recall_basis_points),
                (
                    DevelopmentGateMetric.CALIBRATION_ECE,
                    profile.maximum_calibration_ece_basis_points,
                ),
            ):
                observed = threshold
                if first:
                    observed = (
                        threshold - minimum_margin_basis_points
                        if metric_id is DevelopmentGateMetric.CALIBRATION_ECE
                        else threshold + minimum_margin_basis_points
                    )
                    first = False
                if metric_id is DevelopmentGateMetric.CALIBRATION_ECE:
                    observations.append(
                        DevelopmentGateObservationV1(
                            task_id=profile.task_id,
                            class_id=class_id,
                            metric_id=metric_id,
                            eligible_count=10_000,
                            calibration_bins=(
                                DevelopmentCalibrationBinV1(
                                    bin_index=min(9, observed // 1_000),
                                    sample_count=10_000,
                                    confidence_sum_basis_points=observed * 10_000,
                                    correct_count=0,
                                ),
                            ),
                        )
                    )
                else:
                    observations.append(
                        DevelopmentGateObservationV1(
                            task_id=profile.task_id,
                            class_id=class_id,
                            metric_id=metric_id,
                            eligible_count=10_000,
                            true_positive_count=observed,
                        )
                    )
    return tuple(observations)


def _receipt(
    plan: TrainingPlanV1,
    request: TrainingAttemptRequestV1,
    *,
    outcome: RunOutcome = RunOutcome.SUCCEEDED,
    failure_code: str | None = None,
    checkpoints: tuple[CheckpointMeasurementV1, ...] | None = None,
) -> TrainerReceiptV1:
    retained = (
        (_checkpoint("checkpoint-1", 1, 0.6), _checkpoint("checkpoint-2", 2, 0.4))
        if checkpoints is None
        else checkpoints
    )
    return TrainerReceiptV1(
        request=_request_identity(request),
        outcome=outcome,
        started_at=request.requested_at,
        completed_at=request.requested_at + timedelta(seconds=2),
        repository=plan.repository,
        environment=plan.environment,
        configuration=request.plan,
        observed_inputs=_expected_inputs(plan),
        observed_parameters=plan.parameters,
        checkpoints=retained,
        resources=TrainingResourceObservationV1(
            status=ResourceObservationStatus.COMPLETE,
            wall_time_milliseconds=2_000,
            peak_resident_bytes=1_024,
            peak_accelerator_bytes=512,
            epochs_completed=2,
            training_samples_processed=16,
            validation_samples_processed=8,
            checkpoints_produced=len(retained),
        ),
        failure_code=failure_code,
    )


class FakeTrainer:
    def __init__(
        self,
        boundary: TrainerBoundaryV1,
        callback: Callable[
            [TrainingPlanV1, TrainingAttemptRequestV1, NetworkDenyGuard],
            TrainerReceiptV1 | TrainerReceiptBundle,
        ],
    ) -> None:
        self._boundary = boundary
        self._callback = callback
        self.calls = 0

    @property
    def boundary(self) -> TrainerBoundaryV1:
        return self._boundary

    def execute(
        self,
        plan: TrainingPlanV1,
        request: TrainingAttemptRequestV1,
        network: NetworkDenyGuard,
    ) -> TrainerReceiptV1 | TrainerReceiptBundle:
        self.calls += 1
        return self._callback(plan, request, network)


def _successful_trainer(plan: TrainingPlanV1) -> FakeTrainer:
    return FakeTrainer(plan.trainer, lambda current, request, _network: _receipt(current, request))


def test_plan_freezing_is_canonical_and_manifest_bound() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture)
    reordered = plan.model_copy(
        update={
            "parameters": tuple(reversed(plan.parameters)),
            "consumed_partitions": tuple(reversed(plan.consumed_partitions)),
        }
    )

    first = freeze_training_plan(plan, fixture.manifests)
    second = freeze_training_plan(TrainingPlanV1.model_validate(reordered), fixture.manifests)

    assert first == second
    assert TrainingPlanV1.from_json(first.payload) == plan
    assert plan.parameters[0].name == "batch-size"


def test_plan_failure_codes_are_closed_and_resume_codes_are_a_subset() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture)

    with pytest.raises(ValidationError, match="approved trainer failure codes"):
        TrainingPlanV1.model_validate(
            {
                **plan.model_dump(mode="python"),
                "trainer_failure_codes": (),
            }
        )
    with pytest.raises(ValidationError, match="string_pattern_mismatch"):
        TrainingPlanV1.model_validate(
            {
                **plan.model_dump(mode="python"),
                "trainer_failure_codes": ("network-access-denied",),
                "resumable_failure_codes": (),
            }
        )


def test_checkpoint_continuation_policy_matches_the_execution_accelerator() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture, checkpoint_continuation=True)
    assert plan.checkpoint_continuation is not None

    with pytest.raises(ValidationError, match="must match the execution environment"):
        TrainingPlanV1.model_validate(
            {
                **plan.model_dump(mode="python"),
                "checkpoint_continuation": plan.checkpoint_continuation.model_copy(
                    update={
                        "accelerator": CheckpointAccelerator.CPU,
                        "accelerator_device_count": 0,
                    }
                ),
            }
        )
    with pytest.raises(ValidationError, match="exactly one accelerator device"):
        CheckpointContinuationPolicyV1(
            container_image=_record("fixture-container-image"),
            accelerator=CheckpointAccelerator.MPS,
            accelerator_device_count=0,
            ema_enabled=True,
            gradient_scaler_enabled=False,
            early_stopping_metric_id="trainer-fitness",
            early_stopping_direction=CheckpointMetricDirection.MINIMIZE,
            early_stopping_patience_epochs=15,
        )


def test_legacy_resume_checkpoint_without_bundle_remains_parseable() -> None:
    checkpoint = ResumeCheckpointV1(
        source_run_id="seed-1",
        source_attempt=1,
        artifact_id="checkpoint-1",
        checkpoint_step=1,
        blob=_blob("legacy-checkpoint"),
        artifact_format="legacy-format",
    )

    assert "bundle" not in checkpoint.model_dump(mode="json")
    assert ResumeCheckpointV1.model_validate(checkpoint.model_dump(mode="python")) == checkpoint
    request = TrainingAttemptRequestV1(
        plan=_record("legacy-plan"),
        run_id="seed-1",
        attempt=2,
        seeds=SeedSet(python=1, numpy=2, framework=3, data_order=4),
        requested_at=_NOW,
        retry_mode=RetryMode.RESUME,
        resume_from=checkpoint,
    )
    payload = request.canonical_bytes()
    assert len(payload) == 560
    assert hashlib.sha256(payload).hexdigest() == (
        "0a78531bfa6dcd008b4e39e28e0c7a667de7e059b0e7f2a69fafd2cd09b95857"
    )
    assert b'"bundle"' not in payload


def test_plan_rejects_dirty_source_tree_and_unbounded_synthetic_smoke() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture)
    with pytest.raises(ValidationError, match="clean and immutable"):
        TrainingPlanV1.model_validate(
            {**plan.model_dump(mode="python"), "repository": _repository(dirty=True)}
        )

    with pytest.raises(ValidationError, match="TRAIN and VALIDATION"):
        TrainingPlanV1.model_validate(
            {
                **plan.model_dump(mode="python"),
                "consumed_partitions": (DatasetPartition.TRAIN,),
            }
        )
    with pytest.raises(ValidationError, match="bounded fixture"):
        TrainingPlanV1.model_validate(
            {
                **plan.model_dump(mode="python"),
                "bounds": plan.bounds.model_copy(update={"max_epochs": 3}),
            }
        )


def test_real_plan_requires_os_network_denial_and_candidate_seed_repetition() -> None:
    fixture = _input_fixture()
    smoke = _plan(fixture, purpose=TrainingPurpose.ADMITTED_MODEL_SMOKE)
    with pytest.raises(ValidationError, match="operating-system network denial"):
        TrainingPlanV1.model_validate(
            {
                **smoke.model_dump(mode="python"),
                "trainer": smoke.trainer.model_copy(
                    update={"network_isolation": NetworkIsolationMode.IN_PROCESS_TEST_GUARD}
                ),
            }
        )
    with pytest.raises(ValidationError, match="bounded Mac/MPS"):
        TrainingPlanV1.model_validate(
            {
                **smoke.model_dump(mode="python"),
                "bounds": smoke.bounds.model_copy(update={"max_epochs": 2}),
            }
        )

    candidate = _plan(fixture, run_count=3, purpose=TrainingPurpose.CANDIDATE_TRAINING)
    assert len(candidate.runs) == 3
    with pytest.raises(ValidationError, match="three distinct seed sets"):
        TrainingPlanV1.model_validate(
            {**candidate.model_dump(mode="python"), "runs": candidate.runs[:2]}
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("direction", CheckpointMetricDirection.MINIMIZE),
        ("tie_breaker", CheckpointTieBreaker.LATEST_STEP),
    ),
)
def test_development_gate_margin_plan_freezes_the_approved_selection_rule(
    field: str,
    value: object,
) -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture,
        run_count=3,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
        metric_id="validation.minimum-gate-margin",
    )
    changed = plan.model_dump(mode="python")
    changed["checkpoint_selection"] = plan.checkpoint_selection.model_copy(update={field: value})

    with pytest.raises(ValidationError, match="MAXIMIZE and EARLIEST_STEP"):
        TrainingPlanV1.model_validate(changed)


def test_plan_rejects_missing_or_inconsistent_manifest_graph() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture)
    without_split = ManifestCollectionV1(
        documents=tuple(item for item in fixture.manifests.documents if item != fixture.split)
    )
    with pytest.raises(TrainingHarnessError, match="split is absent"):
        freeze_training_plan(plan, without_split)

    wrong_conversion = ManifestReference(
        manifest_kind=fixture.conversion.reference.manifest_kind,
        manifest_digest="f" * 64,
    )
    with pytest.raises(TrainingHarnessError, match="exactly match"):
        freeze_training_plan(
            TrainingPlanV1.model_validate(
                {**plan.model_dump(mode="python"), "conversions": (wrong_conversion,)}
            ),
            fixture.manifests,
        )


def test_plan_parser_rejects_future_schema_and_noncanonical_or_forged_artifact() -> None:
    _, plan, artifact, _, _ = _artifact_and_request()
    with pytest.raises(UnsupportedTrainingHarnessVersion):
        TrainingPlanV1.from_json('{"schema_version":2}')
    with pytest.raises(ValueError, match="does not match"):
        TrainingArtifact(payload=artifact.payload + b" ", identity=artifact.identity)
    indented = plan.model_dump_json(indent=2).encode()
    noncanonical = TrainingArtifact(
        payload=indented,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(indented).hexdigest(),
            byte_size=len(indented),
        ),
    )
    with pytest.raises(TrainingHarnessError, match="not canonical"):
        empty_training_ledger(noncanonical)


def test_first_attempt_is_exactly_planned() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    assert request.run_id == plan.runs[0].run_id
    assert request.attempt == 1
    assert request.retry_mode is RetryMode.INITIAL
    assert request.resume_from is None

    with pytest.raises(TrainingHarnessError, match="not present"):
        plan_training_attempt(
            plan=artifact,
            ledger=ledger,
            run_id="not-planned",
            requested_at=_NOW,
        )
    with pytest.raises(TrainingHarnessError, match="first attempt"):
        plan_training_attempt(
            plan=artifact,
            ledger=ledger,
            run_id=plan.runs[0].run_id,
            requested_at=_NOW,
            retry_mode=RetryMode.RESTART,
        )


def test_success_selects_validation_checkpoint_and_builds_manifest() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    trainer = _successful_trainer(plan)

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=trainer,
    )

    assert trainer.calls == 1
    assert result.record.selected_checkpoint_id == "checkpoint-1"
    selected = next(
        item
        for item in result.record.outputs
        if item.artifact_id == result.record.selected_artifact_id
    )
    assert selected.blob == _blob("checkpoint-1-bytes")
    assert result.safe_summary.outcome is RunOutcome.SUCCEEDED
    assert result.safe_summary.resource_observation_status is ResourceObservationStatus.COMPLETE
    assert result.safe_summary.claim_boundary == "bounded-training-observation-only"
    body = result.manifest.body
    assert isinstance(body, TrainingRunManifestBody)
    assert body.run.run_id == request.run_id
    assert body.run.configuration == result.record.request_identity
    assert body.run.configuration != artifact.identity
    assert body.selected_artifact_id == result.record.selected_artifact_id
    assert build_training_run_manifest(plan=artifact, record=result.record) == result.manifest


@pytest.mark.parametrize(
    ("direction", "tie_breaker", "expected"),
    (
        (CheckpointMetricDirection.MINIMIZE, CheckpointTieBreaker.EARLIEST_STEP, "checkpoint-2"),
        (CheckpointMetricDirection.MAXIMIZE, CheckpointTieBreaker.LATEST_STEP, "checkpoint-2"),
    ),
)
def test_checkpoint_direction_and_tie_break_are_deterministic(
    direction: CheckpointMetricDirection,
    tie_breaker: CheckpointTieBreaker,
    expected: str,
) -> None:
    fixture = _input_fixture()
    plan = _plan(fixture, direction=direction, tie_breaker=tie_breaker)
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW,
    )

    def receipt(
        current: TrainingPlanV1, attempt: TrainingAttemptRequestV1, _: NetworkDenyGuard
    ) -> TrainerReceiptV1:
        return _receipt(
            current,
            attempt,
            checkpoints=(
                _checkpoint("checkpoint-1", 1, 0.5),
                _checkpoint(
                    "checkpoint-2",
                    2,
                    0.5 if direction is CheckpointMetricDirection.MAXIMIZE else 0.4,
                ),
            ),
        )

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, receipt),
    )
    assert result.record.selected_checkpoint_id == expected


def test_attempt_replay_is_idempotent_and_does_not_call_trainer() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    first_trainer = _successful_trainer(plan)
    first = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=first_trainer
    )
    replay_trainer = _successful_trainer(plan)
    replay = execute_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        request=request,
        trainer=replay_trainer,
    )

    assert replay.replayed is True
    assert replay_trainer.calls == 0
    assert replay.record == first.record
    assert replay.ledger_artifact == first.ledger_artifact
    assert replay.manifest == first.manifest

    conflicting = request.model_copy(update={"requested_at": _NOW + timedelta(seconds=1)})
    with pytest.raises(TrainingHarnessError, match="different request bytes"):
        execute_training_attempt(
            plan=artifact,
            ledger=first.ledger,
            request=conflicting,
            trainer=replay_trainer,
        )


@pytest.mark.parametrize("outcome", (RunOutcome.FAILED, RunOutcome.ABORTED))
def test_failed_and_aborted_runs_remain_immutable(outcome: RunOutcome) -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    resumable, bundle = _resumable_checkpoint(
        plan,
        request,
        artifact_id="partial-1",
        step=1,
        value=0.7,
    )
    trainer = FakeTrainer(
        plan.trainer,
        lambda current, attempt, _network: TrainerReceiptBundle(
            receipt=_receipt(
                current,
                attempt,
                outcome=outcome,
                failure_code="trainer-interrupted",
                checkpoints=(resumable,),
            ),
            checkpoint_bundles=(bundle,),
        ),
    )
    result = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=trainer
    )

    assert result.record.run.outcome is outcome
    assert result.record.run.failure_code == "trainer-interrupted"
    assert result.record.selected_artifact_id is None
    assert len(result.record.checkpoints) == 1
    assert result.manifest.body.run.outcome is outcome  # type: ignore[union-attr]


def test_trainer_exception_is_safely_recorded_without_exception_text() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def fail(*_args: Any) -> TrainerReceiptV1:
        raise RuntimeError("private path and secret detail")

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, fail),
    )
    assert result.record.run.failure_code == "trainer-exception"
    assert result.record.resources.status is ResourceObservationStatus.UNAVAILABLE
    assert b"private path" not in result.ledger_artifact.payload
    assert b"secret detail" not in result.ledger_artifact.payload


def test_declared_network_attempt_is_denied_and_recorded() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def access(
        _plan: TrainingPlanV1,
        _request: TrainingAttemptRequestV1,
        network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        network.request("download-model")
        raise AssertionError("network guard should have raised")

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, access),
    )
    assert result.record.run.failure_code == "network-access-denied"
    assert result.record.outputs == ()

    guard = NetworkDenyGuard()
    with pytest.raises(NetworkAccessDenied):
        guard.request("telemetry")
    assert guard.attempt_count == 1


def test_trainer_boundary_mismatch_is_recorded_without_execution() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    other = plan.trainer.model_copy(update={"trainer_version": "2.0.0"})
    trainer = FakeTrainer(other, lambda current, attempt, _: _receipt(current, attempt))
    result = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=trainer
    )
    assert trainer.calls == 0
    assert result.record.run.failure_code == "trainer-boundary-mismatch"


@pytest.mark.parametrize(
    ("field", "value", "failure_code"),
    (
        (
            "observed_parameters",
            (TrainingParameterV1(name="epochs", value=99),),
            "unplanned-parameters",
        ),
        ("observed_inputs", (), "invalid-trainer-receipt"),
        ("configuration", _record("wrong-plan"), "configuration-identity-mismatch"),
        ("repository", _repository(dirty=True), "execution-identity-mismatch"),
        ("network_attempt_count", 1, "network-access-denied"),
        ("automatic_download_attempted", True, "network-access-denied"),
    ),
)
def test_receipt_identity_and_network_deviations_fail_closed(
    field: str,
    value: object,
    failure_code: str,
) -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def deviating(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        return _receipt(current, attempt).model_copy(update={field: value})

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, deviating),
    )
    assert result.record.run.outcome is RunOutcome.FAILED
    assert result.record.run.failure_code == failure_code
    assert result.record.outputs == ()


def test_multiple_receipt_deviations_become_one_sanitized_terminal_record() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def multiply_invalid(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        receipt = _receipt(current, attempt)
        return receipt.model_copy(
            update={
                "configuration": _record("wrong-plan"),
                "resources": receipt.resources.model_copy(
                    update={"epochs_completed": current.bounds.max_epochs + 1}
                ),
            }
        )

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, multiply_invalid),
    )

    assert result.record.run.outcome is RunOutcome.FAILED
    assert result.record.run.failure_code == "invalid-trainer-receipt"
    assert result.record.resources.status is ResourceObservationStatus.UNAVAILABLE
    assert result.record.resources.epochs_completed == 0
    assert result.record.checkpoints == ()
    assert result.record.outputs == ()
    assert result.ledger.attempts == (result.record,)
    assert load_training_ledger(plan=artifact, artifact=result.ledger_artifact) == result.ledger


def test_trainer_failure_codes_cannot_spoof_harness_or_leak_unknown_values() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def spoof_harness_code(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        return _receipt(
            current,
            attempt,
            outcome=RunOutcome.FAILED,
            failure_code="trainer-interrupted",
            checkpoints=(),
        ).model_copy(update={"failure_code": "network-access-denied"})

    spoofed = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, spoof_harness_code),
    )
    assert spoofed.record.run.failure_code == "invalid-trainer-receipt"
    assert b"network-access-denied" not in spoofed.ledger_artifact.payload

    unknown_code = "trainer-akialookssecret123"
    unknown = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: _receipt(
                current,
                attempt,
                outcome=RunOutcome.FAILED,
                failure_code=unknown_code,
                checkpoints=(),
            ),
        ),
    )
    assert unknown.record.run.failure_code == "unapproved-trainer-failure-code"
    assert unknown.safe_summary.failure_code == "unapproved-trainer-failure-code"
    assert unknown_code.encode() not in unknown.ledger_artifact.payload

    approved = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: _receipt(
                current,
                attempt,
                outcome=RunOutcome.FAILED,
                failure_code="trainer-bad-labels",
                checkpoints=(),
            ),
        ),
    )
    forged = approved.record.model_copy(
        update={"run": approved.record.run.model_copy(update={"failure_code": "trainer-unknown"})}
    )
    forged_ledger = TrainingRunLedgerV1(
        plan=artifact.identity,
        attempts=(forged,),
    )
    with pytest.raises(TrainingHarnessError, match="unapproved failure code"):
        load_training_ledger(
            plan=artifact,
            artifact=_training_artifact(forged_ledger.canonical_bytes()),
        )
    with pytest.raises(TrainingHarnessError, match="unapproved failure code"):
        summarize_training_plan(plan=artifact, ledger=forged_ledger)
    with pytest.raises(TrainingHarnessError, match="unapproved failure code"):
        build_training_run_manifest(plan=artifact, record=forged)


def test_elapsed_receipt_time_is_bounded_independently_of_reported_counter() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def understated_duration(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        receipt = _receipt(current, attempt)
        return receipt.model_copy(update={"completed_at": receipt.started_at + timedelta(days=1)})

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, understated_duration),
    )
    assert result.record.run.failure_code == "resource-bound-exceeded"
    assert result.record.resources.wall_time_milliseconds == 2_000
    assert result.record.run.completed_at - result.record.run.started_at == timedelta(days=1)
    assert load_training_ledger(plan=artifact, artifact=result.ledger_artifact) == result.ledger

    successful = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=_successful_trainer(plan),
    )
    impossible_run = successful.record.run.model_copy(
        update={"completed_at": successful.record.run.started_at + timedelta(days=1)}
    )
    impossible_record = successful.record.model_copy(update={"run": impossible_run})
    with pytest.raises(TrainingHarnessError, match="resource bounds"):
        summarize_training_plan(
            plan=artifact,
            ledger=TrainingRunLedgerV1(
                plan=artifact.identity,
                attempts=(impossible_record,),
            ),
        )


def test_replay_rejects_a_false_resource_bound_failure_code() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    failed = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: _receipt(
                current,
                attempt,
                outcome=RunOutcome.FAILED,
                failure_code="trainer-bad-labels",
                checkpoints=(),
            ),
        ),
    )
    false_overrun = failed.record.model_copy(
        update={
            "run": failed.record.run.model_copy(update={"failure_code": "resource-bound-exceeded"})
        }
    )
    false_ledger = TrainingRunLedgerV1(
        plan=artifact.identity,
        attempts=(false_overrun,),
    )

    with pytest.raises(TrainingHarnessError, match="without exceeded bounds"):
        load_training_ledger(
            plan=artifact,
            artifact=_training_artifact(false_ledger.canonical_bytes()),
        )
    with pytest.raises(TrainingHarnessError, match="without exceeded bounds"):
        summarize_training_plan(plan=artifact, ledger=false_ledger)
    with pytest.raises(TrainingHarnessError, match="without exceeded bounds"):
        build_training_run_manifest(plan=artifact, record=false_overrun)


@pytest.mark.parametrize(
    ("resource_field", "value"),
    (
        ("wall_time_milliseconds", 30_001),
        ("epochs_completed", 3),
        ("training_samples_processed", 17),
        ("validation_samples_processed", 9),
    ),
)
def test_resource_bound_excess_is_a_failed_attempt(
    resource_field: str,
    value: int,
) -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def excessive(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        receipt = _receipt(current, attempt)
        return receipt.model_copy(
            update={"resources": receipt.resources.model_copy(update={resource_field: value})}
        )

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, excessive),
    )
    assert result.record.run.failure_code == "resource-bound-exceeded"


def test_checkpoint_policy_mismatch_fails_closed() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    wrong_metric = _checkpoint("wrong-metric", 1, 0.5).model_copy(
        update={"metric_id": "development-score"}
    )
    trainer = FakeTrainer(
        plan.trainer,
        lambda current, attempt, _: _receipt(current, attempt, checkpoints=(wrong_metric,)),
    )
    result = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=trainer
    )
    assert result.record.run.failure_code == "checkpoint-policy-mismatch"
    assert result.record.selected_artifact_id is None


def test_manifest_incompatible_artifact_ids_and_output_stages_are_rejected() -> None:
    with pytest.raises(ValidationError, match="string_too_long"):
        _checkpoint("a" * 97, 1, 0.5)

    _, plan, artifact, ledger, request = _artifact_and_request()
    result = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=_successful_trainer(plan)
    )
    exported = ProducedArtifact(
        artifact_id="not-a-training-output",
        stage=ModelArtifactStage.EXPORTED,
        blob=_blob("exported"),
        artifact_format="onnx",
    )
    with pytest.raises(ValidationError, match="incompatible output stage"):
        TrainingAttemptRecordV1.model_validate(
            {
                **result.record.model_dump(mode="python"),
                "outputs": (*result.record.outputs, exported),
            }
        )


def test_success_without_completed_work_is_an_invalid_recorded_receipt() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()

    def empty_work(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        receipt = _receipt(current, attempt)
        return receipt.model_copy(
            update={
                "resources": receipt.resources.model_copy(
                    update={
                        "epochs_completed": 0,
                        "training_samples_processed": 0,
                        "validation_samples_processed": 0,
                    }
                )
            }
        )

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, empty_work),
    )
    assert result.record.run.failure_code == "invalid-trainer-receipt"
    assert result.record.resources.epochs_completed == 0


def test_throwing_boundary_property_becomes_a_failed_attempt() -> None:
    _, _, artifact, ledger, request = _artifact_and_request()

    class ThrowingBoundaryTrainer:
        @property
        def boundary(self) -> TrainerBoundaryV1:
            raise RuntimeError("unsafe adapter detail")

        def execute(
            self,
            _plan: TrainingPlanV1,
            _request: TrainingAttemptRequestV1,
            _network: NetworkDenyGuard,
        ) -> TrainerReceiptV1:
            raise AssertionError("execution must not be reached")

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=ThrowingBoundaryTrainer(),
    )
    assert result.record.run.failure_code == "invalid-trainer-boundary"
    assert b"unsafe adapter detail" not in result.ledger_artifact.payload


def test_resume_must_bind_immediately_prior_approved_checkpoint() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    resumable, bundle = _resumable_checkpoint(
        plan,
        request,
        artifact_id="partial-1",
        step=1,
        value=0.7,
    )
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    outcome=RunOutcome.ABORTED,
                    failure_code="trainer-interrupted",
                    checkpoints=(resumable,),
                ),
                checkpoint_bundles=(bundle,),
            ),
        ),
    )
    assert first.checkpoint_bundle_index_artifact is not None
    checkpoint_index = load_training_checkpoint_bundle_index(first.checkpoint_bundle_index_artifact)
    assert checkpoint_index.checkpoints[0].bundle == bundle.identity
    first_body = first.manifest.body
    assert isinstance(first_body, TrainingRunManifestBody)
    assert first_body.checkpoint_bundle_index == first.checkpoint_bundle_index_artifact.identity
    assert (
        build_training_run_manifest(
            plan=artifact,
            record=first.record,
            ledger=first.ledger,
            checkpoint_bundle_evidence=(bundle,),
        )
        == first.manifest
    )
    retry = plan_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        run_id=request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESUME,
        resume_checkpoint_id="partial-1",
        checkpoint_bundle_evidence=(bundle,),
    )
    assert retry.attempt == 2
    assert retry.resume_from is not None
    assert retry.resume_from.source_attempt == 1
    assert retry.resume_from.bundle == bundle.identity
    resumed, resumed_bundle = _resumable_checkpoint(
        plan,
        retry,
        artifact_id="resumed-2",
        step=2,
        value=0.4,
    )
    second = execute_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        request=retry,
        checkpoint_bundle_evidence=(bundle,),
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    checkpoints=(resumed,),
                ),
                checkpoint_bundles=(resumed_bundle,),
            ),
        ),
    )
    assert second.record.run.outcome is RunOutcome.SUCCEEDED
    assert len(second.ledger.attempts) == 2

    with pytest.raises(TrainingHarnessError, match="successful"):
        plan_training_attempt(
            plan=artifact,
            ledger=second.ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=6),
            retry_mode=RetryMode.RESTART,
            checkpoint_bundle_evidence=(bundle, resumed_bundle),
        )


def test_resume_requires_an_exactly_admitted_complete_checkpoint_bundle() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    resumable, bundle = _resumable_checkpoint(
        plan,
        request,
        artifact_id="partial-1",
        step=1,
        value=0.7,
    )
    receipt = _receipt(
        plan,
        request,
        outcome=RunOutcome.ABORTED,
        failure_code="trainer-interrupted",
        checkpoints=(resumable,),
    )

    missing = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, lambda *_: receipt),
    )
    assert missing.record.run.failure_code == "checkpoint-policy-mismatch"

    admitted = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda *_: TrainerReceiptBundle(
                receipt=receipt,
                checkpoint_bundles=(bundle,),
            ),
        ),
    )
    bare_checkpoint = admitted.record.checkpoints[0].model_copy(update={"resume_bundle": None})
    reconstructed = admitted.ledger.model_copy(
        update={
            "attempts": (admitted.record.model_copy(update={"checkpoints": (bare_checkpoint,)}),)
        }
    )
    with pytest.raises(TrainingHarnessError, match="lacks a complete checkpoint bundle"):
        plan_training_attempt(
            plan=artifact,
            ledger=reconstructed,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESTART,
        )
    invented_checkpoint = admitted.record.checkpoints[0].model_copy(
        update={"resume_bundle": _record("bundle-that-does-not-exist")}
    )
    invented_ledger = admitted.ledger.model_copy(
        update={
            "attempts": (
                admitted.record.model_copy(update={"checkpoints": (invented_checkpoint,)}),
            )
        }
    )
    with pytest.raises(
        TrainingHarnessError,
        match="checkpoint bundle evidence is absent or mismatched",
    ):
        plan_training_attempt(
            plan=artifact,
            ledger=invented_ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESUME,
            resume_checkpoint_id="partial-1",
            checkpoint_bundle_evidence=(bundle,),
        )
    with pytest.raises(
        TrainingHarnessError,
        match="checkpoint bundle evidence does not exactly match its references",
    ):
        plan_training_attempt(
            plan=artifact,
            ledger=admitted.ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESTART,
        )
    retry = plan_training_attempt(
        plan=artifact,
        ledger=admitted.ledger,
        run_id=request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESUME,
        resume_checkpoint_id="partial-1",
        checkpoint_bundle_evidence=(bundle,),
    )
    assert retry.resume_from is not None
    assert retry.resume_from.bundle == bundle.identity

    plain_receipt = _receipt(
        plan,
        request,
        outcome=RunOutcome.ABORTED,
        failure_code="trainer-interrupted",
        checkpoints=(_checkpoint("plain-partial", 1, 0.7),),
    )
    plain = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(plan.trainer, lambda *_: plain_receipt),
    )
    assert plain.record.run.failure_code == "checkpoint-policy-mismatch"
    assert plain.record.checkpoints == ()
    with pytest.raises(TrainingHarnessError, match="not approved"):
        plan_training_attempt(
            plan=artifact,
            ledger=plain.ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESUME,
            resume_checkpoint_id="plain-partial",
        )


def test_resume_cannot_be_invented_for_a_plan_without_continuation_policy() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    checkpoint = _checkpoint("historical-checkpoint", 1, 0.7)
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: _receipt(
                current,
                attempt,
                outcome=RunOutcome.FAILED,
                failure_code="trainer-bad-labels",
                checkpoints=(checkpoint,),
            ),
        ),
    )
    resumable_record = first.record.model_copy(
        update={"run": first.record.run.model_copy(update={"failure_code": "trainer-interrupted"})}
    )
    resumable_ledger = first.ledger.model_copy(update={"attempts": (resumable_record,)})

    with pytest.raises(TrainingHarnessError, match="requires a frozen continuation policy"):
        plan_training_attempt(
            plan=artifact,
            ledger=resumable_ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESUME,
            resume_checkpoint_id=checkpoint.artifact_id,
        )

    invented_checkpoint = checkpoint.model_copy(
        update={"resume_bundle": _record("nonexistent-bundle")}
    )
    invented_record = resumable_record.model_copy(update={"checkpoints": (invented_checkpoint,)})
    invented_ledger = first.ledger.model_copy(update={"attempts": (invented_record,)})
    with pytest.raises(TrainingHarnessError, match="without a continuation policy"):
        plan_training_attempt(
            plan=artifact,
            ledger=invented_ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESUME,
            resume_checkpoint_id=checkpoint.artifact_id,
        )


def test_checkpoint_bundle_admission_binds_frozen_continuation_policy() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    resumable, bundle_artifact = _resumable_checkpoint(
        plan,
        request,
        artifact_id="partial-1",
        step=1,
        value=0.7,
    )
    bundle = load_training_checkpoint_bundle(bundle_artifact)
    altered_artifact = freeze_training_checkpoint_bundle(
        bundle.model_copy(update={"container_image": _record("other-container")})
    )
    altered_checkpoint = resumable.model_copy(update={"resume_bundle": altered_artifact.identity})
    receipt = _receipt(
        plan,
        request,
        outcome=RunOutcome.ABORTED,
        failure_code="trainer-interrupted",
        checkpoints=(altered_checkpoint,),
    )

    mismatched = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda *_: TrainerReceiptBundle(
                receipt=receipt,
                checkpoint_bundles=(altered_artifact,),
            ),
        ),
    )
    assert mismatched.record.run.failure_code == "checkpoint-policy-mismatch"

    for early_stopping in (
        bundle.early_stopping.model_copy(update={"metric_id": "other-fitness"}),
        bundle.early_stopping.model_copy(update={"direction": "MAXIMIZE"}),
        bundle.early_stopping.model_copy(update={"patience_epochs": 16}),
    ):
        drifted_artifact = freeze_training_checkpoint_bundle(
            bundle.model_copy(update={"early_stopping": early_stopping})
        )
        drifted_checkpoint = resumable.model_copy(
            update={"resume_bundle": drifted_artifact.identity}
        )
        drifted = execute_training_attempt(
            plan=artifact,
            ledger=ledger,
            request=request,
            trainer=FakeTrainer(
                plan.trainer,
                lambda *_, drifted_checkpoint=drifted_checkpoint, drifted_artifact=drifted_artifact: (
                    TrainerReceiptBundle(
                        receipt=_receipt(
                            plan,
                            request,
                            outcome=RunOutcome.ABORTED,
                            failure_code="trainer-interrupted",
                            checkpoints=(drifted_checkpoint,),
                        ),
                        checkpoint_bundles=(drifted_artifact,),
                    )
                ),
            ),
        )
        assert drifted.record.run.failure_code == "checkpoint-policy-mismatch"

    oversized = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda *_: TrainerReceiptBundle(
                receipt=receipt,
                checkpoint_bundles=(altered_artifact,) * 256,
            ),
        ),
    )
    assert oversized.record.run.failure_code == "invalid-trainer-receipt"


def test_remote_admission_bounds_metric_evidence_sidecars_before_parsing() -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture,
        run_count=3,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
    )
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW,
    )
    receipt = _receipt(plan, request)
    malformed = _training_artifact(b"{}")

    result = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=freeze_trainer_receipt(receipt),
        metric_evidence=(malformed,) * 256,
    )

    assert result.record.run.failure_code == "invalid-trainer-receipt"


def test_resumable_failure_requires_at_least_one_complete_checkpoint() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda *_: _receipt(
                plan,
                request,
                outcome=RunOutcome.ABORTED,
                failure_code="trainer-interrupted",
                checkpoints=(),
            ),
        ),
    )

    assert result.record.run.failure_code == "checkpoint-policy-mismatch"
    assert result.record.checkpoints == ()


def test_nonresumable_failure_may_restart_but_cannot_resume() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _: _receipt(
                current,
                attempt,
                outcome=RunOutcome.FAILED,
                failure_code="trainer-bad-labels",
                checkpoints=(),
            ),
        ),
    )
    with pytest.raises(TrainingHarnessError, match="not approved"):
        plan_training_attempt(
            plan=artifact,
            ledger=first.ledger,
            run_id=request.run_id,
            requested_at=_NOW + timedelta(seconds=3),
            retry_mode=RetryMode.RESUME,
            resume_checkpoint_id="missing",
        )
    restart = plan_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        run_id=request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESTART,
    )
    assert restart.attempt == 2
    assert restart.resume_from is None


def test_ledger_rejects_attempt_gaps_and_post_success_retry() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    first = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=_successful_trainer(plan)
    )
    bad_request = request.model_copy(
        update={
            "attempt": 3,
            "retry_mode": RetryMode.RESTART,
            "requested_at": _NOW + timedelta(seconds=3),
        }
    )
    bad_record = first.record.model_copy(
        update={
            "request": bad_request,
            "request_identity": _request_identity(bad_request),
            "run": first.record.run.model_copy(
                update={
                    "attempt": 3,
                    "outcome": RunOutcome.FAILED,
                    "started_at": _NOW + timedelta(seconds=3),
                    "completed_at": _NOW + timedelta(seconds=4),
                    "failure_code": "forced",
                    "configuration": _request_identity(bad_request),
                }
            ),
            "outputs": (),
            "checkpoints": (),
            "selected_checkpoint_id": None,
            "selected_artifact_id": None,
        }
    )
    with pytest.raises(ValidationError, match="contiguous"):
        TrainingRunLedgerV1(plan=artifact.identity, attempts=(first.record, bad_record))


def test_plan_summary_cannot_hide_missing_or_failed_seed_runs() -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture, run_count=3, purpose=TrainingPurpose.CANDIDATE_TRAINING, maximum_attempts=1
    )
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)

    for index, planned in enumerate(plan.runs):
        request = plan_training_attempt(
            plan=artifact,
            ledger=ledger,
            run_id=planned.run_id,
            requested_at=_NOW + timedelta(seconds=index * 3),
        )
        if index < 2:
            trainer = _successful_trainer(plan)
        else:
            trainer = FakeTrainer(
                plan.trainer,
                lambda current, attempt, _: _receipt(
                    current,
                    attempt,
                    outcome=RunOutcome.FAILED,
                    failure_code="trainer-failed-seed",
                    checkpoints=(),
                ),
            )
        ledger = execute_training_attempt(
            plan=artifact,
            ledger=ledger,
            request=request,
            trainer=trainer,
        ).ledger
        if index == 0:
            partial = summarize_training_plan(plan=artifact, ledger=ledger)
            assert partial.report.outcome is TrainingPlanOutcome.INCOMPLETE
            assert partial.report.planned_run_count == 3
            assert partial.report.successful_run_count == 1

    complete = summarize_training_plan(plan=artifact, ledger=ledger)
    assert complete.report.outcome is TrainingPlanOutcome.COMPLETE_WITH_FAILURE
    assert complete.report.attempted_run_count == 3
    assert complete.report.successful_run_count == 2
    assert complete.report.failed_or_aborted_run_count == 1
    assert len(complete.report.runs) == 3


@pytest.mark.parametrize(
    "tamper",
    ("checkpoint-selection", "repository", "partial-resources", "excessive-resources"),
)
def test_plan_aware_validation_rejects_reconstructed_successes(tamper: str) -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=_successful_trainer(plan),
    )
    data = result.record.model_dump(mode="python")
    if tamper == "checkpoint-selection":
        data["selected_checkpoint_id"] = "checkpoint-2"
        data["outputs"] = tuple(
            item.model_copy(
                update={
                    "blob": _blob("checkpoint-2-bytes"),
                    "artifact_format": "fixture",
                }
            )
            if item.stage is ModelArtifactStage.TRAINED
            else item
            for item in result.record.outputs
        )
    elif tamper == "repository":
        data["run"] = result.record.run.model_copy(
            update={"repository": _repository().model_copy(update={"commit_sha": "b" * 40})}
        )
    elif tamper == "partial-resources":
        data["resources"] = result.record.resources.model_copy(
            update={"status": ResourceObservationStatus.PARTIAL}
        )
    else:
        data["resources"] = result.record.resources.model_copy(
            update={"epochs_completed": plan.bounds.max_epochs + 1}
        )
    reconstructed = TrainingAttemptRecordV1.model_validate(data)
    reconstructed_ledger = TrainingRunLedgerV1(plan=artifact.identity, attempts=(reconstructed,))

    with pytest.raises(TrainingHarnessError):
        summarize_training_plan(plan=artifact, ledger=reconstructed_ledger)
    with pytest.raises(TrainingHarnessError):
        build_training_run_manifest(plan=artifact, record=reconstructed)


def test_ledger_and_report_reload_require_exact_canonical_replay() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    result = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=_successful_trainer(plan)
    )
    loaded = load_training_ledger(plan=artifact, artifact=result.ledger_artifact)
    assert loaded == result.ledger

    report = summarize_training_plan(plan=artifact, ledger=loaded)
    assert report.report.ledger == result.ledger_artifact.identity
    assert (
        load_training_plan_report(
            plan=artifact,
            ledger_artifact=result.ledger_artifact,
            report_artifact=report.report_artifact,
        )
        == report.report
    )

    indented = result.ledger.model_dump_json(indent=2).encode()
    with pytest.raises(TrainingHarnessError, match="not canonical"):
        load_training_ledger(plan=artifact, artifact=_training_artifact(indented))

    duplicated_key = result.ledger_artifact.payload.replace(
        b'{"attempts":', b'{"schema_version":1,"attempts":', 1
    )
    with pytest.raises(TrainingHarnessError, match="invalid"):
        load_training_ledger(plan=artifact, artifact=_training_artifact(duplicated_key))

    empty_ledger = empty_training_ledger(artifact)
    empty_artifact = _training_artifact(empty_ledger.canonical_bytes())
    with pytest.raises(TrainingHarnessError, match="exact ledger"):
        load_training_plan_report(
            plan=artifact,
            ledger_artifact=empty_artifact,
            report_artifact=report.report_artifact,
        )


def test_serialized_failed_attempt_can_reload_and_resume_idempotently() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    resumable, bundle = _resumable_checkpoint(
        plan,
        request,
        artifact_id="partial-1",
        step=1,
        value=0.7,
    )
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    outcome=RunOutcome.ABORTED,
                    failure_code="trainer-interrupted",
                    checkpoints=(resumable,),
                ),
                checkpoint_bundles=(bundle,),
            ),
        ),
    )
    reloaded = load_training_ledger(
        plan=artifact,
        artifact=first.ledger_artifact,
        checkpoint_bundle_evidence=(bundle,),
    )
    retry = plan_training_attempt(
        plan=artifact,
        ledger=reloaded,
        run_id=request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESUME,
        resume_checkpoint_id="partial-1",
        checkpoint_bundle_evidence=(bundle,),
    )
    second = execute_training_attempt(
        plan=artifact,
        ledger=reloaded,
        request=retry,
        checkpoint_bundle_evidence=(bundle,),
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _: _receipt(
                current,
                attempt,
                checkpoints=(_checkpoint("resumed-2", 2, 0.4),),
            ),
        ),
    )
    with pytest.raises(TrainingHarnessError, match="exact training ledger"):
        build_training_run_manifest(plan=artifact, record=second.record)
    replay_trainer = _successful_trainer(plan)
    replay = execute_training_attempt(
        plan=artifact,
        ledger=load_training_ledger(
            plan=artifact,
            artifact=second.ledger_artifact,
            checkpoint_bundle_evidence=(bundle,),
        ),
        request=retry,
        trainer=replay_trainer,
        checkpoint_bundle_evidence=(bundle,),
    )
    assert second.record.run.configuration == _request_identity(retry)
    assert replay.replayed is True
    assert replay_trainer.calls == 0


def test_remote_receipt_admission_matches_local_and_rejects_conflicting_replay() -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture,
        run_count=3,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
    )
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW,
    )
    receipt = _receipt(plan, request)
    frozen = freeze_trainer_receipt(receipt)

    remote = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=frozen,
    )
    local = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=_successful_trainer(plan),
    )

    assert remote.record == local.record
    assert remote.ledger == local.ledger
    assert remote.manifest == local.manifest
    assert remote.ledger_artifact == local.ledger_artifact
    replay = admit_training_receipt(
        plan=artifact,
        ledger=remote.ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=frozen,
    )
    assert replay.replayed is True

    conflicting = receipt.model_copy(
        update={"completed_at": receipt.completed_at + timedelta(seconds=1)}
    )
    with pytest.raises(TrainingHarnessError, match="different receipt bytes"):
        admit_training_receipt(
            plan=artifact,
            ledger=remote.ledger,
            request=request,
            trainer_boundary=plan.trainer,
            receipt=freeze_trainer_receipt(conflicting),
        )


def test_remote_receipt_requires_operating_system_network_isolation() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    result = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=freeze_trainer_receipt(_receipt(plan, request)),
    )

    assert result.record.run.failure_code == "invalid-trainer-boundary"


def test_remote_receipt_admission_records_noncanonical_input_without_provider_fields() -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture,
        run_count=3,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
    )
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW,
    )
    receipt = _receipt(plan, request)
    indented = receipt.model_dump_json(indent=2).encode()
    result = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=_training_artifact(indented),
    )

    assert result.record.run.failure_code == "invalid-trainer-receipt"
    assert b"sagemaker" not in result.ledger_artifact.payload.lower()
    assert b"aws" not in result.ledger_artifact.payload.lower()

    frozen = freeze_trainer_receipt(receipt)
    duplicate_key = frozen.payload.replace(
        b'{"automatic_download_attempted":false,',
        b'{"schema_version":1,"automatic_download_attempted":false,',
        1,
    )
    future_version = frozen.payload.replace(
        b'"schema_version":1',
        b'"schema_version":2',
        1,
    )
    for payload in (duplicate_key, future_version):
        rejected = admit_training_receipt(
            plan=artifact,
            ledger=ledger,
            request=request,
            trainer_boundary=plan.trainer,
            receipt=_training_artifact(payload),
        )
        assert rejected.record.run.failure_code == "invalid-trainer-receipt"


def test_development_gate_margin_is_complete_signed_and_exactly_admitted() -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture,
        run_count=3,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
        metric_id="validation.minimum-gate-margin",
        direction=CheckpointMetricDirection.MAXIMIZE,
    )
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW,
    )
    checkpoint_blob = _blob("gate-margin-checkpoint")
    evidence = build_development_validation_gate_margin(
        validation_membership=_record("validation-membership"),
        checkpoint=checkpoint_blob,
        checkpoint_step=1,
        predictions=_record("checkpoint-predictions"),
        observations=_gate_observations(minimum_margin_basis_points=-100),
    )
    checkpoint = CheckpointMeasurementV1(
        artifact_id="gate-margin-checkpoint",
        checkpoint_step=1,
        blob=checkpoint_blob,
        artifact_format="fixture",
        metric_id="validation.minimum-gate-margin",
        metric_value=-0.01,
        metric_evidence=evidence.artifact.identity,
    )
    receipt = _receipt(plan, request, checkpoints=(checkpoint,))

    assert len(evidence.measurement.cells) == 36
    assert evidence.measurement.partial_label_policy_sha256 == (
        "0f6514cb9ac02829d9d0e74975f8c4ab23dffdcb22fcc7816aa1269a2c7af8d2"
    )
    assert evidence.measurement.minimum_gate_margin_basis_points == -100
    assert _gate_observations(minimum_margin_basis_points=-100)[0].observed_basis_points == 8_900
    result = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=freeze_trainer_receipt(receipt),
        metric_evidence=(evidence.artifact,),
    )
    assert result.record.run.outcome is RunOutcome.SUCCEEDED
    local = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda _plan, _request, _network: TrainerReceiptBundle(
                receipt=receipt,
                metric_evidence=(evidence.artifact,),
            ),
        ),
    )
    assert local.record == result.record
    assert local.ledger == result.ledger

    missing = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=freeze_trainer_receipt(receipt),
    )
    assert missing.record.run.failure_code == "checkpoint-policy-mismatch"

    wrong_membership = build_development_validation_gate_margin(
        validation_membership=_record("other-validation-membership"),
        checkpoint=checkpoint_blob,
        checkpoint_step=1,
        predictions=_record("checkpoint-predictions"),
        observations=_gate_observations(minimum_margin_basis_points=-100),
    )
    wrong_checkpoint = checkpoint.model_copy(
        update={"metric_evidence": wrong_membership.artifact.identity}
    )
    wrong_receipt = _receipt(plan, request, checkpoints=(wrong_checkpoint,))
    swapped = admit_training_receipt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer_boundary=plan.trainer,
        receipt=freeze_trainer_receipt(wrong_receipt),
        metric_evidence=(wrong_membership.artifact,),
    )
    assert swapped.record.run.failure_code == "checkpoint-policy-mismatch"

    changed = evidence.measurement.model_dump(mode="python")
    cells = list(changed["cells"])
    margin_delta = -1 if cells[0]["direction"] is CheckpointMetricDirection.MINIMIZE else 1
    cells[0] = {
        **cells[0],
        "threshold_basis_points": cells[0]["threshold_basis_points"] - 1,
        "margin_basis_points": cells[0]["margin_basis_points"] + margin_delta,
    }
    changed["cells"] = tuple(cells)
    changed["minimum_gate_margin_basis_points"] = min(item["margin_basis_points"] for item in cells)
    with pytest.raises(ValidationError, match="frozen primary gates"):
        type(evidence.measurement).model_validate(changed)

    fabricated = evidence.measurement.model_dump(mode="python")
    fabricated_cells = list(fabricated["cells"])
    fabricated_margin_delta = (
        -1 if fabricated_cells[0]["direction"] is CheckpointMetricDirection.MINIMIZE else 1
    )
    fabricated_cells[0] = {
        **fabricated_cells[0],
        "observed_basis_points": fabricated_cells[0]["observed_basis_points"] + 1,
        "margin_basis_points": (
            fabricated_cells[0]["margin_basis_points"] + fabricated_margin_delta
        ),
    }
    fabricated["cells"] = tuple(fabricated_cells)
    fabricated["minimum_gate_margin_basis_points"] = min(
        item["margin_basis_points"] for item in fabricated_cells
    )
    with pytest.raises(ValidationError, match="detailed observations"):
        type(evidence.measurement).model_validate(fabricated)


def test_calibration_evidence_enforces_the_frozen_ten_bin_scheme() -> None:
    with pytest.raises(ValidationError, match="outside its declared bin"):
        DevelopmentCalibrationBinV1(
            bin_index=0,
            sample_count=1,
            confidence_sum_basis_points=1_000,
            correct_count=0,
        )

    repeated = DevelopmentCalibrationBinV1(
        bin_index=1,
        sample_count=1,
        confidence_sum_basis_points=1_000,
        correct_count=0,
    )
    with pytest.raises(ValidationError, match="indices must be unique"):
        DevelopmentGateObservationV1(
            task_id=WarehouseModelTask.PEOPLE,
            class_id=CanonicalClass.PERSON,
            metric_id=DevelopmentGateMetric.CALIBRATION_ECE,
            eligible_count=2,
            calibration_bins=(repeated, repeated),
        )


def test_successful_retry_selects_best_checkpoint_across_the_run_lineage() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request(checkpoint_continuation=True)
    prior_best, prior_bundle = _resumable_checkpoint(
        plan,
        request,
        artifact_id="prior-best",
        step=1,
        value=0.9,
    )
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    outcome=RunOutcome.ABORTED,
                    failure_code="trainer-interrupted",
                    checkpoints=(prior_best,),
                ),
                checkpoint_bundles=(prior_bundle,),
            ),
        ),
    )
    retry = plan_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        run_id=request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESTART,
        checkpoint_bundle_evidence=(prior_bundle,),
    )
    current_lower, current_bundle = _resumable_checkpoint(
        plan,
        retry,
        artifact_id="current-lower",
        step=1,
        value=0.8,
    )
    second = execute_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        request=retry,
        checkpoint_bundle_evidence=(prior_bundle,),
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    checkpoints=(current_lower,),
                ),
                checkpoint_bundles=(current_bundle,),
            ),
        ),
    )

    assert second.record.selected_checkpoint_id == "prior-best"
    assert second.record.selected_checkpoint_source_attempt == 1
    selected = next(
        item
        for item in second.record.outputs
        if item.artifact_id == second.record.selected_artifact_id
    )
    assert selected.blob == prior_best.blob
    with pytest.raises(TrainingHarnessError, match="requires the exact training ledger"):
        build_training_run_manifest(plan=artifact, record=second.record)
    assert (
        build_training_run_manifest(
            plan=artifact,
            record=second.record,
            ledger=second.ledger,
            checkpoint_bundle_evidence=(prior_bundle, current_bundle),
        )
        == second.manifest
    )
    body = second.manifest.body
    assert isinstance(body, TrainingRunManifestBody)
    assert body.selected_checkpoint_lineage is not None
    assert second.checkpoint_lineage_artifact is not None
    assert (
        body.selected_checkpoint_lineage.lineage_ledger
        == second.checkpoint_lineage_artifact.identity
    )
    assert body.selected_checkpoint_lineage.source_attempt == 1


def test_checkpoint_lineage_manifest_is_stable_after_another_run_is_appended() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture, run_count=2, checkpoint_continuation=True)
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    first_request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW,
    )
    prior_best, prior_bundle = _resumable_checkpoint(
        plan,
        first_request,
        artifact_id="prior-best",
        step=1,
        value=0.9,
    )
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=first_request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    outcome=RunOutcome.ABORTED,
                    failure_code="trainer-interrupted",
                    checkpoints=(prior_best,),
                ),
                checkpoint_bundles=(prior_bundle,),
            ),
        ),
    )
    retry_request = plan_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        run_id=first_request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESTART,
        checkpoint_bundle_evidence=(prior_bundle,),
    )
    current_lower, current_bundle = _resumable_checkpoint(
        plan,
        retry_request,
        artifact_id="current-lower",
        step=1,
        value=0.8,
    )
    succeeded = execute_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        request=retry_request,
        checkpoint_bundle_evidence=(prior_bundle,),
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    checkpoints=(current_lower,),
                ),
                checkpoint_bundles=(current_bundle,),
            ),
        ),
    )
    next_request = plan_training_attempt(
        plan=artifact,
        ledger=succeeded.ledger,
        run_id=plan.runs[1].run_id,
        requested_at=_NOW + timedelta(seconds=6),
        checkpoint_bundle_evidence=(prior_bundle, current_bundle),
    )
    later_checkpoint, later_bundle = _resumable_checkpoint(
        plan,
        next_request,
        artifact_id="later-checkpoint",
        step=1,
        value=0.6,
    )
    later = execute_training_attempt(
        plan=artifact,
        ledger=succeeded.ledger,
        request=next_request,
        checkpoint_bundle_evidence=(prior_bundle, current_bundle),
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: TrainerReceiptBundle(
                receipt=_receipt(
                    current,
                    attempt,
                    checkpoints=(later_checkpoint,),
                ),
                checkpoint_bundles=(later_bundle,),
            ),
        ),
    )

    rebuilt = build_training_run_manifest(
        plan=artifact,
        record=succeeded.record,
        ledger=later.ledger,
        checkpoint_bundle_evidence=(prior_bundle, current_bundle, later_bundle),
    )
    replayed = execute_training_attempt(
        plan=artifact,
        ledger=later.ledger,
        request=retry_request,
        trainer=_successful_trainer(plan),
        checkpoint_bundle_evidence=(prior_bundle, current_bundle, later_bundle),
    )

    assert rebuilt == succeeded.manifest
    assert replayed.manifest == succeeded.manifest
    assert replayed.checkpoint_lineage_artifact == succeeded.checkpoint_lineage_artifact
    assert replayed.ledger_artifact != succeeded.ledger_artifact


def test_nonresumable_checkpoint_is_ineligible_and_ids_may_repeat_on_restart() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    first_checkpoint = _checkpoint("reused-checkpoint", 1, 0.99).model_copy(
        update={"blob": _blob("bad-label-checkpoint")}
    )
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: _receipt(
                current,
                attempt,
                outcome=RunOutcome.FAILED,
                failure_code="trainer-bad-labels",
                checkpoints=(first_checkpoint,),
            ),
        ),
    )
    retry = plan_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        run_id=request.run_id,
        requested_at=_NOW + timedelta(seconds=3),
        retry_mode=RetryMode.RESTART,
    )
    current_checkpoint = _checkpoint("reused-checkpoint", 1, 0.8).model_copy(
        update={"blob": _blob("clean-restart-checkpoint")}
    )
    second = execute_training_attempt(
        plan=artifact,
        ledger=first.ledger,
        request=retry,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _network: _receipt(
                current,
                attempt,
                checkpoints=(current_checkpoint,),
            ),
        ),
    )

    assert second.record.run.outcome is RunOutcome.SUCCEEDED
    assert second.record.selected_checkpoint_id == "reused-checkpoint"
    assert second.record.selected_checkpoint_source_attempt is None
    selected = next(
        item
        for item in second.record.outputs
        if item.artifact_id == second.record.selected_artifact_id
    )
    assert selected.blob == _blob("clean-restart-checkpoint")


def test_twelve_attempts_are_allowed_and_the_thirteenth_is_rejected() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture, maximum_attempts=12)
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)

    for attempt_number in range(1, 13):
        request = plan_training_attempt(
            plan=artifact,
            ledger=ledger,
            run_id=plan.runs[0].run_id,
            requested_at=_NOW + timedelta(seconds=(attempt_number - 1) * 3),
            retry_mode=(RetryMode.INITIAL if attempt_number == 1 else RetryMode.RESTART),
        )
        ledger = execute_training_attempt(
            plan=artifact,
            ledger=ledger,
            request=request,
            trainer=FakeTrainer(
                plan.trainer,
                lambda current, current_request, _network: _receipt(
                    current,
                    current_request,
                    outcome=RunOutcome.FAILED,
                    failure_code="trainer-bad-labels",
                    checkpoints=(),
                ),
            ),
        ).ledger

    assert len(ledger.attempts) == 12
    with pytest.raises(TrainingHarnessError, match="exhausted its attempt limit"):
        plan_training_attempt(
            plan=artifact,
            ledger=ledger,
            run_id=plan.runs[0].run_id,
            requested_at=_NOW + timedelta(seconds=36),
            retry_mode=RetryMode.RESTART,
        )


def test_every_versioned_training_schema_rejects_boolean_version() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    receipt = _receipt(plan, request)
    result = execute_training_attempt(
        plan=artifact, ledger=ledger, request=request, trainer=_successful_trainer(plan)
    )
    report = summarize_training_plan(plan=artifact, ledger=result.ledger).report
    versioned = (
        plan,
        request,
        receipt,
        result.record,
        result.ledger,
        result.safe_summary,
        report,
        mac_mps_smoke_definition(),
    )
    for value in versioned:
        data = value.model_dump(mode="python")
        data["schema_version"] = True
        with pytest.raises(ValidationError, match="integer 1"):
            type(value).model_validate(data)


def test_checkpoint_and_ledger_size_limits_fail_before_training() -> None:
    fixture = _input_fixture()
    plan = _plan(fixture)
    with pytest.raises(ValidationError):
        TrainingRunBoundsV1(
            **{
                **plan.bounds.model_dump(mode="python"),
                "max_checkpoints": 256,
            }
        )
    with pytest.raises(ValidationError):
        TrainingPlanV1.model_validate(
            {
                **plan.model_dump(mode="python"),
                "maximum_attempts_per_run": 13,
            }
        )

    maximal_environment = _environment().model_copy(
        update={
            "python_version": "💾" * 256,
            "framework_version": "💾" * 256,
            "dependency_locks": tuple(
                DependencyLockIdentity(
                    lock_id=f"lock-{index}",
                    blob=BlobIdentity(
                        sha256=_digest(f"lock-{index}"),
                        byte_size=(2**53) - 1,
                        media_type="💾" * 256,
                    ),
                )
                for index in range(8)
            ),
        }
    )
    too_large = _plan(
        fixture,
        run_count=32,
        maximum_attempts=1,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
    )
    with pytest.raises(ValidationError, match="ledger size limit"):
        TrainingPlanV1.model_validate(
            {
                **too_large.model_dump(mode="python"),
                "environment": maximal_environment,
                "maximum_attempts_per_run": 12,
                "bounds": too_large.bounds.model_copy(
                    update={"max_epochs": 7, "max_checkpoints": 7}
                ),
            }
        )

    bounded_candidate = _plan(
        fixture,
        run_count=3,
        maximum_attempts=12,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
    )
    bounded_candidate = TrainingPlanV1.model_validate(
        {
            **bounded_candidate.model_dump(mode="python"),
            "bounds": bounded_candidate.bounds.model_copy(
                update={"max_epochs": 80, "max_checkpoints": 80}
            ),
        }
    )
    assert bounded_candidate.maximum_attempts_per_run == 12

    ledger_payload = b"l" * (MAX_TRAINING_ARTIFACT_BYTES + 1)
    ledger_artifact = TrainingLedgerArtifact(
        payload=ledger_payload,
        identity=CanonicalRecordIdentity(
            sha256=hashlib.sha256(ledger_payload).hexdigest(),
            byte_size=len(ledger_payload),
        ),
    )
    assert ledger_artifact.identity.byte_size < MAX_TRAINING_LEDGER_BYTES
    with pytest.raises(ValueError, match="invalid byte size"):
        TrainingArtifact(payload=ledger_payload, identity=ledger_artifact.identity)
    oversized_ledger = b"l" * (MAX_TRAINING_LEDGER_BYTES + 1)
    with pytest.raises(ValueError, match="invalid byte size"):
        TrainingLedgerArtifact(
            payload=oversized_ledger,
            identity=CanonicalRecordIdentity(
                sha256=hashlib.sha256(oversized_ledger).hexdigest(),
                byte_size=len(oversized_ledger),
            ),
        )

    candidate = _plan(
        fixture,
        run_count=3,
        maximum_attempts=1,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
    )
    candidate = TrainingPlanV1.model_validate(
        {
            **candidate.model_dump(mode="python"),
            "environment": maximal_environment,
            "bounds": candidate.bounds.model_copy(update={"max_epochs": 73, "max_checkpoints": 73}),
            "checkpoint_selection": candidate.checkpoint_selection.model_copy(
                update={"metric_id": "m" * 128}
            ),
        }
    )
    candidate_artifact = freeze_training_plan(candidate, fixture.manifests)
    candidate_ledger = empty_training_ledger(candidate_artifact)
    checkpoints = tuple(
        CheckpointMeasurementV1(
            artifact_id=f"c{step:03d}" + "a" * 92,
            checkpoint_step=step,
            blob=BlobIdentity(
                sha256=_digest(f"checkpoint-{step}"),
                byte_size=(2**53) - 1,
                media_type="💾" * 256,
            ),
            artifact_format="f" * 128,
            metric_id="m" * 128,
            metric_value=float(step),
        )
        for step in range(1, 74)
    )

    def maximum_receipt(
        current: TrainingPlanV1,
        attempt: TrainingAttemptRequestV1,
        _network: NetworkDenyGuard,
    ) -> TrainerReceiptV1:
        receipt = _receipt(current, attempt, checkpoints=checkpoints)
        return receipt.model_copy(
            update={
                "resources": receipt.resources.model_copy(
                    update={
                        "epochs_completed": 73,
                        "checkpoints_produced": 73,
                    }
                )
            }
        )

    for planned in candidate.runs:
        candidate_request = plan_training_attempt(
            plan=candidate_artifact,
            ledger=candidate_ledger,
            run_id=planned.run_id,
            requested_at=_NOW,
        )
        maximum = execute_training_attempt(
            plan=candidate_artifact,
            ledger=candidate_ledger,
            request=candidate_request,
            trainer=FakeTrainer(candidate.trainer, maximum_receipt),
        )
        assert maximum.record.run.outcome is RunOutcome.SUCCEEDED
        assert len(maximum.manifest.body.outputs) == 74  # type: ignore[union-attr]
        candidate_ledger = maximum.ledger
    assert len(candidate_ledger.canonical_bytes()) < 8 * 1024 * 1024


def test_ledger_bundle_evidence_can_exceed_one_receipt_sidecar_limit() -> None:
    fixture = _input_fixture()
    plan = _plan(
        fixture,
        run_count=3,
        maximum_attempts=12,
        purpose=TrainingPurpose.CANDIDATE_TRAINING,
        checkpoint_continuation=True,
    ).model_copy(
        update={
            "bounds": TrainingRunBoundsV1(
                max_epochs=64,
                max_wall_time_seconds=30,
                max_training_samples=16,
                max_validation_samples=8,
                max_checkpoints=64,
            )
        }
    )
    artifact = freeze_training_plan(plan, fixture.manifests)
    ledger = empty_training_ledger(artifact)
    evidence: tuple[TrainingCheckpointArtifact, ...] = ()

    for attempt_index in range(4):
        request = plan_training_attempt(
            plan=artifact,
            ledger=ledger,
            run_id=plan.runs[0].run_id,
            requested_at=_NOW + timedelta(seconds=attempt_index * 3),
            retry_mode=(RetryMode.INITIAL if attempt_index == 0 else RetryMode.RESTART),
            checkpoint_bundle_evidence=evidence,
        )
        retained = tuple(
            _resumable_checkpoint(
                plan,
                request,
                artifact_id=f"attempt-{attempt_index + 1}-checkpoint-{step}",
                step=step,
                value=float(step),
            )
            for step in range(1, 65)
        )
        checkpoints = tuple(item[0] for item in retained)
        bundles = tuple(item[1] for item in retained)
        receipt = _receipt(
            plan,
            request,
            outcome=RunOutcome.ABORTED,
            failure_code="trainer-interrupted",
            checkpoints=checkpoints,
        ).model_copy(
            update={
                "resources": TrainingResourceObservationV1(
                    status=ResourceObservationStatus.COMPLETE,
                    wall_time_milliseconds=2_000,
                    peak_resident_bytes=1_024,
                    peak_accelerator_bytes=512,
                    epochs_completed=64,
                    training_samples_processed=16,
                    validation_samples_processed=8,
                    checkpoints_produced=64,
                )
            }
        )
        result = execute_training_attempt(
            plan=artifact,
            ledger=ledger,
            request=request,
            checkpoint_bundle_evidence=evidence,
            trainer=FakeTrainer(
                plan.trainer,
                lambda *_args, receipt=receipt, bundles=bundles: TrainerReceiptBundle(
                    receipt=receipt,
                    checkpoint_bundles=bundles,
                ),
            ),
        )
        ledger = result.ledger
        evidence = (*evidence, *bundles)

    assert len(evidence) == 256
    assert (
        load_training_ledger(
            plan=artifact,
            artifact=result.ledger_artifact,
            checkpoint_bundle_evidence=evidence,
        )
        == ledger
    )
    next_request = plan_training_attempt(
        plan=artifact,
        ledger=ledger,
        run_id=plan.runs[0].run_id,
        requested_at=_NOW + timedelta(seconds=12),
        retry_mode=RetryMode.RESTART,
        checkpoint_bundle_evidence=evidence,
    )
    assert next_request.attempt == 5


def test_unexpected_manifest_capacity_failure_is_recorded_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    create_manifest = training_module._training_manifest_for_record

    def fail_success_output(
        current_plan: TrainingPlanV1,
        record: TrainingAttemptRecordV1,
        *,
        lineage_ledger_identity: CanonicalRecordIdentity | None = None,
        checkpoint_bundle_index_identity: CanonicalRecordIdentity | None = None,
    ) -> ManifestDocumentV1:
        if record.run.outcome is RunOutcome.SUCCEEDED:
            raise ContractCanonicalizationError("simulated manifest capacity")
        return create_manifest(
            current_plan,
            record,
            lineage_ledger_identity=lineage_ledger_identity,
            checkpoint_bundle_index_identity=checkpoint_bundle_index_identity,
        )

    monkeypatch.setattr(training_module, "_training_manifest_for_record", fail_success_output)
    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=_successful_trainer(plan),
    )
    assert result.record.run.outcome is RunOutcome.FAILED
    assert result.record.run.failure_code == "artifact-capacity-exceeded"
    assert result.record.outputs == ()
    assert result.ledger.attempts == (result.record,)


@pytest.mark.parametrize("invalid_value", ("negative-zero", "invalid-unicode"))
def test_noncanonical_trainer_receipt_is_not_mislabeled_as_capacity(
    invalid_value: str,
) -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    checkpoint = _checkpoint("checkpoint-1", 1, 0.5)
    if invalid_value == "negative-zero":
        checkpoint = checkpoint.model_copy(update={"metric_value": -0.0})
    else:
        checkpoint = checkpoint.model_copy(
            update={"blob": checkpoint.blob.model_copy(update={"media_type": "\ud800"})}
        )

    result = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=FakeTrainer(
            plan.trainer,
            lambda current, attempt, _: _receipt(current, attempt, checkpoints=(checkpoint,)),
        ),
    )
    assert result.record.run.failure_code == "invalid-trainer-receipt"
    assert result.record.run.failure_code != "artifact-capacity-exceeded"
    assert result.record.outputs == ()


def test_generated_smoke_evidence_is_byte_reproducible() -> None:
    _, plan, artifact, ledger, request = _artifact_and_request()
    first = execute_training_attempt(
        plan=artifact,
        ledger=ledger,
        request=request,
        trainer=_successful_trainer(plan),
    )
    second = execute_training_attempt(
        plan=artifact,
        ledger=empty_training_ledger(artifact),
        request=request,
        trainer=_successful_trainer(plan),
    )
    assert first.record == second.record
    assert first.manifest == second.manifest
    assert first.ledger_artifact == second.ledger_artifact
    assert first.ledger_artifact.identity.sha256 == (
        "c5e73634fe432d383ddea4e8a1c83cca0facd42039af76acd9c093cad9f1b436"
    )


def test_mac_mps_smoke_is_gated_and_only_described() -> None:
    definition = mac_mps_smoke_definition()
    assert definition.required_gate == "g4-input"
    assert definition.required_accelerator == "mps"
    assert definition.required_network_isolation is NetworkIsolationMode.OPERATING_SYSTEM_DENY_ALL
    assert definition.requires_admitted_base_artifact is True
    assert definition.maximum_epochs == 1
    assert "selected-artifact-sha256" in definition.safe_summary_fields


def test_training_module_has_no_framework_network_filesystem_or_process_dependency() -> None:
    module_path = Path(__file__).parents[2] / "src" / "warehouse_vpc" / "modeling" / "training.py"
    source = module_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_roots = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported_roots.update(
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    )
    assert imported_roots.isdisjoint(
        {
            "boto3",
            "botocore",
            "cv2",
            "httpx",
            "numpy",
            "requests",
            "socket",
            "subprocess",
            "torch",
            "ultralytics",
            "urllib",
        }
    )
    assert "Path(" not in source
    assert "open(" not in source
