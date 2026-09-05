from __future__ import annotations

import ast
import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling import (
    ArtifactReference,
    BlindEvaluationAccessError,
    BlobIdentity,
    BodyRegion,
    CanonicalClass,
    CanonicalRecordIdentity,
    ClassOperatingPoint,
    DatasetPartition,
    DependencyLockIdentity,
    ErrorKind,
    EvaluationAccessRole,
    EvaluationArtifact,
    EvaluationAttemptV1,
    EvaluationCorpusV1,
    EvaluationError,
    EvaluationExclusion,
    EvaluationOutcome,
    EvaluationReportV1,
    EvaluationResult,
    EvaluationSampleV1,
    EvaluationSubjectV1,
    ExclusionReason,
    ExecutionEnvironment,
    ExpectedObservability,
    GatePolicyV1,
    GroundTruthObject,
    GroundTruthPersonRegion,
    GroundTruthPpeAssociation,
    IntegrityFinding,
    IntegrityFindingKind,
    ManifestKind,
    ManifestReference,
    MeasurementPolicyV1,
    MetricGateV1,
    MetricId,
    PixelBox,
    PredictedSampleResult,
    QualifiedBaselineV1,
    RegressionRequirementV1,
    RepositoryState,
    RunOutcome,
    RunRecord,
    TaskObservability,
    TaskResultStatus,
    TrackingEvaluationUnit,
    UnsupportedEvaluationReportVersion,
    VisibilityStatus,
    WarehouseModelResultV1,
    WarehouseModelTask,
    build_evaluation_run_manifest,
    evaluate_model_predictions,
)

_FIXTURE = Path(__file__).parent / "fixtures" / "model_result_v1.json"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _reference(kind: ManifestKind, value: str) -> ManifestReference:
    return ManifestReference(manifest_kind=kind, manifest_digest=_digest(value))


def _record(value: str) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(sha256=_digest(value), byte_size=len(value.encode()))


def _blob(value: str) -> BlobIdentity:
    return BlobIdentity(
        sha256=_digest(value),
        byte_size=len(value.encode()),
        media_type="application/octet-stream",
    )


def _report_artifact(report: EvaluationReportV1) -> EvaluationArtifact:
    payload = report.canonical_bytes()
    return EvaluationArtifact(
        payload=payload,
        identity=BlobIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
            media_type="application/vnd.warehouse-vpc.model-evaluation-report.v1+json",
        ),
    )


def _fixture_document() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(_FIXTURE.read_text(encoding="utf-8")))


def _artifact(value: str = "candidate-a") -> ArtifactReference:
    return ArtifactReference(
        artifact_id=value,
        artifact_sha256=_digest(value),
        pipeline_id="warehouse-detector",
        pipeline_version=1,
    )


def _result(
    *,
    people: list[dict[str, Any]] | None = None,
    artifact: ArtifactReference | None = None,
) -> WarehouseModelResultV1:
    document = _fixture_document()
    original_person = next(
        item for item in document["observations"] if item["label"]["canonical_class_id"] == "person"
    )
    selected_people = [deepcopy(original_person)] if people is None else deepcopy(people)
    document["observations"] = [
        item for item in document["observations"] if item["label"]["canonical_class_id"] != "person"
    ] + selected_people
    document["person_regions"] = []
    document["ppe_associations"] = []
    document["tracks"] = [
        item for item in document["tracks"] if item["observation_id"] != "obs-person"
    ]
    if artifact is not None:
        document["artifact"] = artifact.model_dump(mode="json")
    tasks_with_objects = {
        task for observation in document["observations"] for task in observation["task_ids"]
    }
    for task in document["task_results"]:
        if task["task_id"] in {"T4-01", "T4-02"}:
            task["status"] = (
                TaskResultStatus.PRODUCED.value
                if task["task_id"] in tasks_with_objects
                else TaskResultStatus.NO_OBSERVATION.value
            )
            task["reasons"] = []
    return WarehouseModelResultV1.model_validate(document)


def _person(
    observation_id: str,
    *,
    box: tuple[float, float, float, float] = (160.0, 75.0, 360.0, 700.0),
    score: float = 0.94,
    class_id: CanonicalClass = CanonicalClass.PERSON,
) -> dict[str, Any]:
    task = (
        WarehouseModelTask.PEOPLE
        if class_id is CanonicalClass.PERSON
        else WarehouseModelTask.POWERED_VEHICLES
    )
    return {
        "observation_id": observation_id,
        "label": {
            "status": "CANONICAL",
            "canonical_class_id": class_id.value,
            "source_label": None,
        },
        "task_ids": [task.value],
        "score": score,
        "box": dict(zip(("x1", "y1", "x2", "y2"), box, strict=True)),
        "visibility": {"status": "VISIBLE", "reasons": []},
        "uncertainty": {"status": "RESOLVED", "reasons": []},
    }


def _subject(
    *,
    artifact: ArtifactReference | None = None,
    partition: DatasetPartition = DatasetPartition.DEVELOPMENT_TEST,
) -> EvaluationSubjectV1:
    return EvaluationSubjectV1(
        model_artifact=_reference(ManifestKind.MODEL_ARTIFACT, "model-manifest"),
        artifact=_artifact() if artifact is None else artifact,
        dataset=_reference(ManifestKind.DATASET, "dataset"),
        split=_reference(ManifestKind.SPLIT, "split"),
        conversion=_reference(ManifestKind.ONTOLOGY_CONVERSION, "conversion"),
        partition=partition,
        partition_membership=_record("partition-membership"),
        duplicate_report=_record("duplicate-report"),
    )


def _policy(
    *,
    tasks: tuple[WarehouseModelTask, ...] = (WarehouseModelTask.PEOPLE,),
    classes: tuple[CanonicalClass, ...] = (CanonicalClass.PERSON,),
    repeatability: int = 1,
) -> MeasurementPolicyV1:
    return MeasurementPolicyV1(
        policy_id="measurement-policy",
        policy_version=1,
        evaluation_implementation_sha256=_digest("evaluation-implementation"),
        evaluated_tasks=tasks,
        class_operating_points=tuple(
            ClassOperatingPoint(
                class_id=class_id,
                confidence_threshold_basis_points=5_000,
            )
            for class_id in classes
        ),
        operating_iou_threshold_basis_points=5_000,
        ppe_association_threshold_basis_points=5_000,
        calibration_bin_count=10,
        confidence_level_basis_points=9_500,
        minimum_exact_repeatability_attempts=repeatability,
    )


def _sample(
    *,
    result: WarehouseModelResultV1,
    objects: tuple[GroundTruthObject, ...] | None = None,
    tasks: tuple[WarehouseModelTask, ...] = (WarehouseModelTask.PEOPLE,),
    expected: ExpectedObservability = ExpectedObservability.OBSERVABLE,
    slices: tuple[str, ...] = ("day", "clear-view"),
    associations: tuple[GroundTruthPpeAssociation, ...] = (),
    regions: tuple[GroundTruthPersonRegion, ...] = (),
) -> EvaluationSampleV1:
    ground_truth = (
        (
            GroundTruthObject(
                target_id="target-person",
                class_id=CanonicalClass.PERSON,
                box=PixelBox(x1=160.0, y1=75.0, x2=360.0, y2=700.0),
            ),
        )
        if objects is None
        else objects
    )
    return EvaluationSampleV1(
        sample_id="sample-one",
        independent_group_sha256=_digest("group-one"),
        source_asset=_reference(ManifestKind.SOURCE_ASSET, "source-one"),
        frame=result.frame,
        slice_ids=slices,
        task_observability=tuple(
            TaskObservability(task_id=task, expected=expected) for task in tasks
        ),
        objects=ground_truth,
        ppe_associations=associations,
        person_regions=regions,
    )


def _corpus(
    result: WarehouseModelResultV1,
    *,
    sample: EvaluationSampleV1 | None = None,
    subject: EvaluationSubjectV1 | None = None,
    findings: tuple[IntegrityFinding, ...] = (),
    tracking_units: tuple[TrackingEvaluationUnit, ...] = (),
    partition: DatasetPartition = DatasetPartition.DEVELOPMENT_TEST,
) -> EvaluationCorpusV1:
    return EvaluationCorpusV1(
        corpus_id="synthetic-corpus",
        corpus_version=1,
        subject=(
            _subject(artifact=result.artifact, partition=partition) if subject is None else subject
        ),
        samples=(_sample(result=result) if sample is None else sample,),
        integrity_findings=findings,
        tracking_units=tracking_units,
    )


def _run(
    run_id: str,
    *,
    attempt: int = 1,
    outcome: RunOutcome = RunOutcome.SUCCEEDED,
    failure_code: str | None = None,
) -> RunRecord:
    started = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)
    return RunRecord(
        run_id=run_id,
        attempt=attempt,
        outcome=outcome,
        started_at=started,
        completed_at=started + timedelta(seconds=5),
        repository=RepositoryState(
            repository_id="warehouse-vpc",
            commit_sha="a" * 40,
            dirty=False,
        ),
        environment=ExecutionEnvironment(
            python_version="3.12.11",
            platform_os="darwin",
            platform_architecture="arm64",
            accelerator="cpu",
            framework_id="synthetic",
            framework_version="1",
            dependency_locks=(DependencyLockIdentity(lock_id="uv", blob=_blob("uv.lock")),),
        ),
        configuration=_record("evaluation-run-config"),
        failure_code=failure_code,
    )


def _attempt(
    result: WarehouseModelResultV1,
    *,
    attempt_id: str = "attempt-one",
    group_id: str | None = "repeatability-one",
) -> EvaluationAttemptV1:
    return EvaluationAttemptV1(
        attempt_id=attempt_id,
        outcome=RunOutcome.SUCCEEDED,
        run=_run(attempt_id),
        repeatability_group_id=group_id,
        results=(PredictedSampleResult(sample_id="sample-one", result=result),),
    )


def _gates(
    *,
    scope_key: str = "all",
    metric: MetricId = MetricId.RECALL,
    threshold: float = 0.9,
    regression: RegressionRequirementV1 | None = None,
) -> GatePolicyV1:
    return GatePolicyV1(
        policy_id="gate-policy",
        policy_version=1,
        metric_gates=(
            MetricGateV1(
                gate_id="required-gate",
                scope_key=scope_key,
                metric_id=metric,
                threshold=threshold,
                minimum_independent_groups=1,
            ),
        ),
        regression_requirements=() if regression is None else (regression,),
    )


def _evaluate(
    result: WarehouseModelResultV1,
    *,
    corpus: EvaluationCorpusV1 | None = None,
    policy: MeasurementPolicyV1 | None = None,
    gates: GatePolicyV1 | None = None,
    attempts: tuple[EvaluationAttemptV1, ...] | None = None,
    baseline: QualifiedBaselineV1 | None = None,
    access_role: EvaluationAccessRole = EvaluationAccessRole.DEVELOPER,
) -> EvaluationResult:
    return evaluate_model_predictions(
        report_id="synthetic-report",
        report_version=1,
        corpus=_corpus(result) if corpus is None else corpus,
        measurement_policy=_policy() if policy is None else policy,
        gate_policy=_gates() if gates is None else gates,
        attempts=(_attempt(result),) if attempts is None else attempts,
        selected_attempt_id="attempt-one",
        baseline=baseline,
        access_role=access_role,
    )


def _all_scope(report: EvaluationReportV1) -> Any:
    return next(item for item in report.scopes if item.scope_key == "all")


def _error_counts(report: EvaluationReportV1) -> dict[ErrorKind, int]:
    return {item.error_kind: item.count for item in report.error_counts}


def _with_frame(
    result: WarehouseModelResultV1,
    *,
    frame_index: int,
    timestamp_ms: int,
) -> WarehouseModelResultV1:
    document = result.model_dump(mode="python")
    document["frame"]["frame_index"] = frame_index
    document["frame"]["timestamp_ms"] = timestamp_ms
    return WarehouseModelResultV1.model_validate(document)


def test_perfect_case_is_deterministic_and_reports_raw_denominators() -> None:
    prediction = _result(artifact=_artifact())

    first = _evaluate(prediction)
    second = _evaluate(prediction)
    scope = _all_scope(first.report)
    metrics = {item.metric_id: item for item in scope.metrics}

    assert first.report.outcome is EvaluationOutcome.PASS
    assert scope.detection.true_positive_count == 1
    assert scope.detection.false_positive_count == 0
    assert scope.detection.false_negative_count == 0
    assert metrics[MetricId.DIAGNOSTIC_INTERPOLATED_BOX_MAP_50_95].value == 1.0
    assert metrics[MetricId.RECALL].denominator == 1
    assert metrics[MetricId.RECALL].value == 1.0
    assert metrics[MetricId.CALIBRATION_ECE].value == pytest.approx(0.06)
    assert first.report_artifact == second.report_artifact
    assert first.report.canonical_bytes() == second.report.canonical_bytes()
    assert {item.scope_key for item in first.report.scopes} >= {
        "all",
        "class.person",
        f"source.{_digest('source-one')}",
        "slice.clear-view",
        "slice.day",
    }


@pytest.mark.parametrize(
    ("people", "expected"),
    [
        (
            [],
            {ErrorKind.MISSED_OBJECT: 1},
        ),
        (
            [
                _person("obs-person"),
                _person("obs-person-two", box=(900.0, 100.0, 1100.0, 650.0)),
            ],
            {ErrorKind.FALSE_POSITIVE: 1, ErrorKind.TASK_DECISION_ERROR: 1},
        ),
        (
            [_person("obs-person"), _person("obs-person-two", score=0.80)],
            {ErrorKind.DUPLICATE_OBJECT: 1, ErrorKind.TASK_DECISION_ERROR: 1},
        ),
        (
            [_person("obs-person", box=(300.0, 75.0, 500.0, 700.0))],
            {
                ErrorKind.LOCALIZATION: 1,
                ErrorKind.MISSED_OBJECT: 1,
                ErrorKind.TASK_DECISION_ERROR: 1,
            },
        ),
    ],
)
def test_detection_error_taxonomy_is_explicit(
    people: list[dict[str, Any]], expected: dict[ErrorKind, int]
) -> None:
    evaluated = _evaluate(_result(people=people, artifact=_artifact()))

    assert _error_counts(evaluated.report) == expected
    scope = _all_scope(evaluated.report)
    false_prediction_kinds = {
        ErrorKind.FALSE_POSITIVE,
        ErrorKind.DUPLICATE_OBJECT,
        ErrorKind.WRONG_CLASS,
        ErrorKind.LOCALIZATION,
    }
    assert scope.detection.false_positive_count == sum(
        count for kind, count in expected.items() if kind in false_prediction_kinds
    )


def test_wrong_class_is_separate_from_localization_and_also_misses_truth() -> None:
    prediction = _result(
        people=[_person("obs-forklift", class_id=CanonicalClass.FORKLIFT)],
        artifact=_artifact(),
    )
    policy = _policy(
        tasks=(WarehouseModelTask.PEOPLE, WarehouseModelTask.POWERED_VEHICLES),
        classes=(CanonicalClass.PERSON, CanonicalClass.FORKLIFT),
    )
    sample = _sample(
        result=prediction,
        tasks=(WarehouseModelTask.PEOPLE, WarehouseModelTask.POWERED_VEHICLES),
    )

    evaluated = _evaluate(
        prediction,
        corpus=_corpus(prediction, sample=sample),
        policy=policy,
    )

    assert _error_counts(evaluated.report) == {
        ErrorKind.MISSED_OBJECT: 1,
        ErrorKind.TASK_DECISION_ERROR: 1,
        ErrorKind.WRONG_CLASS: 1,
    }
    assert _all_scope(evaluated.report).detection.wrong_class_prediction_count == 1


def test_hidden_task_is_not_scored_as_negative_and_cannot_hide_a_ground_truth_object() -> None:
    prediction_document = _result(people=[], artifact=_artifact()).model_dump(mode="python")
    people_task = next(
        item
        for item in prediction_document["task_results"]
        if item["task_id"] is WarehouseModelTask.PEOPLE
    )
    people_task["status"] = TaskResultStatus.NOT_OBSERVABLE
    people_task["reasons"] = ["OCCLUDED"]
    prediction = WarehouseModelResultV1.model_validate(prediction_document)
    hidden = _sample(
        result=prediction,
        objects=(),
        expected=ExpectedObservability.NOT_OBSERVABLE,
        slices=("hidden",),
    )
    corpus = _corpus(prediction, sample=hidden)

    evaluated = _evaluate(prediction, corpus=corpus)

    assert evaluated.report.outcome is EvaluationOutcome.INSUFFICIENT_EVIDENCE
    assert _all_scope(evaluated.report).detection.ground_truth_count == 0
    assert _all_scope(evaluated.report).decisions is not None
    assert _all_scope(evaluated.report).decisions.unsafe_decision_count == 0

    invalid_hidden = hidden.model_copy(
        update={
            "objects": (
                GroundTruthObject(
                    target_id="hidden-person",
                    class_id=CanonicalClass.PERSON,
                    box=PixelBox(x1=1.0, y1=1.0, x2=10.0, y2=20.0),
                ),
            )
        }
    )
    with pytest.raises(EvaluationError, match="hidden task"):
        _evaluate(prediction, corpus=_corpus(prediction, sample=invalid_hidden))


def test_not_observable_predictions_are_excluded_from_detection_accuracy() -> None:
    prediction_document = _result(artifact=_artifact()).model_dump(mode="python")
    people_task = next(
        item
        for item in prediction_document["task_results"]
        if item["task_id"] is WarehouseModelTask.PEOPLE
    )
    people_task["status"] = TaskResultStatus.PRODUCED
    people_task["reasons"] = []
    prediction = WarehouseModelResultV1.model_validate(prediction_document)
    hidden = _sample(
        result=prediction,
        objects=(),
        expected=ExpectedObservability.NOT_OBSERVABLE,
        slices=("hidden",),
    )

    evaluated = _evaluate(prediction, corpus=_corpus(prediction, sample=hidden))
    scope = _all_scope(evaluated.report)

    assert scope.detection.operating_prediction_count == 0
    assert scope.detection.not_observable_prediction_count == 1
    assert scope.decisions is not None
    assert scope.decisions.unsafe_decision_count == 1


def test_missing_critical_slice_cannot_be_overridden_by_passing_aggregate() -> None:
    prediction = _result(artifact=_artifact())

    evaluated = _evaluate(prediction, gates=_gates(scope_key="slice.night"))

    assert evaluated.report.outcome is EvaluationOutcome.INSUFFICIENT_EVIDENCE
    assert evaluated.report.gate_results[0].reason.value == "MISSING_SCOPE"


def test_release_gate_can_require_a_conservative_confidence_bound() -> None:
    prediction = _result(artifact=_artifact())
    gates = GatePolicyV1(
        policy_id="bounded-gate-policy",
        policy_version=1,
        metric_gates=(
            MetricGateV1(
                gate_id="bounded-recall",
                scope_key="all",
                metric_id=MetricId.RECALL,
                threshold=0.5,
                minimum_independent_groups=1,
                require_confidence_bound=True,
            ),
        ),
    )

    evaluated = _evaluate(prediction, gates=gates)

    assert evaluated.report.gate_results[0].observed_value is not None
    assert evaluated.report.gate_results[0].observed_value < 0.5
    assert evaluated.report.gate_results[0].outcome is EvaluationOutcome.FAIL

    wrong_bound = evaluated.report.model_dump(mode="python")
    recall = next(
        item for item in _all_scope(evaluated.report).metrics if item.metric_id is MetricId.RECALL
    )
    assert recall.upper_confidence_bound is not None
    wrong_bound["gate_results"][0].update(
        {
            "observed_value": recall.upper_confidence_bound,
            "outcome": EvaluationOutcome.PASS,
            "reason": "THRESHOLD_MET",
        }
    )
    wrong_bound["outcome"] = EvaluationOutcome.PASS
    with pytest.raises(ValidationError, match="metric and policy"):
        EvaluationReportV1.model_validate(wrong_bound)


def test_metric_gate_counts_only_groups_eligible_for_that_metric() -> None:
    first = _result(artifact=_artifact())
    second = _with_frame(
        _result(people=[], artifact=first.artifact),
        frame_index=13,
        timestamp_ms=2600,
    )
    first_sample = _sample(result=first)
    irrelevant_sample = _sample(result=second, objects=()).model_copy(
        update={
            "sample_id": "sample-two",
            "independent_group_sha256": _digest("group-two"),
        }
    )
    corpus = _corpus(first).model_copy(update={"samples": (first_sample, irrelevant_sample)})
    attempt = EvaluationAttemptV1(
        attempt_id="attempt-one",
        outcome=RunOutcome.SUCCEEDED,
        run=_run("attempt-one"),
        repeatability_group_id="repeatability-one",
        results=(
            PredictedSampleResult(sample_id="sample-one", result=first),
            PredictedSampleResult(sample_id="sample-two", result=second),
        ),
    )
    gates = GatePolicyV1(
        policy_id="eligible-group-policy",
        policy_version=1,
        metric_gates=(
            MetricGateV1(
                gate_id="two-recall-groups",
                scope_key="all",
                metric_id=MetricId.RECALL,
                threshold=0.5,
                minimum_independent_groups=2,
            ),
        ),
    )

    evaluated = _evaluate(first, corpus=corpus, attempts=(attempt,), gates=gates)

    recall = next(
        item for item in _all_scope(evaluated.report).metrics if item.metric_id is MetricId.RECALL
    )
    assert recall.independent_group_count == 1
    assert evaluated.report.gate_results[0].reason.value == "INSUFFICIENT_GROUPS"


def test_correlated_frames_do_not_receive_an_independent_trial_interval() -> None:
    first = _result(artifact=_artifact())
    second = _with_frame(first, frame_index=13, timestamp_ms=2600)
    second_sample = _sample(result=second).model_copy(update={"sample_id": "sample-two"})
    corpus = _corpus(first).model_copy(update={"samples": (_sample(result=first), second_sample)})
    attempt = EvaluationAttemptV1(
        attempt_id="attempt-one",
        outcome=RunOutcome.SUCCEEDED,
        run=_run("attempt-one"),
        repeatability_group_id="repeatability-one",
        results=(
            PredictedSampleResult(sample_id="sample-one", result=first),
            PredictedSampleResult(sample_id="sample-two", result=second),
        ),
    )
    gates = GatePolicyV1(
        policy_id="independent-bound-policy",
        policy_version=1,
        metric_gates=(
            MetricGateV1(
                gate_id="bounded-recall",
                scope_key="all",
                metric_id=MetricId.RECALL,
                threshold=0.5,
                minimum_independent_groups=1,
                require_confidence_bound=True,
            ),
        ),
    )

    evaluated = _evaluate(first, corpus=corpus, attempts=(attempt,), gates=gates)

    recall = next(
        item for item in _all_scope(evaluated.report).metrics if item.metric_id is MetricId.RECALL
    )
    assert recall.denominator == 2
    assert recall.independent_group_count == 1
    assert recall.lower_confidence_bound is None
    assert evaluated.report.gate_results[0].reason.value == "MISSING_CONFIDENCE_BOUND"


def test_integrity_contamination_forces_fail_even_when_metrics_pass() -> None:
    prediction = _result(artifact=_artifact())
    contaminated = _corpus(
        prediction,
        findings=(
            IntegrityFinding(
                finding=IntegrityFindingKind.DUPLICATE_LEAKAGE,
                affected_sample_count=1,
            ),
        ),
    )

    evaluated = _evaluate(prediction, corpus=contaminated)

    assert evaluated.report.outcome is EvaluationOutcome.FAIL
    assert evaluated.report.gate_results[0].outcome is EvaluationOutcome.PASS


def test_ppe_association_and_tracking_hooks_are_task_bounded() -> None:
    document = _fixture_document()
    prediction = WarehouseModelResultV1.model_validate(document)
    objects = (
        GroundTruthObject(
            target_id="target-person",
            class_id=CanonicalClass.PERSON,
            box=PixelBox(x1=160.0, y1=75.0, x2=360.0, y2=700.0),
        ),
        GroundTruthObject(
            target_id="target-hard-hat",
            class_id=CanonicalClass.HARD_HAT,
            box=PixelBox(x1=214.0, y1=82.0, x2=278.0, y2=146.0),
        ),
    )
    tasks = (
        WarehouseModelTask.PEOPLE,
        WarehouseModelTask.VISIBLE_PPE,
        WarehouseModelTask.PROCESS_LOCAL_TRACKING,
    )
    sample = _sample(
        result=prediction,
        objects=objects,
        tasks=tasks,
        associations=(
            GroundTruthPpeAssociation(
                association_id="target-association",
                person_target_id="target-person",
                item_target_id="target-hard-hat",
            ),
        ),
        regions=(
            GroundTruthPersonRegion(
                region_id="target-head-visibility",
                person_target_id="target-person",
                region=BodyRegion.HEAD,
                expected_visibility=VisibilityStatus.VISIBLE,
            ),
        ),
    )
    tracking_unit = TrackingEvaluationUnit(
        unit_id="tracking-unit-one",
        independent_group_sha256=_digest("group-one"),
        source_asset=_reference(ManifestKind.SOURCE_ASSET, "source-one"),
        sequence_id=prediction.frame.sequence_id,
        first_frame_index=0,
        last_frame_index=12,
        slice_ids=("day", "clear-view"),
        eligible_links=10,
        correct_links=9,
        ground_truth_tracks=1,
        id_switches=1,
        fragmentations=2,
    )
    policy = _policy(
        tasks=tasks,
        classes=(CanonicalClass.PERSON, CanonicalClass.HARD_HAT),
    )

    evaluated = _evaluate(
        prediction,
        corpus=_corpus(prediction, sample=sample, tracking_units=(tracking_unit,)),
        policy=policy,
    )
    scope = _all_scope(evaluated.report)

    assert scope.associations is not None
    assert scope.associations.true_positive_count == 1
    assert scope.ppe_visibility is not None
    assert scope.ppe_visibility.exact_match_count == 1
    assert scope.tracking is not None
    assert scope.tracking.correct_links == 9
    day_scope = next(item for item in evaluated.report.scopes if item.scope_key == "slice.day")
    assert day_scope.tracking is not None
    assert day_scope.tracking.correct_links == 9
    assert (
        next(
            item for item in scope.metrics if item.metric_id is MetricId.TRACK_ASSOCIATION_ACCURACY
        ).value
        == 0.9
    )
    fragmentation_rate = next(
        item for item in scope.metrics if item.metric_id is MetricId.TRACK_FRAGMENTATIONS_PER_TRACK
    )
    assert fragmentation_rate.value == 2.0
    assert fragmentation_rate.lower_confidence_bound is None

    with pytest.raises(EvaluationError, match="tracking units"):
        _evaluate(
            prediction,
            corpus=_corpus(prediction, sample=sample),
            policy=policy,
        )


def test_ppe_region_visibility_and_object_abstention_are_explicit() -> None:
    document = _fixture_document()
    document["person_regions"][0]["visibility"] = {
        "status": VisibilityStatus.NOT_OBSERVABLE.value,
        "reasons": ["OCCLUDED"],
    }
    prediction = WarehouseModelResultV1.model_validate(document)
    sample = _sample(
        result=prediction,
        objects=(
            GroundTruthObject(
                target_id="target-person",
                class_id=CanonicalClass.PERSON,
                box=PixelBox(x1=160.0, y1=75.0, x2=360.0, y2=700.0),
            ),
            GroundTruthObject(
                target_id="target-hard-hat",
                class_id=CanonicalClass.HARD_HAT,
                box=PixelBox(x1=214.0, y1=82.0, x2=278.0, y2=146.0),
            ),
        ),
        tasks=(WarehouseModelTask.PEOPLE, WarehouseModelTask.VISIBLE_PPE),
        associations=(
            GroundTruthPpeAssociation(
                association_id="target-association",
                person_target_id="target-person",
                item_target_id="target-hard-hat",
            ),
        ),
        regions=(
            GroundTruthPersonRegion(
                region_id="target-head-visibility",
                person_target_id="target-person",
                region=BodyRegion.HEAD,
                expected_visibility=VisibilityStatus.VISIBLE,
            ),
        ),
    )
    policy = _policy(
        tasks=(WarehouseModelTask.PEOPLE, WarehouseModelTask.VISIBLE_PPE),
        classes=(CanonicalClass.PERSON, CanonicalClass.HARD_HAT),
    )

    evaluated = _evaluate(
        prediction,
        corpus=_corpus(prediction, sample=sample),
        policy=policy,
    )
    scope = _all_scope(evaluated.report)

    assert scope.ppe_visibility is not None
    assert scope.ppe_visibility.mismatch_count == 1
    assert scope.ppe_visibility.false_not_observable_count == 1
    assert _error_counts(evaluated.report)[ErrorKind.PPE_VISIBILITY_MISMATCH] == 1

    uncertain_person = _person("obs-person")
    uncertain_person["uncertainty"] = {
        "status": "UNCERTAIN",
        "reasons": ["LOW_CONFIDENCE"],
    }
    uncertain_prediction = _result(
        people=[uncertain_person],
        artifact=_artifact(),
    )
    uncertain_evaluation = _evaluate(uncertain_prediction)
    uncertain_scope = _all_scope(uncertain_evaluation.report)
    object_abstention = next(
        item
        for item in uncertain_scope.metrics
        if item.metric_id is MetricId.OBJECT_CANDIDATE_ABSTENTION_RATE
    )
    assert uncertain_scope.detection.resolved_prediction_count == 0
    assert uncertain_scope.detection.uncertain_prediction_count == 1
    assert object_abstention.value == 1.0


def test_tracking_evaluation_units_must_not_overlap() -> None:
    prediction = _result(artifact=_artifact())
    first = TrackingEvaluationUnit(
        unit_id="unit-one",
        independent_group_sha256=_digest("tracking-one"),
        source_asset=_reference(ManifestKind.SOURCE_ASSET, "source-one"),
        sequence_id=prediction.frame.sequence_id,
        first_frame_index=0,
        last_frame_index=20,
        slice_ids=("day", "clear-view"),
        eligible_links=2,
        correct_links=2,
        ground_truth_tracks=1,
        id_switches=0,
        fragmentations=2,
    )
    second = first.model_copy(
        update={
            "unit_id": "unit-two",
            "first_frame_index": 20,
            "last_frame_index": 30,
        }
    )

    assert first.fragmentations == 2
    with pytest.raises(ValidationError, match="must not overlap"):
        EvaluationCorpusV1(
            corpus_id="overlapping-tracking-corpus",
            corpus_version=1,
            subject=_subject(artifact=prediction.artifact),
            samples=(_sample(result=prediction),),
            tracking_units=(first, second),
        )


def test_tracking_unit_must_bind_an_admitted_corpus_boundary() -> None:
    prediction = _result(artifact=_artifact())
    foreign = TrackingEvaluationUnit(
        unit_id="foreign-unit",
        independent_group_sha256=_digest("foreign-group"),
        source_asset=_reference(ManifestKind.SOURCE_ASSET, "foreign-source"),
        sequence_id="foreign-sequence",
        first_frame_index=0,
        last_frame_index=20,
        slice_ids=("foreign-slice",),
        eligible_links=2,
        correct_links=2,
        ground_truth_tracks=1,
        id_switches=0,
        fragmentations=0,
    )

    with pytest.raises(ValidationError, match="must link to an admitted corpus"):
        EvaluationCorpusV1(
            corpus_id="foreign-tracking-corpus",
            corpus_version=1,
            subject=_subject(artifact=prediction.artifact),
            samples=(_sample(result=prediction),),
            tracking_units=(foreign,),
        )

    with pytest.raises(ValidationError, match="positive frame span"):
        TrackingEvaluationUnit(
            unit_id="single-frame-unit",
            independent_group_sha256=_digest("group-one"),
            source_asset=_reference(ManifestKind.SOURCE_ASSET, "source-one"),
            sequence_id=prediction.frame.sequence_id,
            first_frame_index=12,
            last_frame_index=12,
            slice_ids=("day", "clear-view"),
            eligible_links=1,
            correct_links=1,
            ground_truth_tracks=1,
            id_switches=0,
            fragmentations=0,
        )

    second_result = _with_frame(prediction, frame_index=13, timestamp_ms=2600)
    second_sample = _sample(result=second_result).model_copy(
        update={
            "sample_id": "sample-two",
            "independent_group_sha256": _digest("group-two"),
        }
    )
    cross_group = TrackingEvaluationUnit(
        unit_id="cross-group-unit",
        independent_group_sha256=_digest("group-one"),
        source_asset=_reference(ManifestKind.SOURCE_ASSET, "source-one"),
        sequence_id=prediction.frame.sequence_id,
        first_frame_index=12,
        last_frame_index=13,
        slice_ids=("day", "clear-view"),
        eligible_links=1,
        correct_links=1,
        ground_truth_tracks=1,
        id_switches=0,
        fragmentations=0,
    )
    with pytest.raises(ValidationError, match="cannot span independent corpus groups"):
        EvaluationCorpusV1(
            corpus_id="cross-group-tracking-corpus",
            corpus_version=1,
            subject=_subject(artifact=prediction.artifact),
            samples=(_sample(result=prediction), second_sample),
            tracking_units=(cross_group,),
        )


def test_repeatability_requires_complete_successful_attempts_and_exact_predictions() -> None:
    prediction = _result(artifact=_artifact())
    repeatable = _policy(repeatability=2)
    same = _attempt(prediction, attempt_id="attempt-two")

    passed = _evaluate(
        prediction,
        policy=repeatable,
        attempts=(_attempt(prediction), same),
    )
    assert passed.report.repeatability.outcome is EvaluationOutcome.PASS

    changed = _attempt(
        _result(
            people=[_person("obs-person", score=0.90)],
            artifact=prediction.artifact,
        ),
        attempt_id="attempt-two",
    )
    failed = _evaluate(
        prediction,
        policy=repeatable,
        attempts=(_attempt(prediction), changed),
    )
    assert failed.report.repeatability.outcome is EvaluationOutcome.FAIL
    assert failed.report.outcome is EvaluationOutcome.FAIL


def test_failed_attempts_are_retained_without_becoming_selected() -> None:
    prediction = _result(artifact=_artifact())
    failed = EvaluationAttemptV1(
        attempt_id="attempt-failed",
        outcome=RunOutcome.FAILED,
        run=_run(
            "attempt-failed",
            outcome=RunOutcome.FAILED,
            failure_code="runner-failed",
        ),
        failure_code="runner-failed",
    )

    evaluated = _evaluate(
        prediction,
        attempts=(failed, _attempt(prediction)),
    )

    assert tuple(item.attempt_id for item in evaluated.report.attempts) == (
        "attempt-failed",
        "attempt-one",
    )
    failed_summary = evaluated.report.attempts[0]
    assert failed_summary.predictions is None
    assert failed_summary.failure_code == "runner-failed"


def test_baseline_comparison_allows_a_different_model_over_the_same_corpus() -> None:
    baseline_prediction = _result(artifact=_artifact("baseline-model"))
    baseline = QualifiedBaselineV1(
        report=_evaluate(baseline_prediction).report,
        qualification=_record("approved-baseline-selection"),
    )
    candidate_artifact = _artifact("candidate-model")
    candidate_prediction = _result(
        people=[],
        artifact=candidate_artifact,
    )
    regression = RegressionRequirementV1(
        regression_id="recall-regression",
        scope_key="all",
        metric_id=MetricId.RECALL,
        maximum_degradation=0.1,
        minimum_independent_groups=1,
    )

    evaluated = _evaluate(
        candidate_prediction,
        corpus=_corpus(
            candidate_prediction,
            subject=_subject(artifact=candidate_artifact),
        ),
        gates=_gates(regression=regression),
        baseline=baseline,
    )

    assert evaluated.report.regression_results[0].reason.value == "REGRESSION_EXCEEDED"
    assert evaluated.report.regression_results[0].outcome is EvaluationOutcome.FAIL


def test_error_artifact_has_a_typed_header_even_when_there_are_no_errors() -> None:
    prediction = _result(artifact=_artifact())

    evaluated = _evaluate(prediction)
    records = [json.loads(line) for line in evaluated.error_detail_artifact.payload.splitlines()]

    assert records == [
        {
            "corpus": evaluated.report.corpus.model_dump(mode="json"),
            "error_count": 0,
            "record_type": "evaluation-error-header",
            "schema_version": 1,
            "selected_predictions": evaluated.report.selected_predictions.model_dump(mode="json"),
        }
    ]


def test_exclusions_remain_visible_without_entering_metric_denominators() -> None:
    prediction = _result(artifact=_artifact())
    base = _corpus(prediction)
    excluded = EvaluationExclusion(
        sample_id="excluded-one",
        independent_group_sha256=_digest("excluded-group"),
        source_asset=_reference(ManifestKind.SOURCE_ASSET, "source-two"),
        reason=ExclusionReason.HIDDEN_LABEL,
    )
    corpus = base.model_copy(update={"exclusions": (excluded,)})

    evaluated = _evaluate(prediction, corpus=corpus)

    assert evaluated.report.excluded_sample_count == 1
    assert evaluated.report.exclusion_counts[0].reason is ExclusionReason.HIDDEN_LABEL
    assert _all_scope(evaluated.report).detection.frame_count == 1


def test_report_parser_rejects_future_versions_and_mutated_outcomes() -> None:
    prediction = _result(artifact=_artifact())
    report = _evaluate(prediction).report
    assert EvaluationReportV1.from_json(report.canonical_bytes()) == report

    document = report.model_dump(mode="json")
    document["schema_version"] = 2
    with pytest.raises(UnsupportedEvaluationReportVersion):
        EvaluationReportV1.from_json(json.dumps(document))

    document = report.model_dump(mode="python")
    document["outcome"] = EvaluationOutcome.FAIL
    with pytest.raises(ValidationError, match="outcome does not match"):
        EvaluationReportV1.model_validate(document)


def test_report_parser_rejects_contradictory_counts_gates_and_repeatability() -> None:
    report = _evaluate(_result(artifact=_artifact())).report

    changed_counts = report.model_dump(mode="python")
    all_scope = next(item for item in changed_counts["scopes"] if item["scope_key"] == "all")
    all_scope["detection"].update(
        {
            "true_positive_count": 0,
            "false_positive_count": 1,
            "false_negative_count": 1,
            "generic_false_positive_count": 1,
        }
    )
    with pytest.raises(ValidationError, match="metric does not match"):
        EvaluationReportV1.model_validate(changed_counts)

    false_pass = report.model_dump(mode="python")
    false_pass["gate_results"][0]["observed_value"] = 0.0
    with pytest.raises(ValidationError, match="gate outcome does not match"):
        EvaluationReportV1.model_validate(false_pass)

    false_repeatability = report.model_dump(mode="python")
    false_repeatability["repeatability"].update(
        {
            "successful_attempt_count": 0,
            "distinct_prediction_digest_count": 0,
            "outcome": EvaluationOutcome.PASS,
        }
    )
    with pytest.raises(ValidationError, match="repeatability outcome does not match"):
        EvaluationReportV1.model_validate(false_repeatability)


def test_attempt_and_manifest_bind_the_selected_exact_run() -> None:
    prediction = _result(artifact=_artifact())
    with pytest.raises(ValidationError, match="outcome must match"):
        EvaluationAttemptV1(
            attempt_id="attempt-one",
            outcome=RunOutcome.SUCCEEDED,
            run=_run(
                "stable-run",
                outcome=RunOutcome.FAILED,
                failure_code="runner-failed",
            ),
            results=(PredictedSampleResult(sample_id="sample-one", result=prediction),),
        )

    evaluated = _evaluate(prediction)
    with pytest.raises(EvaluationError, match="selected attempt's exact run"):
        build_evaluation_run_manifest(
            result=evaluated,
            run=_run("unrelated-successful-run"),
        )


def test_retry_attempts_use_the_run_id_and_attempt_number_pair() -> None:
    prediction = _result(artifact=_artifact())
    first = EvaluationAttemptV1(
        attempt_id="evaluation-record-one",
        outcome=RunOutcome.FAILED,
        run=_run(
            "stable-evaluation-run",
            attempt=1,
            outcome=RunOutcome.FAILED,
            failure_code="runner-failed",
        ),
        failure_code="runner-failed",
    )
    second = EvaluationAttemptV1(
        attempt_id="evaluation-record-two",
        outcome=RunOutcome.SUCCEEDED,
        run=_run("stable-evaluation-run", attempt=2),
        results=(PredictedSampleResult(sample_id="sample-one", result=prediction),),
    )

    evaluated = evaluate_model_predictions(
        report_id="retry-report",
        report_version=1,
        corpus=_corpus(prediction),
        measurement_policy=_policy(),
        gate_policy=_gates(),
        attempts=(first, second),
        selected_attempt_id="evaluation-record-two",
    )

    assert tuple((item.run.run_id, item.run.attempt) for item in evaluated.report.attempts) == (
        ("stable-evaluation-run", 1),
        ("stable-evaluation-run", 2),
    )


def test_regression_requires_an_explicitly_qualified_baseline() -> None:
    baseline_prediction = _result(artifact=_artifact("baseline-model"))
    raw_baseline = _evaluate(baseline_prediction).report
    candidate_artifact = _artifact("candidate-model")
    candidate_prediction = _result(artifact=candidate_artifact)
    regression = RegressionRequirementV1(
        regression_id="qualified-baseline-only",
        scope_key="all",
        metric_id=MetricId.RECALL,
        maximum_degradation=0.1,
        minimum_independent_groups=1,
    )

    with pytest.raises(EvaluationError, match="evaluation input is invalid"):
        _evaluate(
            candidate_prediction,
            corpus=_corpus(
                candidate_prediction,
                subject=_subject(artifact=candidate_artifact),
            ),
            gates=_gates(regression=regression),
            baseline=cast(Any, raw_baseline),
        )


def test_regression_requires_metric_groups_and_requested_confidence_bounds() -> None:
    baseline_artifact = _artifact("baseline-model")
    baseline_first = _result(artifact=baseline_artifact)
    baseline_second = _with_frame(baseline_first, frame_index=13, timestamp_ms=2600)
    first_sample = _sample(result=baseline_first)
    second_sample = _sample(result=baseline_second).model_copy(update={"sample_id": "sample-two"})
    baseline_corpus = _corpus(baseline_first).model_copy(
        update={"samples": (first_sample, second_sample)}
    )
    baseline_attempt = EvaluationAttemptV1(
        attempt_id="attempt-one",
        outcome=RunOutcome.SUCCEEDED,
        run=_run("attempt-one"),
        repeatability_group_id="repeatability-one",
        results=(
            PredictedSampleResult(sample_id="sample-one", result=baseline_first),
            PredictedSampleResult(sample_id="sample-two", result=baseline_second),
        ),
    )
    baseline = QualifiedBaselineV1(
        report=_evaluate(
            baseline_first,
            corpus=baseline_corpus,
            attempts=(baseline_attempt,),
        ).report,
        qualification=_record("approved-correlated-baseline"),
    )

    candidate_artifact = _artifact("candidate-model")
    candidate_first = _result(artifact=candidate_artifact)
    candidate_second = _with_frame(candidate_first, frame_index=13, timestamp_ms=2600)
    candidate_corpus = baseline_corpus.model_copy(
        update={"subject": _subject(artifact=candidate_artifact)}
    )
    candidate_attempt = EvaluationAttemptV1(
        attempt_id="attempt-one",
        outcome=RunOutcome.SUCCEEDED,
        run=_run("attempt-one"),
        repeatability_group_id="repeatability-one",
        results=(
            PredictedSampleResult(sample_id="sample-one", result=candidate_first),
            PredictedSampleResult(sample_id="sample-two", result=candidate_second),
        ),
    )
    gates = GatePolicyV1(
        policy_id="regression-evidence-policy",
        policy_version=1,
        regression_requirements=(
            RegressionRequirementV1(
                regression_id="minimum-recall-groups",
                scope_key="all",
                metric_id=MetricId.RECALL,
                maximum_degradation=0.0,
                minimum_independent_groups=2,
            ),
            RegressionRequirementV1(
                regression_id="bounded-recall-regression",
                scope_key="all",
                metric_id=MetricId.RECALL,
                maximum_degradation=0.0,
                minimum_independent_groups=1,
                require_confidence_bound=True,
            ),
        ),
    )

    evaluated = _evaluate(
        candidate_first,
        corpus=candidate_corpus,
        attempts=(candidate_attempt,),
        gates=gates,
        baseline=baseline,
    )

    assert {item.reason.value for item in evaluated.report.regression_results} == {
        "INSUFFICIENT_GROUPS",
        "MISSING_CONFIDENCE_BOUND",
    }
    assert evaluated.report.outcome is EvaluationOutcome.INSUFFICIENT_EVIDENCE


def test_manifest_semantic_replay_rejects_forged_result_count_and_regression() -> None:
    prediction = _result(artifact=_artifact())
    evaluated = _evaluate(prediction)
    wrong_count_document = evaluated.report.model_dump(mode="python")
    selected = next(item for item in wrong_count_document["attempts"] if item["selected"])
    selected["result_count"] = 2
    wrong_count_report = EvaluationReportV1.model_validate(wrong_count_document)
    wrong_count_result = replace(
        evaluated,
        report=wrong_count_report,
        report_artifact=_report_artifact(wrong_count_report),
    )
    with pytest.raises(EvaluationError, match="result count"):
        build_evaluation_run_manifest(
            result=wrong_count_result,
            run=_run("attempt-one"),
        )

    baseline_prediction = _result(artifact=_artifact("baseline-model"))
    baseline = QualifiedBaselineV1(
        report=_evaluate(baseline_prediction).report,
        qualification=_record("qualified-baseline"),
    )
    candidate_artifact = _artifact("candidate-model")
    candidate_prediction = _result(people=[], artifact=candidate_artifact)
    regression_policy = GatePolicyV1(
        policy_id="regression-only-policy",
        policy_version=1,
        regression_requirements=(
            RegressionRequirementV1(
                regression_id="recall-regression",
                scope_key="all",
                metric_id=MetricId.RECALL,
                maximum_degradation=0.1,
                minimum_independent_groups=1,
            ),
        ),
    )
    regression_evaluation = _evaluate(
        candidate_prediction,
        corpus=_corpus(
            candidate_prediction,
            subject=_subject(artifact=candidate_artifact),
        ),
        gates=regression_policy,
        baseline=baseline,
    )
    assert regression_evaluation.report.outcome is EvaluationOutcome.FAIL
    forged_document = regression_evaluation.report.model_dump(mode="python")
    forged_document["regression_results"][0].update(
        {
            "baseline_value": 0.0,
            "candidate_value": 0.0,
            "degradation": 0.0,
            "outcome": EvaluationOutcome.PASS,
            "reason": "WITHIN_TOLERANCE",
        }
    )
    forged_document["outcome"] = EvaluationOutcome.PASS
    forged_report = EvaluationReportV1.model_validate(forged_document)
    forged_result = replace(
        regression_evaluation,
        report=forged_report,
        report_artifact=_report_artifact(forged_report),
    )

    with pytest.raises(EvaluationError, match="replayed report artifact"):
        build_evaluation_run_manifest(
            result=forged_result,
            run=_run("attempt-one"),
        )


def test_blind_final_partition_requires_the_custodian_interface() -> None:
    prediction = _result(artifact=_artifact())
    blind = _corpus(prediction, partition=DatasetPartition.BLIND_FINAL_TEST)

    with pytest.raises(BlindEvaluationAccessError):
        _evaluate(prediction, corpus=blind)

    evaluated = _evaluate(
        prediction,
        corpus=blind,
        access_role=EvaluationAccessRole.BLIND_FINAL_CUSTODIAN,
    )
    assert evaluated.report.subject.partition is DatasetPartition.BLIND_FINAL_TEST


def test_subject_frame_and_successful_coverage_must_match_exactly() -> None:
    prediction = _result(artifact=_artifact())
    wrong_artifact = _result(artifact=_artifact("other-model"))
    with pytest.raises(EvaluationError, match="evaluation artifact"):
        _evaluate(
            prediction,
            attempts=(_attempt(wrong_artifact),),
        )

    missing = EvaluationAttemptV1(
        attempt_id="attempt-one",
        outcome=RunOutcome.SUCCEEDED,
        run=_run("attempt-one"),
        repeatability_group_id="repeatability-one",
        results=(PredictedSampleResult(sample_id="sample-one", result=prediction),),
    )
    second_sample = _sample(result=prediction).model_copy(
        update={
            "sample_id": "sample-two",
            "independent_group_sha256": _digest("group-two"),
            "frame": prediction.frame.model_copy(update={"frame_index": 13, "timestamp_ms": 2600}),
        }
    )
    corpus = _corpus(prediction).model_copy(
        update={"samples": (_sample(result=prediction), second_sample)}
    )
    with pytest.raises(EvaluationError, match="cover every included sample"):
        _evaluate(prediction, corpus=corpus, attempts=(missing,))


def test_completed_report_binds_to_the_p4_003_evaluation_manifest() -> None:
    prediction = _result(artifact=_artifact())
    evaluated = _evaluate(prediction)
    run = _run("attempt-one")

    manifest = build_evaluation_run_manifest(result=evaluated, run=run)

    assert manifest.body.manifest_kind is ManifestKind.EVALUATION_RUN
    assert manifest.body.model_dump(mode="python")["predictions"] == (
        evaluated.report.selected_predictions.model_dump(mode="python")
    )
    assert manifest.body.model_dump(mode="python")["report"] == (
        evaluated.report_artifact.identity.model_dump(mode="python")
    )


def test_evaluator_has_no_framework_network_media_or_rule_runtime_dependency() -> None:
    module_path = Path(__file__).parents[2] / "src/warehouse_vpc/modeling/evaluation.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imports = {
        name
        for node in ast.walk(tree)
        for name in ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
    }
    imports.update(
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    )

    forbidden = {
        "boto3",
        "cv2",
        "httpx",
        "requests",
        "torch",
        "ultralytics",
        "urllib",
        "warehouse_vpc.evidence",
        "warehouse_vpc.ingestion",
        "warehouse_vpc.vpd",
    }
    assert imports.isdisjoint(forbidden)
