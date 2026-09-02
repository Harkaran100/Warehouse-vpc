from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.contracts import (
    ArtifactReference,
    CanonicalClass,
    TrackerResetReason,
    WarehouseModelTask,
)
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
    EvaluationRunManifestBody,
    ExecutionEnvironment,
    ExportRunManifestBody,
    InterpolationMode,
    ManifestCollectionV1,
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    MappingDisposition,
    ModelArtifactManifestBody,
    ModelArtifactStage,
    ModelPackageReleaseManifestBody,
    OntologyConversionManifestBody,
    PipelineIdentity,
    PreprocessingSpec,
    ProducedArtifact,
    ReleaseComponent,
    ReleaseComponentRole,
    ReleaseState,
    RepositoryState,
    ResizeMode,
    RunOutcome,
    RunRecord,
    RuntimeArtifactAdmissionError,
    RuntimeArtifactObservation,
    SeedSet,
    SourceAssetManifestBody,
    SourceAssetRole,
    SourceClassMapping,
    SplitManifestBody,
    SplitPartitionRecord,
    TrackerManifestBody,
    TrainingRunManifestBody,
    UnsupportedModelManifestVersion,
    admit_runtime_artifact,
)

_NOW = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)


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


def _repository(*, dirty: bool = False) -> RepositoryState:
    return RepositoryState(
        repository_id="warehouse-vpc",
        commit_sha="a" * 40,
        dirty=dirty,
        dirty_diff_sha256=_digest("dirty-diff") if dirty else None,
    )


def _environment() -> ExecutionEnvironment:
    return ExecutionEnvironment(
        python_version="3.12.11",
        platform_os="darwin",
        platform_architecture="arm64",
        accelerator="mps",
        framework_id="ultralytics",
        framework_version="8.4.114",
        dependency_locks=(
            DependencyLockIdentity(lock_id="uv", blob=_blob("uv.lock")),
            DependencyLockIdentity(lock_id="python", blob=_blob("python.lock")),
        ),
    )


def _pipeline(*, version: int = 1) -> PipelineIdentity:
    return PipelineIdentity(
        pipeline_id="warehouse-detector",
        pipeline_version=version,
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
            ArtifactClassBinding(
                output_index=0,
                canonical_class_id=CanonicalClass.PERSON,
            ),
        ),
        task_capabilities=(
            ArtifactTaskCapability(
                task_id=WarehouseModelTask.PEOPLE,
                class_ids=(CanonicalClass.PERSON,),
            ),
            ArtifactTaskCapability(
                task_id=WarehouseModelTask.PROCESS_LOCAL_TRACKING,
                class_ids=(CanonicalClass.PERSON,),
            ),
        ),
    )


def _run(
    run_id: str,
    *,
    outcome: RunOutcome = RunOutcome.SUCCEEDED,
    dirty: bool = False,
    start_after_minutes: int = 0,
) -> RunRecord:
    started_at = _NOW + timedelta(minutes=start_after_minutes)
    return RunRecord(
        run_id=run_id,
        attempt=1,
        outcome=outcome,
        started_at=started_at,
        completed_at=started_at + timedelta(minutes=1),
        repository=_repository(dirty=dirty),
        environment=_environment(),
        configuration=_record(f"{run_id}-config"),
        failure_code=None if outcome is RunOutcome.SUCCEEDED else "synthetic-failure",
    )


def _document(body: Any) -> ManifestDocumentV1:
    return ManifestDocumentV1.create(body)


@dataclass(frozen=True)
class ManifestFixture:
    documents: tuple[ManifestDocumentV1, ...]
    by_name: dict[str, ManifestDocumentV1]

    @property
    def collection(self) -> ManifestCollectionV1:
        return ManifestCollectionV1(documents=self.documents)


def _fixture() -> ManifestFixture:
    documents: list[ManifestDocumentV1] = []
    by_name: dict[str, ManifestDocumentV1] = {}

    def add(name: str, body: Any) -> ManifestDocumentV1:
        document = _document(body)
        documents.append(document)
        by_name[name] = document
        return document

    base_source = add(
        "base_source",
        SourceAssetManifestBody(
            source_asset_id="yolo-small-base",
            source_name="Synthetic small base artifact",
            source_version="fixture-1",
            source_locator_digest=_digest("base-locator"),
            role=SourceAssetRole.BASE_MODEL,
            blob=_blob("base-weights"),
            purposes=(AssetPurpose.BASE_MODEL,),
            approval_reference="p4-003.synthetic",
        ),
    )
    base_artifact = add(
        "base_artifact",
        ModelArtifactManifestBody(
            artifact_id="yolo-small-base",
            stage=ModelArtifactStage.BASE,
            architecture="yolo-small",
            artifact_format="pytorch",
            blob=_blob("base-weights"),
            source_asset=base_source.reference,
        ),
    )

    datasets: list[ManifestDocumentV1] = []
    splits: list[ManifestDocumentV1] = []
    conversions: list[ManifestDocumentV1] = []
    for index in (1, 2):
        source = add(
            f"source_{index}",
            SourceAssetManifestBody(
                source_asset_id=f"synthetic-source-{index}",
                source_name=f"Synthetic warehouse source {index}",
                source_version="fixture-1",
                source_locator_digest=_digest(f"source-{index}-locator"),
                role=SourceAssetRole.ARCHIVE,
                blob=_blob(f"source-{index}-archive"),
                purposes=(
                    AssetPurpose.TRAINING,
                    AssetPurpose.VALIDATION,
                    AssetPurpose.BLIND_FINAL_TEST,
                ),
                approval_reference="p4-003.synthetic",
            ),
        )
        conversion = add(
            f"conversion_{index}",
            OntologyConversionManifestBody(
                conversion_id=f"synthetic-conversion-{index}",
                conversion_version=1,
                source_namespace=f"synthetic-{index}",
                source_version="fixture-1",
                ontology_contract_sha256=_digest("ontology-v1"),
                converter_source_sha256=_digest("converter-v1"),
                class_mappings=(
                    SourceClassMapping(
                        source_label="worker",
                        disposition=MappingDisposition.CANONICAL,
                        canonical_class_id=CanonicalClass.PERSON,
                    ),
                    SourceClassMapping(
                        source_label="unusable",
                        disposition=MappingDisposition.DROPPED,
                        reason_code="not-observable",
                    ),
                ),
            ),
        )
        conversions.append(conversion)
        dataset = add(
            f"dataset_{index}",
            DatasetManifestBody(
                dataset_id=f"synthetic-dataset-{index}",
                dataset_version=1,
                source_assets=(source.reference,),
                conversion=conversion.reference,
                canonical_annotations=_blob(
                    f"canonical-annotations-{index}", media_type="application/json"
                ),
                grouping_record=_record(f"groups-{index}"),
                sample_count=10,
                annotation_count=12,
                purposes=(
                    AssetPurpose.TRAINING,
                    AssetPurpose.VALIDATION,
                    AssetPurpose.BLIND_FINAL_TEST,
                ),
            ),
        )
        datasets.append(dataset)
        split = add(
            f"split_{index}",
            SplitManifestBody(
                split_id=f"synthetic-split-{index}",
                split_version=1,
                dataset=dataset.reference,
                policy=_record("split-policy"),
                duplicate_report=_record(f"duplicate-report-{index}"),
                assignment_seed=41,
                partitions=(
                    SplitPartitionRecord(
                        partition=DatasetPartition.TRAIN,
                        membership=_record(f"train-members-{index}"),
                        sample_count=5,
                        group_count=3,
                    ),
                    SplitPartitionRecord(
                        partition=DatasetPartition.VALIDATION,
                        membership=_record(f"validation-members-{index}"),
                        sample_count=3,
                        group_count=2,
                    ),
                    SplitPartitionRecord(
                        partition=DatasetPartition.BLIND_FINAL_TEST,
                        membership=_record(f"blind-final-members-{index}"),
                        sample_count=2,
                        group_count=1,
                    ),
                ),
            ),
        )
        splits.append(split)

    trained_blob = _blob("trained-weights")
    training = add(
        "training",
        TrainingRunManifestBody(
            run=_run("train-small"),
            base_artifact=base_artifact.reference,
            datasets=tuple(item.reference for item in reversed(datasets)),
            splits=tuple(item.reference for item in reversed(splits)),
            conversions=tuple(item.reference for item in reversed(conversions)),
            consumed_partitions=(
                DatasetPartition.TRAIN,
                DatasetPartition.VALIDATION,
            ),
            pipeline=_pipeline(),
            seeds=SeedSet(python=41, numpy=41, framework=41, data_order=41),
            outputs=(
                ProducedArtifact(
                    artifact_id="warehouse-small-trained",
                    stage=ModelArtifactStage.TRAINED,
                    blob=trained_blob,
                    artifact_format="pytorch",
                ),
                ProducedArtifact(
                    artifact_id="warehouse-small-checkpoint",
                    stage=ModelArtifactStage.CHECKPOINT,
                    blob=_blob("checkpoint-weights"),
                    artifact_format="pytorch",
                    checkpoint_step=100,
                ),
            ),
            selected_artifact_id="warehouse-small-trained",
        ),
    )
    trained_artifact = add(
        "trained_artifact",
        ModelArtifactManifestBody(
            artifact_id="warehouse-small-trained",
            stage=ModelArtifactStage.TRAINED,
            architecture="yolo-small",
            artifact_format="pytorch",
            blob=trained_blob,
            pipeline=_pipeline(),
            conversions=tuple(item.reference for item in conversions),
            producer_run=training.reference,
        ),
    )
    evaluation = add(
        "evaluation",
        EvaluationRunManifestBody(
            run=_run("evaluate-small", start_after_minutes=2),
            model_artifact=trained_artifact.reference,
            dataset=datasets[0].reference,
            split=splits[0].reference,
            conversion=conversions[0].reference,
            partitions=(DatasetPartition.BLIND_FINAL_TEST,),
            predictions=_blob("predictions", media_type="application/json"),
            report=_blob("evaluation-report", media_type="application/json"),
        ),
    )
    tracker = add(
        "tracker",
        TrackerManifestBody(
            tracker_id="process-local-tracker",
            tracker_version=1,
            algorithm="synthetic-tracker",
            implementation_version="fixture-1",
            repository=_repository(),
            environment=_environment(),
            configuration=_record("tracker-config"),
            supported_classes=(CanonicalClass.PERSON,),
            reset_reasons=(
                TrackerResetReason.STREAM_BOUNDARY,
                TrackerResetReason.STARTUP,
            ),
            ontology_contract_sha256=_digest("ontology-v1"),
        ),
    )
    exported_blob = _blob("exported-weights")
    export = add(
        "export",
        ExportRunManifestBody(
            run=_run("export-small", start_after_minutes=2),
            input_artifact=trained_artifact.reference,
            target_runtime_id="onnx-runtime",
            target_runtime_version="1.24.1",
            target_os="darwin",
            target_architecture="arm64",
            outputs=(
                ProducedArtifact(
                    artifact_id="warehouse-small-exported",
                    stage=ModelArtifactStage.EXPORTED,
                    blob=exported_blob,
                    artifact_format="onnx",
                ),
            ),
            equivalence_report=_blob("equivalence-report", media_type="application/json"),
        ),
    )
    exported_artifact = add(
        "exported_artifact",
        ModelArtifactManifestBody(
            artifact_id="warehouse-small-exported",
            stage=ModelArtifactStage.EXPORTED,
            architecture="yolo-small",
            artifact_format="onnx",
            blob=exported_blob,
            pipeline=_pipeline(),
            conversions=tuple(item.reference for item in conversions),
            producer_run=export.reference,
        ),
    )
    add(
        "release",
        ModelPackageReleaseManifestBody(
            release_id="warehouse-model-package",
            release_version=1,
            state=ReleaseState.PROMOTED,
            created_at=_NOW + timedelta(minutes=4),
            approval_reference="p4-003.synthetic",
            repository=_repository(),
            components=(
                ReleaseComponent(
                    role=ReleaseComponentRole.PRIMARY_DETECTOR,
                    artifact_manifest=exported_artifact.reference,
                    artifact_id="warehouse-small-exported",
                    artifact_sha256=exported_blob.sha256,
                    artifact_byte_size=exported_blob.byte_size,
                    pipeline=_pipeline(),
                ),
            ),
            tracker=tracker.reference,
            evaluations=(evaluation.reference,),
            exports=(export.reference,),
            supported_presets=("P-01",),
        ),
    )
    return ManifestFixture(documents=tuple(documents), by_name=by_name)


def _replace_document(
    fixture: ManifestFixture,
    old: ManifestDocumentV1,
    new: ManifestDocumentV1,
) -> tuple[ManifestDocumentV1, ...]:
    return tuple(new if item is old else item for item in fixture.documents)


def _runtime_observation(fixture: ManifestFixture) -> RuntimeArtifactObservation:
    artifact_document = fixture.by_name["exported_artifact"]
    artifact = artifact_document.body
    assert isinstance(artifact, ModelArtifactManifestBody)
    assert artifact.pipeline is not None
    return RuntimeArtifactObservation(
        component_role=ReleaseComponentRole.PRIMARY_DETECTOR,
        artifact_manifest=artifact_document.reference,
        declared_result_artifact=ArtifactReference(
            artifact_id=artifact.artifact_id,
            artifact_sha256=artifact.blob.sha256,
            pipeline_id=artifact.pipeline.pipeline_id,
            pipeline_version=artifact.pipeline.pipeline_version,
        ),
        actual_artifact_sha256=artifact.blob.sha256,
        actual_artifact_byte_size=artifact.blob.byte_size,
    )


def test_complete_manifest_graph_is_closed_and_deterministic() -> None:
    fixture = _fixture()
    first = fixture.collection
    reordered = ManifestCollectionV1(documents=tuple(reversed(fixture.documents)))

    assert first == reordered
    assert first.content_digest == reordered.content_digest
    assert first.canonical_bytes() == reordered.canonical_bytes()
    assert (
        ManifestDocumentV1.from_json(fixture.by_name["release"].canonical_bytes())
        == fixture.by_name["release"]
    )


def test_manifest_body_digest_has_a_stable_golden_value() -> None:
    document = _fixture().by_name["base_source"]

    assert document.manifest_digest == (
        "f1a11b80bff2dde9453e2ba21e20d6364592e5e38455239dc10a076271f9e6ea"
    )


def test_manifest_rejects_body_mutation_and_unknown_or_future_schema() -> None:
    document = _fixture().by_name["base_source"]
    payload = document.model_dump(mode="json")
    payload["body"]["source_name"] = "Mutated source"
    with pytest.raises(ValidationError, match="manifest_digest"):
        ManifestDocumentV1.model_validate(payload)

    body = document.body
    assert isinstance(body, SourceAssetManifestBody)
    invalid_copy = body.model_copy(update={"source_name": ""})
    with pytest.raises(ValidationError, match="string_too_short"):
        ManifestDocumentV1.create(invalid_copy)

    with pytest.raises(UnsupportedModelManifestVersion):
        ManifestDocumentV1.from_json('{"schema_version":2}')

    with pytest.raises(ValidationError, match="extra_forbidden"):
        BlobIdentity.model_validate(
            {
                "sha256": _digest("same-name"),
                "byte_size": 10,
                "media_type": "application/octet-stream",
                "filename": "model.pt",
            }
        )


def test_graph_rejects_missing_components_and_semantic_identity_collisions() -> None:
    fixture = _fixture()
    without_source = tuple(
        item for item in fixture.documents if item is not fixture.by_name["source_1"]
    )
    with pytest.raises(ValidationError, match="missing referenced component"):
        ManifestCollectionV1(documents=without_source)

    original = fixture.by_name["release"]
    release = original.body
    assert isinstance(release, ModelPackageReleaseManifestBody)
    collision = _document(release.model_copy(update={"approval_reference": "different-approval"}))
    with pytest.raises(ValidationError, match="semantic identity collision"):
        ManifestCollectionV1(documents=(*fixture.documents, collision))

    source_v1 = fixture.by_name["source_1"]
    source = source_v1.body
    assert isinstance(source, SourceAssetManifestBody)
    source_v2 = _document(
        source.model_copy(
            update={
                "source_version": "fixture-2",
                "source_locator_digest": _digest("source-1-locator-v2"),
                "blob": _blob("source-1-archive-v2"),
            }
        )
    )
    versions = ManifestCollectionV1(documents=(source_v1, source_v2))
    assert len(versions.documents) == 2


def test_training_graph_supports_multiple_inputs_but_rejects_disagreement() -> None:
    fixture = _fixture()
    training_document = fixture.by_name["training"]
    training = training_document.body
    assert isinstance(training, TrainingRunManifestBody)
    assert len(training.datasets) == len(training.splits) == len(training.conversions) == 2

    incomplete = _document(training.model_copy(update={"conversions": training.conversions[:1]}))
    necessary_names = {
        "base_source",
        "base_artifact",
        "source_1",
        "source_2",
        "conversion_1",
        "conversion_2",
        "dataset_1",
        "dataset_2",
        "split_1",
        "split_2",
    }
    closed_inputs = tuple(fixture.by_name[name] for name in necessary_names)
    with pytest.raises(ValidationError, match="conversion is absent"):
        ManifestCollectionV1(documents=(*closed_inputs, incomplete))


def test_generic_base_artifact_cannot_claim_a_qualified_pipeline() -> None:
    source = _fixture().by_name["base_source"]
    with pytest.raises(ValidationError, match="no qualified pipeline"):
        ModelArtifactManifestBody(
            artifact_id="unsafe-base",
            stage=ModelArtifactStage.BASE,
            architecture="yolo-small",
            artifact_format="pytorch",
            blob=_blob("base-weights"),
            pipeline=_pipeline(),
            source_asset=source.reference,
        )


def test_artifact_must_match_its_producer_bytes_and_contract() -> None:
    fixture = _fixture()
    training = fixture.by_name["training"]
    trained = fixture.by_name["trained_artifact"].body
    assert isinstance(trained, ModelArtifactManifestBody)
    mismatched = _document(trained.model_copy(update={"blob": _blob("other-weights")}))
    dependencies = tuple(
        fixture.by_name[name]
        for name in (
            "base_source",
            "base_artifact",
            "source_1",
            "source_2",
            "conversion_1",
            "conversion_2",
            "dataset_1",
            "dataset_2",
            "split_1",
            "split_2",
        )
    )
    with pytest.raises(ValidationError, match="producer run output"):
        ManifestCollectionV1(documents=(*dependencies, training, mismatched))

    incompatible_pipeline = _document(trained.model_copy(update={"pipeline": _pipeline(version=2)}))
    with pytest.raises(ValidationError, match="training run"):
        ManifestCollectionV1(documents=(*dependencies, training, incompatible_pipeline))

    incompatible_architecture = _document(
        trained.model_copy(update={"architecture": "different-architecture"})
    )
    with pytest.raises(ValidationError, match="base artifact"):
        ManifestCollectionV1(documents=(*dependencies, training, incompatible_architecture))


def test_attempted_failed_run_is_retained_without_fake_outputs() -> None:
    fixture = _fixture()
    training = fixture.by_name["training"].body
    assert isinstance(training, TrainingRunManifestBody)
    failed = TrainingRunManifestBody(
        run=_run("train-small-failed", outcome=RunOutcome.FAILED),
        base_artifact=training.base_artifact,
        datasets=training.datasets,
        splits=training.splits,
        conversions=training.conversions,
        consumed_partitions=training.consumed_partitions,
        pipeline=training.pipeline,
        seeds=training.seeds,
    )
    assert failed.run.failure_code == "synthetic-failure"
    assert failed.outputs == ()
    assert failed.selected_artifact_id is None

    partial = TrainingRunManifestBody.model_validate(
        {
            **failed.model_dump(mode="python"),
            "outputs": (
                ProducedArtifact(
                    artifact_id="failed-checkpoint",
                    stage=ModelArtifactStage.CHECKPOINT,
                    blob=_blob("failed-checkpoint"),
                    artifact_format="pytorch",
                    checkpoint_step=20,
                ),
            ),
        }
    )
    assert partial.outputs[0].stage is ModelArtifactStage.CHECKPOINT

    with pytest.raises(ValidationError, match="successful training"):
        TrainingRunManifestBody(
            run=_run("dishonest-success"),
            base_artifact=training.base_artifact,
            datasets=training.datasets,
            splits=training.splits,
            conversions=training.conversions,
            consumed_partitions=training.consumed_partitions,
            pipeline=training.pipeline,
            seeds=training.seeds,
        )

    checkpoint_id = training.outputs[0].artifact_id
    assert training.outputs[0].stage is ModelArtifactStage.CHECKPOINT
    with pytest.raises(ValidationError, match="select a TRAINED"):
        TrainingRunManifestBody.model_validate(
            {
                **training.model_dump(mode="python"),
                "selected_artifact_id": checkpoint_id,
            }
        )

    with pytest.raises(ValidationError, match="may consume only VALIDATION"):
        TrainingRunManifestBody.model_validate(
            {
                **training.model_dump(mode="python"),
                "consumed_partitions": (
                    DatasetPartition.TRAIN,
                    DatasetPartition.BLIND_FINAL_TEST,
                ),
            }
        )


def test_split_counts_purposes_and_pipeline_ontology_are_cross_checked() -> None:
    fixture = _fixture()
    dataset_document = fixture.by_name["dataset_1"]
    split = fixture.by_name["split_1"].body
    assert isinstance(split, SplitManifestBody)
    bad_counts = _document(
        split.model_copy(
            update={
                "partitions": (
                    split.partitions[0].model_copy(update={"sample_count": 4}),
                    split.partitions[1],
                    split.partitions[2],
                )
            }
        )
    )
    split_dependencies = (
        fixture.by_name["source_1"],
        fixture.by_name["conversion_1"],
        dataset_document,
    )
    with pytest.raises(ValidationError, match="dataset sample count"):
        ManifestCollectionV1(documents=(*split_dependencies, bad_counts))

    dataset = dataset_document.body
    assert isinstance(dataset, DatasetManifestBody)
    validation_only = _document(dataset.model_copy(update={"purposes": (AssetPurpose.VALIDATION,)}))
    purpose_split = _document(split.model_copy(update={"dataset": validation_only.reference}))
    with pytest.raises(ValidationError, match="admitted purposes"):
        ManifestCollectionV1(
            documents=(
                fixture.by_name["source_1"],
                fixture.by_name["conversion_1"],
                validation_only,
                purpose_split,
            )
        )

    training = fixture.by_name["training"].body
    assert isinstance(training, TrainingRunManifestBody)
    mismatched_contract = _document(
        training.model_copy(
            update={
                "pipeline": training.pipeline.model_copy(
                    update={"ontology_contract_sha256": _digest("other-ontology")}
                )
            }
        )
    )
    training_dependencies = tuple(
        fixture.by_name[name]
        for name in (
            "base_source",
            "base_artifact",
            "source_1",
            "source_2",
            "conversion_1",
            "conversion_2",
            "dataset_1",
            "dataset_2",
            "split_1",
            "split_2",
        )
    )
    with pytest.raises(ValidationError, match="ontology contracts disagree"):
        ManifestCollectionV1(documents=(*training_dependencies, mismatched_contract))


def test_pipeline_id_version_cannot_hide_different_preprocessing() -> None:
    fixture = _fixture()
    training = fixture.by_name["training"].body
    assert isinstance(training, TrainingRunManifestBody)
    conflicting_pipeline = training.pipeline.model_copy(
        update={"preprocessing": training.pipeline.preprocessing.model_copy(update={"width": 320})}
    )
    conflicting_run = _document(
        training.model_copy(
            update={
                "run": training.run.model_copy(update={"run_id": "conflicting-pipeline"}),
                "pipeline": conflicting_pipeline,
            }
        )
    )
    with pytest.raises(ValidationError, match="conflicting immutable content"):
        ManifestCollectionV1(documents=(*fixture.documents, conflicting_run))


def test_release_presets_must_be_known_and_supported_by_components() -> None:
    fixture = _fixture()
    release_document = fixture.by_name["release"]
    release = release_document.body
    assert isinstance(release, ModelPackageReleaseManifestBody)
    with pytest.raises(ValidationError, match="unknown approved preset"):
        ModelPackageReleaseManifestBody.model_validate(
            {**release.model_dump(mode="python"), "supported_presets": ("P-99",)}
        )

    unsupported = _document(release.model_copy(update={"supported_presets": ("P-03",)}))
    with pytest.raises(ValidationError, match="do not support"):
        ManifestCollectionV1(documents=_replace_document(fixture, release_document, unsupported))


def test_promoted_release_requires_blind_final_evaluation() -> None:
    fixture = _fixture()
    evaluation_document = fixture.by_name["evaluation"]
    evaluation = evaluation_document.body
    release_document = fixture.by_name["release"]
    release = release_document.body
    assert isinstance(evaluation, EvaluationRunManifestBody)
    assert isinstance(release, ModelPackageReleaseManifestBody)
    validation_only = _document(
        evaluation.model_copy(update={"partitions": (DatasetPartition.VALIDATION,)})
    )
    invalid_release = _document(
        release.model_copy(update={"evaluations": (validation_only.reference,)})
    )
    documents = tuple(
        item for item in fixture.documents if item not in {evaluation_document, release_document}
    )
    with pytest.raises(ValidationError, match="blind-final"):
        ManifestCollectionV1(documents=(*documents, validation_only, invalid_release))


def test_release_rejects_dirty_state_and_invalid_rollback() -> None:
    fixture = _fixture()
    release = fixture.by_name["release"].body
    assert isinstance(release, ModelPackageReleaseManifestBody)
    with pytest.raises(ValidationError, match="dirty repository"):
        ModelPackageReleaseManifestBody.model_validate(
            {
                **release.model_dump(mode="python"),
                "repository": _repository(dirty=True),
            }
        )

    wrong_family_v2 = _document(
        release.model_copy(
            update={
                "release_id": "other-package",
                "release_version": 2,
                "rollback_release": fixture.by_name["release"].reference,
            }
        )
    )
    with pytest.raises(ValidationError, match="same release"):
        ManifestCollectionV1(documents=(*fixture.documents, wrong_family_v2))

    valid_v2 = _document(
        release.model_copy(
            update={
                "release_version": 2,
                "created_at": release.created_at + timedelta(minutes=1),
                "rollback_release": fixture.by_name["release"].reference,
            }
        )
    )
    graph = ManifestCollectionV1(documents=(*fixture.documents, valid_v2))
    assert graph.resolve(valid_v2.reference) == valid_v2

    candidate_v1 = _document(release.model_copy(update={"state": ReleaseState.CANDIDATE}))
    candidate_v2 = _document(
        release.model_copy(
            update={
                "release_version": 2,
                "created_at": release.created_at + timedelta(minutes=1),
                "rollback_release": candidate_v1.reference,
            }
        )
    )
    without_promoted_v1 = tuple(
        item for item in fixture.documents if item is not fixture.by_name["release"]
    )
    with pytest.raises(ValidationError, match="promoted release"):
        ManifestCollectionV1(documents=(*without_promoted_v1, candidate_v1, candidate_v2))


def test_runtime_admission_binds_exact_bytes_manifest_and_pipeline() -> None:
    fixture = _fixture()
    release = fixture.by_name["release"].reference
    observation = _runtime_observation(fixture)

    admitted = admit_runtime_artifact(fixture.collection, release, observation)
    assert admitted.artifact_sha256 == observation.actual_artifact_sha256
    assert admitted.pipeline_id == "warehouse-detector"

    same_filename_different_bytes = observation.model_copy(
        update={"actual_artifact_sha256": _digest("mutated-model.pt")}
    )
    with pytest.raises(RuntimeArtifactAdmissionError, match="bytes or pipeline"):
        admit_runtime_artifact(
            fixture.collection,
            release,
            same_filename_different_bytes,
        )

    wrong_pipeline = observation.model_copy(
        update={
            "declared_result_artifact": observation.declared_result_artifact.model_copy(
                update={"pipeline_version": 2}
            )
        }
    )
    with pytest.raises(RuntimeArtifactAdmissionError, match="bytes or pipeline"):
        admit_runtime_artifact(fixture.collection, release, wrong_pipeline)


def test_runtime_rejects_candidate_release_and_unlisted_artifact() -> None:
    fixture = _fixture()
    release = fixture.by_name["release"].body
    assert isinstance(release, ModelPackageReleaseManifestBody)
    candidate_document = _document(release.model_copy(update={"state": ReleaseState.CANDIDATE}))
    candidate_documents = _replace_document(fixture, fixture.by_name["release"], candidate_document)
    candidate_graph = ManifestCollectionV1(documents=candidate_documents)
    with pytest.raises(RuntimeArtifactAdmissionError, match="not promoted"):
        admit_runtime_artifact(
            candidate_graph,
            candidate_document.reference,
            _runtime_observation(fixture),
        )

    unknown_artifact = _runtime_observation(fixture).model_copy(
        update={
            "artifact_manifest": ManifestReference(
                manifest_kind=ManifestKind.MODEL_ARTIFACT,
                manifest_digest=_digest("not-in-graph"),
            )
        }
    )
    with pytest.raises(RuntimeArtifactAdmissionError, match="unavailable"):
        admit_runtime_artifact(
            fixture.collection, fixture.by_name["release"].reference, unknown_artifact
        )


def test_contract_rejects_incompatible_classes_and_unsealed_splits() -> None:
    with pytest.raises(ValidationError, match="ontology boundary"):
        ArtifactTaskCapability(
            task_id=WarehouseModelTask.PEOPLE,
            class_ids=(CanonicalClass.FORKLIFT,),
        )

    with pytest.raises(ValidationError, match="literal_error"):
        SplitPartitionRecord.model_validate(
            {
                "partition": "TRAIN",
                "membership": _record("members"),
                "sample_count": 1,
                "group_count": 1,
                "sealed": False,
            }
        )

    preprocessing = _pipeline().preprocessing.model_dump(mode="python")
    preprocessing["width"] = 32_769
    with pytest.raises(ValidationError, match="less_than_equal"):
        PreprocessingSpec.model_validate(preprocessing)

    repository = _repository().model_dump(mode="python")
    repository["dirty"] = "false"
    with pytest.raises(ValidationError, match="bool_type"):
        RepositoryState.model_validate(repository)


def test_manifest_parser_rejects_missing_version() -> None:
    with pytest.raises(UnsupportedModelManifestVersion):
        ManifestDocumentV1.from_json('{"manifest_digest":"' + "a" * 64 + '"}')
    with pytest.raises(UnsupportedModelManifestVersion):
        ManifestDocumentV1.from_json('{"schema_version":true}')
    with pytest.raises(UnsupportedModelManifestVersion):
        ManifestDocumentV1.from_json('{"schema_version":1.0}')


def test_manifest_module_has_no_model_framework_or_network_dependency() -> None:
    module_path = Path(__file__).parents[2] / "src/warehouse_vpc/modeling/manifests.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imports = {
        name.split(".", maxsplit=1)[0]
        for node in ast.walk(tree)
        for name in ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
    }
    imports.update(
        alias.name.split(".", maxsplit=1)[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    )

    assert imports.isdisjoint({"ultralytics", "torch", "requests", "httpx"})
