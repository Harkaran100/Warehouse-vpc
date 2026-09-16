from __future__ import annotations

import ast
import errno
import hashlib
import importlib.abc
import importlib.metadata
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from threading import Barrier
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import ValidationError

import warehouse_vpc.modeling.development_evaluation_preflight as preflight
import warehouse_vpc.modeling.development_evaluation_runner as runner
from warehouse_vpc.modeling.development_evaluation import (
    CRITICAL_SLICE_IDS,
    INSUFFICIENCY_REASONS,
    P4_013_RUNNER_SHA256,
    P4_014_RUNNER_SHA256,
    REPORTING_DIMENSIONS,
    SUPPORTED_CLASSES,
    AttemptOutcome,
    P4014AActionProposalV1,
    P4014AAttemptRecordV1,
    P4014AAttemptReservationV1,
    P4014AQualificationReportV1,
    QualificationStatus,
    UnderlyingTruthState,
    build_p4_014a_action_proposal,
    build_p4_014a_insufficiency_report,
)
from warehouse_vpc.modeling.final_data_disposition import (
    ArtifactIdentityV1,
    EvidenceDisposition,
    P4013DispositionReportV1,
    _current_p4_013_disposition_template,
)
from warehouse_vpc.modeling.gate_packet import (
    P4014GatePacketV1,
    build_proposed_p4_014_gate_packet,
)
from warehouse_vpc.modeling.intake import ModelingWorkspace

_COMMIT = "b" * 40
_RUNNER = "a" * 64


def _cli_module() -> ModuleType:
    root = Path(__file__).resolve().parents[2]
    path = root / "scripts" / "phase4_qualify_development_evaluation.py"
    spec = importlib.util.spec_from_file_location("p4_014a_test_cli", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _disposition() -> P4013DispositionReportV1:
    return _current_p4_013_disposition_template(P4_013_RUNNER_SHA256)


def _gate_packet() -> P4014GatePacketV1:
    return build_proposed_p4_014_gate_packet(
        _disposition(), gate_packet_runner_sha256=P4_014_RUNNER_SHA256
    )


def _proposal() -> P4014AActionProposalV1:
    return build_p4_014a_action_proposal(
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
    )


def _report(attempt_number: int = 1) -> P4014AQualificationReportV1:
    proposal = _proposal()
    return build_p4_014a_insufficiency_report(
        _disposition(),
        _gate_packet(),
        proposal,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        attempt_number=attempt_number,
    )


def _attempt(report: P4014AQualificationReportV1, number: int = 1) -> P4014AAttemptRecordV1:
    return P4014AAttemptRecordV1(
        attempt_number=number,
        approved_action_proposal_sha256=report.bindings.approved_action_proposal.sha256,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.DERIVED,
        report=ArtifactIdentityV1(
            sha256=report.content_digest,
            byte_size=len(report.canonical_bytes()),
        ),
    )


def _workspace(root: Path) -> ModelingWorkspace:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    paths = {
        name: root / name
        for name in ("incoming", "quarantine", "admitted", "derived", "splits", "runs", "releases")
    }
    for path in paths.values():
        path.mkdir(mode=0o700)
        path.chmod(0o700)
    return ModelingWorkspace(
        repository_root=root,
        root=root,
        incoming=paths["incoming"],
        quarantine=paths["quarantine"],
        admitted=paths["admitted"],
        derived=paths["derived"],
        splits=paths["splits"],
        runs=paths["runs"],
        releases=paths["releases"],
        storage_volume=root,
        storage_device_id=root.stat().st_dev,
    )


def test_current_report_is_complete_insufficiency_and_non_authorizing() -> None:
    report = _report()

    assert report.disposition is EvidenceDisposition.INSUFFICIENT_EVIDENCE
    assert report.evidence_universe.record_count == 28_411
    assert report.evidence_universe.media_record_count == 28_401
    assert report.evidence_universe.annotation_only_record_count == 10
    assert report.evidence_universe.positive_only_candidate_count == 17_870
    assert report.evidence_universe.unknown_target_completeness_record_count == 28_411
    assert report.evidence_universe.qualified_complete_evaluation_record_count == 0
    assert report.evidence_universe.actual_independent_group_count is UnderlyingTruthState.UNKNOWN
    assert report.evidence_universe.target_absence_truth is UnderlyingTruthState.UNKNOWN
    assert report.evidence_universe.not_observable_truth is UnderlyingTruthState.NOT_PROVIDED
    assert report.evidence_universe.missing_target_labels_may_mean_absent is False
    assert report.evidence_universe.unknown_completeness_negative_supervision_allowed is False
    assert report.qualified_development_evaluation_manifest is None
    assert report.minimum_hard_negative_group_count == 50
    assert report.minimum_hard_negative_frame_count == 18_000
    assert report.minimum_hard_negative_duration_milliseconds == 7_200_000
    assert report.minimum_hard_lookalike_category_count == 5
    assert report.qualified_hard_negative_frame_count == 0
    assert report.baseline_evaluation_authorized is False
    assert report.p4_014b_execution_authorized is False
    assert report.training_authorized is False
    assert all(value is False for value in report.authorization.model_dump(mode="python").values())


def test_report_enumerates_exact_class_slice_and_dimension_boundaries() -> None:
    report = _report()

    assert tuple(item.class_id for item in report.class_evidence) == SUPPORTED_CLASSES
    assert len(report.critical_slice_evidence) == 50
    assert tuple(sorted({item.slice_id for item in report.critical_slice_evidence})) == (
        CRITICAL_SLICE_IDS
    )
    assert sum(item.metric.value == "RECALL" for item in report.critical_slice_evidence) == 38
    assert (
        sum(
            item.metric.value == "NEGATIVE_FRAME_FALSE_POSITIVE_RATE"
            for item in report.critical_slice_evidence
        )
        == 12
    )
    assert tuple(item.dimension_id for item in report.reporting_dimensions) == (
        REPORTING_DIMENSIONS
    )
    assert all(item.eligible_cell_count is None for item in report.reporting_dimensions)
    assert all(
        item.class_applicability is UnderlyingTruthState.UNKNOWN
        and item.value_catalog is UnderlyingTruthState.NOT_PROVIDED
        and item.minimum_independent_groups_per_eligible_cell == 30
        and item.minimum_eligible_trials_per_eligible_cell == 40
        and item.qualified_cell_count == 0
        for item in report.reporting_dimensions
    )
    assert report.insufficiency_reasons == INSUFFICIENCY_REASONS


def test_class_rows_preserve_detection_decision_and_ppe_minima() -> None:
    report = _report()
    by_class = {item.class_id.value: item for item in report.class_evidence}

    assert (
        by_class["person"].minimum_independent_groups,
        by_class["person"].minimum_truth_objects,
    ) == (
        75,
        100,
    )
    assert by_class["cart"].minimum_independent_groups == 50
    assert by_class["hard-hat"].minimum_truth_objects == 75
    assert all(
        item.minimum_task_decision_independent_groups == 75 for item in report.class_evidence
    )
    assert all(item.minimum_task_decision_cases == 100 for item in report.class_evidence)
    assert all(
        item.minimum_task_decision_not_observable_cases == 50 for item in report.class_evidence
    )
    ppe = {
        "eye-protection",
        "hard-hat",
        "high-visibility-garment",
        "protective-gloves",
        "safety-footwear",
    }
    for class_id, item in by_class.items():
        expected = (75, 100, 50) if class_id in ppe else (None, None, None)
        assert (
            item.minimum_ppe_independent_groups,
            item.minimum_ppe_association_trials,
            item.minimum_ppe_not_observable_trials,
        ) == expected
        assert item.prediction_evidence is UnderlyingTruthState.NOT_EXECUTED
        assert item.status is QualificationStatus.INSUFFICIENT_EVIDENCE


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("class_evidence", "task_id", "T4-01"),
        ("class_evidence", "minimum_independent_groups", 1),
        ("class_evidence", "minimum_task_decision_cases", 1),
        ("critical_slice_evidence", "task_id", "T4-05"),
        ("critical_slice_evidence", "metric", "PRECISION"),
        ("critical_slice_evidence", "direction", "MAXIMUM"),
        ("critical_slice_evidence", "threshold_basis_points", 1),
        ("critical_slice_evidence", "minimum_eligible_trials", 1),
        ("reporting_dimensions", "dimension_id", "lighting"),
    ],
)
def test_full_gate_rows_cannot_be_forged(section: str, field: str, value: object) -> None:
    payload = _report().model_dump(mode="json")
    rows = payload[section]
    assert isinstance(rows, list) and isinstance(rows[0], dict)
    rows[0][field] = value

    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(payload)


def test_zero_unknown_and_missing_label_semantics_cannot_be_relaxed() -> None:
    payload = _report().model_dump(mode="json")
    universe = payload["evidence_universe"]
    assert isinstance(universe, dict)
    universe["actual_independent_group_count"] = 0
    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(payload)

    payload = _report().model_dump(mode="json")
    classes = payload["class_evidence"]
    assert isinstance(classes, list) and isinstance(classes[0], dict)
    classes[0]["prediction_evidence"] = 0
    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(payload)

    payload = _report().model_dump(mode="json")
    universe = payload["evidence_universe"]
    assert isinstance(universe, dict)
    universe["missing_target_labels_may_mean_absent"] = True
    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("baseline_evaluation_authorized", True),
        ("p4_014b_execution_authorized", True),
        ("training_authorized", True),
        ("qualified_development_evaluation_manifest", {"sha256": "0" * 64}),
        ("disposition", "QUALIFIED"),
    ],
)
def test_insufficiency_report_cannot_claim_authority_or_qualification(
    field: str, value: object
) -> None:
    payload = _report().model_dump(mode="json")
    payload[field] = value
    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(payload)


def test_canonical_round_trip_duplicate_keys_and_nested_forgery() -> None:
    proposal = _proposal()
    report = _report()
    attempt = _attempt(report)

    assert P4014AActionProposalV1.from_json(proposal.canonical_bytes()) == proposal
    assert P4014AQualificationReportV1.from_json(report.canonical_bytes()) == report
    assert P4014AAttemptRecordV1.from_json(attempt.canonical_bytes()) == attempt
    reservation = P4014AAttemptReservationV1(
        attempt_number=1,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
    )
    assert P4014AAttemptReservationV1.from_json(reservation.canonical_bytes()) == reservation
    with pytest.raises(ValueError, match="canonical"):
        P4014AQualificationReportV1.from_json(json.dumps(report.model_dump(mode="json")))
    with pytest.raises(ValueError):
        P4014AQualificationReportV1.from_json(
            report.canonical_bytes().replace(
                b'"schema_version":1', b'"schema_version":1,"schema_version":1', 1
            )
        )
    forged = report.model_copy(
        update={
            "evidence_universe": report.evidence_universe.model_copy(
                update={"qualified_complete_evaluation_record_count": 1}
            )
        }
    )
    with pytest.raises(ValidationError):
        forged.canonical_bytes()

    forged_proposal = proposal.model_copy(
        update={
            "authorization": proposal.authorization.model_copy(update={"training_authorized": True})
        }
    )
    with pytest.raises(ValidationError):
        forged_proposal.canonical_bytes()

    forged_binding = report.model_dump(mode="json")
    forged_binding["bindings"]["approved_action_proposal"]["byte_size"] = 1
    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(forged_binding)


def test_report_contains_no_protected_member_detail() -> None:
    raw = _report().canonical_bytes()
    for forbidden in (
        b'"path"',
        b'"sample_id"',
        b'"member_id"',
        b'"media_sha256"',
        b'"annotation_sha256"',
        b'"timestamp"',
    ):
        assert forbidden not in raw


@pytest.mark.parametrize("value", [True, "28411", 28_411.0])
def test_counts_reject_coercion(value: object) -> None:
    payload = _report().model_dump(mode="json")
    universe = payload["evidence_universe"]
    assert isinstance(universe, dict)
    universe["record_count"] = value
    with pytest.raises(ValidationError):
        P4014AQualificationReportV1.model_validate(payload)


def test_exact_upstream_evidence_is_required() -> None:
    proposal = _proposal()
    disposition = _disposition().model_copy(update={"training_authorized": True})
    with pytest.raises((ValidationError, ValueError)):
        build_p4_014a_insufficiency_report(
            disposition,
            _gate_packet(),
            proposal,
            approved_action_proposal_sha256=proposal.content_digest,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )

    with pytest.raises(ValueError, match="approved proposal"):
        build_p4_014a_insufficiency_report(
            _disposition(),
            _gate_packet(),
            proposal,
            approved_action_proposal_sha256="0" * 64,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )


def test_stable_owned_read_rejects_wrong_mode_redirects_and_hardlinks(tmp_path: Path) -> None:
    source = tmp_path / "evidence.json"
    source.write_bytes(b"evidence")
    source.chmod(0o600)
    assert runner._stable_owned_bytes(source, expected_size=8, label="test") == b"evidence"

    alias = tmp_path / "alias.json"
    os.link(source, alias)
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="unsafe"):
        runner._stable_owned_bytes(source, expected_size=8, label="test")
    alias.unlink()
    source.chmod(0o640)
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="unsafe"):
        runner._stable_owned_bytes(source, expected_size=8, label="test")

    source.unlink()
    target = tmp_path / "target.json"
    target.write_bytes(b"evidence")
    target.chmod(0o600)
    source.symlink_to(target)
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="unavailable"):
        runner._stable_owned_bytes(source, expected_size=8, label="test")


def test_build_verified_report_reads_only_two_exact_aggregates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    for directory, prefix, artifact in (
        ("p4-013-final-data-disposition", "report", _disposition()),
        ("p4-014-gates", "packet", _gate_packet()),
    ):
        root = workspace.runs / directory
        root.mkdir(mode=0o700)
        root.chmod(0o700)
        payload = artifact.canonical_bytes()
        path = root / f"{prefix}-{hashlib.sha256(payload).hexdigest()}.json"
        path.write_bytes(payload)
        path.chmod(0o600)
    monkeypatch.setattr(runner, "development_evaluation_runner_digest", lambda _root: _RUNNER)
    monkeypatch.setattr(runner, "_require_committed_runner_state", lambda _root, _commit: None)
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    proposal = _proposal()

    report = runner.build_verified_p4_014a_report(
        repository_root=tmp_path,
        storage_volume=tmp_path,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        attempt_number=1,
    )
    assert report == _report()

    p4014 = next((workspace.runs / "p4-014-gates").iterdir())
    p4014.write_bytes(p4014.read_bytes()[:-1] + b"0")
    p4014.chmod(0o600)
    with pytest.raises(runner.DevelopmentEvaluationRunnerError):
        runner.build_verified_p4_014a_report(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal.content_digest,
            execution_repository_commit=_COMMIT,
            attempt_number=1,
        )


def test_qualification_loader_is_invoked_for_exactly_two_aggregate_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    observed: list[tuple[str, str, str, int]] = []
    payloads = {
        "p4-013-final-data-disposition": _disposition().canonical_bytes(),
        "p4-014-gates": _gate_packet().canonical_bytes(),
    }

    def load_exact(
        _workspace_value: ModelingWorkspace,
        *,
        directory: str,
        prefix: str,
        identity: ArtifactIdentityV1,
        label: str,
    ) -> bytes:
        del label
        observed.append((directory, prefix, identity.sha256, identity.byte_size))
        return payloads[directory]

    monkeypatch.setattr(runner, "development_evaluation_runner_digest", lambda _root: _RUNNER)
    monkeypatch.setattr(runner, "_require_committed_runner_state", lambda _root, _commit: None)
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_load_exact_input", load_exact)
    proposal = _proposal()

    runner.build_verified_p4_014a_report(
        repository_root=tmp_path,
        storage_volume=tmp_path,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        attempt_number=1,
    )

    assert observed == [
        (
            "p4-013-final-data-disposition",
            "report",
            "7a6c3a9495a34dacfc14e9db6fd87a01908235733f8915d00bde2fc98012e599",
            6_523,
        ),
        (
            "p4-014-gates",
            "packet",
            "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d",
            18_698,
        ),
    ]


def test_unapproved_proposal_cannot_claim_or_consume_an_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "development_evaluation_runner_digest", lambda _root: _RUNNER)
    monkeypatch.setattr(runner, "_require_committed_runner_state", lambda _root, _commit: None)
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)

    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="approval"):
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256="0" * 64,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
    assert not (workspace.runs / "p4-014a-development-evaluation").exists()


def test_runner_digest_binds_runtime_identity_and_every_project_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve(strict=True)
    paths = (Path("pyproject.toml"), Path("src/warehouse_vpc/example.py"))
    monkeypatch.setattr(
        preflight,
        "canonical_repository_root",
        lambda _root: root,
    )
    monkeypatch.setattr(
        preflight,
        "_runner_source_paths",
        lambda _root: tuple(PurePosixPath(path.as_posix()) for path in paths),
    )
    monkeypatch.setattr(
        preflight,
        "_runner_file",
        lambda _root, path: f"source:{path}".encode(),
    )
    monkeypatch.setattr(preflight, "_runtime_identity_bytes", lambda _root: b"runtime-one")
    first = preflight.development_evaluation_runner_digest(root)
    monkeypatch.setattr(preflight, "_runtime_identity_bytes", lambda _root: b"runtime-two")
    assert preflight.development_evaluation_runner_digest(root) != first


def test_runtime_identity_binds_every_imported_dependency_manifest() -> None:
    root = Path(__file__).resolve().parents[2]
    payload = json.loads(preflight._runtime_identity_bytes(root))
    dependencies = payload["dependency-versions"]

    assert tuple(item["name"] for item in dependencies) == (
        "annotated-types",
        "psutil",
        "pydantic",
        "pydantic-core",
        "PyYAML",
        "rfc8785",
        "typing-extensions",
        "typing-inspection",
    )
    assert all(item["manifest-byte-size"] > 0 for item in dependencies)
    assert all(len(item["manifest-sha256"]) == 64 for item in dependencies)
    assert all(item["content-byte-size"] >= 0 for item in dependencies)
    assert all(item["content-file-count"] > 0 for item in dependencies)
    assert all(len(item["content-sha256"]) == 64 for item in dependencies)
    assert payload["dependency-import-surface"]["entry-count"] > 0
    assert len(payload["dependency-import-surface"]["sha256"]) == 64
    assert payload["bootstrap-sys-path"] == preflight._bootstrap_sys_path()
    assert all(not value.endswith(".zip") for value in payload["bootstrap-sys-path"])
    assert payload["standard-library"]["file-count"] > 0
    assert payload["standard-library"]["byte-size"] > 0
    assert len(payload["standard-library"]["sha256"]) == 64


def test_persistence_is_owner_only_idempotent_conflict_safe_and_attempt_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    report = _report()
    attempt = _attempt(report)

    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="in progress"):
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )

    first = runner.persist_p4_014a_attempt_and_report(
        report, attempt, repository_root=tmp_path, storage_volume=tmp_path
    )
    second = runner.persist_p4_014a_attempt_and_report(
        report, attempt, repository_root=tmp_path, storage_volume=tmp_path
    )
    assert first == second
    assert first.report_path.stat().st_mode & 0o777 == 0o600
    assert first.attempt_path.stat().st_mode & 0o777 == 0o600
    assert (
        runner.verify_p4_014a_persistence(
            report, attempt, repository_root=tmp_path, storage_volume=tmp_path
        )
        == first
    )

    conflicting = attempt.model_copy(update={"failure_code": "conflict"})
    with pytest.raises((ValidationError, runner.DevelopmentEvaluationRunnerError)):
        runner.persist_p4_014a_attempt_and_report(
            report, conflicting, repository_root=tmp_path, storage_volume=tmp_path
        )

    different = P4014AAttemptRecordV1(
        attempt_number=1,
        approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.ABORTED,
        failure_code="qualification-failed",
    )
    with pytest.raises(runner.DevelopmentEvaluationRunnerError):
        runner.persist_p4_014a_aborted_attempt(
            different, repository_root=tmp_path, storage_volume=tmp_path
        )


def test_terminal_attempt_commit_point_is_atomic_under_competing_writers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    report = _report()
    derived = _attempt(report)
    aborted = P4014AAttemptRecordV1(
        attempt_number=1,
        approved_action_proposal_sha256=derived.approved_action_proposal_sha256,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.ABORTED,
        failure_code="qualification-failed",
    )
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=derived.approved_action_proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    barrier = Barrier(2)

    def persist_derived() -> object:
        barrier.wait()
        return runner.persist_p4_014a_attempt_and_report(
            report, derived, repository_root=tmp_path, storage_volume=tmp_path
        )

    def persist_aborted() -> object:
        barrier.wait()
        return runner.persist_p4_014a_aborted_attempt(
            aborted, repository_root=tmp_path, storage_volume=tmp_path
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = (executor.submit(persist_derived), executor.submit(persist_aborted))
        outcomes: list[object] = []
        failures: list[runner.DevelopmentEvaluationRunnerError] = []
        for future in futures:
            try:
                outcomes.append(future.result())
            except runner.DevelopmentEvaluationRunnerError as error:
                failures.append(error)

    assert len(outcomes) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], runner.DevelopmentEvaluationRunnerError)
    attempts = workspace.runs / "p4-014a-development-evaluation" / "attempts"
    assert tuple(path.name for path in attempts.glob("attempt-*.json")) == ("attempt-1.json",)
    terminal = P4014AAttemptRecordV1.from_json((attempts / "attempt-1.json").read_bytes())
    assert terminal == derived or terminal == aborted


def test_aborted_attempt_can_close_a_reservation_after_runner_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    proposal = _proposal()
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal.content_digest,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    attempt = P4014AAttemptRecordV1(
        attempt_number=1,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.ABORTED,
        failure_code="qualification-failed",
    )

    def drifted(**_kwargs: object) -> P4014AActionProposalV1:
        raise runner.DevelopmentEvaluationRunnerError("runner changed")

    monkeypatch.setattr(runner, "_require_exact_execution_binding", drifted)
    path = runner.persist_p4_014a_aborted_attempt(
        attempt, repository_root=tmp_path, storage_volume=tmp_path
    )
    assert P4014AAttemptRecordV1.from_json(path.read_bytes()) == attempt


def test_aborted_attempt_is_persisted_without_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    proposal = _proposal()
    attempt = P4014AAttemptRecordV1(
        attempt_number=1,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.ABORTED,
        failure_code="qualification-failed",
    )

    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    path = runner.persist_p4_014a_aborted_attempt(
        attempt, repository_root=tmp_path, storage_volume=tmp_path
    )
    assert path.stat().st_mode & 0o777 == 0o600
    assert P4014AAttemptRecordV1.from_json(path.read_bytes()) == attempt
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=attempt.approved_action_proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=2,
        )
        is None
    )


@pytest.mark.parametrize("boundary", ["persist", "replay", "verify"])
def test_attempt_two_requires_intact_attempt_one_at_every_trust_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    workspace = _workspace(tmp_path / boundary / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    report = _report(attempt_number=2)
    proposal = _proposal()
    first_attempt = P4014AAttemptRecordV1(
        attempt_number=1,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.ABORTED,
        failure_code="qualification-failed",
    )
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal.content_digest,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    runner.persist_p4_014a_aborted_attempt(
        first_attempt, repository_root=tmp_path, storage_volume=tmp_path
    )
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal.content_digest,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=2,
        )
        is None
    )
    second_attempt = _attempt(report, number=2)
    if boundary != "persist":
        runner.persist_p4_014a_attempt_and_report(
            report, second_attempt, repository_root=tmp_path, storage_volume=tmp_path
        )

    attempts_root = workspace.runs / "p4-014a-development-evaluation" / "attempts"
    (attempts_root / "attempt-1.json").unlink()
    (attempts_root / "reservation-1.json").unlink()

    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="attempt two requires"):
        if boundary == "persist":
            runner.persist_p4_014a_attempt_and_report(
                report, second_attempt, repository_root=tmp_path, storage_volume=tmp_path
            )
        elif boundary == "replay":
            runner.claim_p4_014a_attempt(
                repository_root=tmp_path,
                storage_volume=tmp_path,
                approved_action_proposal_sha256=proposal.content_digest,
                execution_repository_commit=_COMMIT,
                runner_bundle_sha256=_RUNNER,
                attempt_number=2,
            )
        else:
            runner.verify_p4_014a_persistence(
                report, second_attempt, repository_root=tmp_path, storage_volume=tmp_path
            )


def test_report_first_persistence_can_recover_before_terminal_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    report = _report()
    proposal_sha256 = report.bindings.approved_action_proposal.sha256
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    output = workspace.runs / "p4-014a-development-evaluation"
    runner._persist_exact(
        output,
        runner._attempt_report_path(output, 1, report.content_digest),
        report.canonical_bytes(),
        label="report",
    )

    recovered = runner.claim_p4_014a_attempt(
        repository_root=tmp_path,
        storage_volume=tmp_path,
        approved_action_proposal_sha256=proposal_sha256,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        attempt_number=1,
    )
    assert recovered == report
    attempts = output / "attempts"
    assert tuple(path.name for path in attempts.glob("attempt-1.json")) == ("attempt-1.json",)


def test_attempt_two_cannot_recover_attempt_one_orphan_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    report = _report(attempt_number=1)
    proposal_sha256 = report.bindings.approved_action_proposal.sha256
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
        )
        is None
    )
    output = workspace.runs / "p4-014a-development-evaluation"
    runner._persist_exact(
        output,
        runner._attempt_report_path(output, 1, report.content_digest),
        report.canonical_bytes(),
        label="report",
    )
    aborted = P4014AAttemptRecordV1(
        attempt_number=1,
        approved_action_proposal_sha256=proposal_sha256,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_RUNNER,
        outcome=AttemptOutcome.ABORTED,
        failure_code="qualification-failed",
    )
    runner.persist_p4_014a_aborted_attempt(
        aborted, repository_root=tmp_path, storage_volume=tmp_path
    )
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=2,
        )
        is None
    )
    assert (
        runner.verify_p4_014a_attempt_reservation(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=2,
        )
        is None
    )
    assert not (output / "attempts" / "attempt-2.json").exists()


def test_launcher_enters_the_exact_sandbox_before_python() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    cli = _cli_module()
    launcher = (
        repository_root / "scripts" / "phase4_qualify_development_evaluation.zsh"
    ).read_text(encoding="utf-8")
    assert "(deny network*)" in launcher
    assert "(deny file-write*)" in launcher
    assert '(subpath (param "RUNTIME_DIRECTORY"))' in launcher
    assert '(literal (param "SUPERVISOR_STDOUT"))' in launcher
    assert '(deny file-read* (subpath (param "WORKSPACE")))' in launcher
    assert '(allow file-read* (literal (param "P4_013")) ' in launcher
    assert '(literal (param "P4_014")) (subpath (param "OUTPUT")))' in launcher
    assert "hash-object --no-filters" in launcher
    assert "GIT_NO_REPLACE_OBJECTS=1" in launcher
    assert "PYDANTIC_DISABLE_PLUGINS=__all__" in launcher
    assert "WAREHOUSE_VPC_P4_014A_NETWORK_SANDBOX=1" in launcher
    assert "limit filesize 131072k" in launcher
    assert "zselect -t 89500" in launcher
    assert "zselect -t 400" in launcher
    assert "terminate_descendants TERM" in launcher
    assert "terminate_descendants KILL" in launcher
    assert 'exec 3<"$supervisor_stderr"' in launcher
    assert "exec 10<" not in launcher
    assert "stdout_size > 262144" in launcher
    assert launcher.index("/usr/bin/sandbox-exec") < launcher.rindex('"$interpreter_target"')
    assert "-I -S -B" in launcher
    assert "-X pycache_prefix=/dev/null/warehouse-vpc-p4-014a-pycache" in launcher
    assert "-c '" in launcher
    assert cli._BOOTSTRAP_CODE in launcher
    assert '/dev/fd/5 "$entry_point" "$entry_object_id" --inside-network-sandbox "$@"' in launcher


def test_public_marker_cannot_forge_active_sandbox_attestation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "warehouse-vpc-modeling"
    workspace.mkdir(mode=0o700)
    (workspace / "visible-without-sandbox").write_text("unsafe", encoding="utf-8")
    cli = _cli_module()
    monkeypatch.setenv(cli._NETWORK_SANDBOX_MARKER, "1")
    monkeypatch.setattr(cli, "_network_is_denied", lambda: True)

    assert cli._aggregate_sandbox_is_active(tmp_path) is False


def test_cli_refuses_to_run_project_code_outside_the_launcher_sandbox(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli = _cli_module()
    root = Path(__file__).resolve().parents[2]
    arguments = SimpleNamespace(
        inside_network_sandbox=False,
        proposal_only=True,
        repository_root=root,
        storage_volume=None,
        approved_action_proposal_sha256=None,
        approved_runner_bundle_sha256=None,
        execution_repository_commit=_COMMIT,
        attempt_number=None,
    )
    monkeypatch.setattr(cli, "_arguments", lambda: arguments)
    monkeypatch.setattr(cli, "_canonical_repository_root", lambda _requested: root)
    monkeypatch.setattr(cli, "_require_isolated_runtime", lambda: None)
    monkeypatch.setattr(
        cli,
        "_run_project",
        lambda *_args: pytest.fail("project code must not run outside the launcher sandbox"),
    )
    assert cli.main() == 1


def test_repository_commit_and_clean_runner_state_are_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    runner_source = repository / "runner.py"
    runner_source.write_text("BOUND = True\n", encoding="utf-8")
    project_source = repository / "src" / "warehouse_vpc" / "deleted.py"
    project_source.parent.mkdir(parents=True)
    project_source.write_text("TRACKED = True\n", encoding="utf-8")
    (project_source.parent / "retained.py").write_text("RETAINED = True\n", encoding="utf-8")
    git_environment = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_EMAIL": "p4-014a@example.invalid",
        "GIT_AUTHOR_NAME": "P4-014A test",
        "GIT_COMMITTER_EMAIL": "p4-014a@example.invalid",
        "GIT_COMMITTER_NAME": "P4-014A test",
    }
    for arguments in (("init",), ("add", "."), ("commit", "-m", "fixture")):
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), *arguments),
            check=True,
            capture_output=True,
            env=git_environment,
        )
    execution_commit = (
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), "rev-parse", "HEAD"),
            check=True,
            capture_output=True,
            env=git_environment,
        )
        .stdout.decode("ascii")
        .strip()
    )
    sentinel = tmp_path / "git-filter-ran"
    subprocess.run(
        (
            "/usr/bin/git",
            "-C",
            os.fspath(repository),
            "config",
            "filter.p4-014a-test.clean",
            f"/usr/bin/touch {sentinel}; /bin/cat",
        ),
        check=True,
        capture_output=True,
        env=git_environment,
    )
    (repository / ".gitattributes").write_text("runner.py filter=p4-014a-test\n", encoding="utf-8")
    monkeypatch.setattr(preflight, "RUNNER_FIXED_PATHS", (PurePosixPath("runner.py"),))
    runner._require_committed_runner_state(repository, execution_commit)
    assert not sentinel.exists()

    runner_source.chmod(0o755)
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="clean commit"):
        runner._require_committed_runner_state(repository, execution_commit)
    runner_source.chmod(0o644)

    project_source.unlink()
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="clean commit"):
        runner._require_committed_runner_state(repository, execution_commit)
    project_source.write_text("TRACKED = True\n", encoding="utf-8")
    runner_source.write_text("BOUND = False\n", encoding="utf-8")
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="clean commit"):
        runner._require_committed_runner_state(repository, execution_commit)
    assert not sentinel.exists()

    for arguments in (("add", "runner.py"), ("commit", "-m", "replacement")):
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), *arguments),
            check=True,
            capture_output=True,
            env=git_environment,
        )
    replacement_commit = (
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), "rev-parse", "HEAD"),
            check=True,
            capture_output=True,
            env=git_environment,
        )
        .stdout.decode("ascii")
        .strip()
    )
    subprocess.run(
        (
            "/usr/bin/git",
            "-C",
            os.fspath(repository),
            "update-ref",
            "HEAD",
            execution_commit,
        ),
        check=True,
        capture_output=True,
        env=git_environment,
    )
    subprocess.run(
        (
            "/usr/bin/git",
            "-C",
            os.fspath(repository),
            "replace",
            execution_commit,
            replacement_commit,
        ),
        check=True,
        capture_output=True,
        env=git_environment,
    )
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="clean commit"):
        runner._require_committed_runner_state(repository, execution_commit)
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="commit is invalid"):
        runner._require_committed_runner_state(repository, "not-a-commit")


def test_execution_preflight_rejects_before_dependency_import_in_a_subprocess(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    sentinel = tmp_path / "tampered-initializer-executed"
    harness = f"""
import argparse, importlib.util, pathlib
path = pathlib.Path({os.fspath(root / "scripts" / "phase4_qualify_development_evaluation.py")!r})
spec = importlib.util.spec_from_file_location('cli_under_test', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
class Preflight:
    @staticmethod
    def verify_committed_runner_state(*args): pass
    @staticmethod
    def development_evaluation_runner_digest(*args): return 'b' * 64
module._load_preflight = lambda root: Preflight()
module._aggregate_sandbox_is_active = lambda volume: True
module.os.environ['PYDANTIC_DISABLE_PLUGINS'] = '__all__'
def forbidden_install(*args):
    pathlib.Path({os.fspath(sentinel)!r}).write_text('executed')
module._install_attested_dependency_path = forbidden_install
arguments = argparse.Namespace(
    proposal_only=False,
    storage_volume=pathlib.Path({os.fspath(tmp_path)!r}),
    approved_runner_bundle_sha256='a' * 64,
    approved_action_proposal_sha256='c' * 64,
    execution_repository_commit='d' * 40,
    attempt_number=1,
)
try:
    module._run_project(arguments, pathlib.Path({os.fspath(root)!r}))
except ValueError:
    pass
else:
    raise SystemExit(2)
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", harness],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 0
    assert completed.stdout == b""
    assert completed.stderr == b""
    assert not sentinel.exists()


def test_proposal_preflight_rejects_before_dependency_import_in_a_subprocess(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    sentinel = tmp_path / "proposal-initializer-executed"
    harness = f"""
import argparse, importlib.util, pathlib
path = pathlib.Path({os.fspath(root / "scripts" / "phase4_qualify_development_evaluation.py")!r})
spec = importlib.util.spec_from_file_location('cli_under_test', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
class Preflight:
    @staticmethod
    def verify_committed_runner_state(*args): raise ValueError('uncommitted runner')
module._load_preflight = lambda root: Preflight()
module._network_is_denied = lambda: True
module.os.environ['PYDANTIC_DISABLE_PLUGINS'] = '__all__'
def forbidden_install(*args):
    pathlib.Path({os.fspath(sentinel)!r}).write_text('executed')
module._install_attested_dependency_path = forbidden_install
arguments = argparse.Namespace(
    proposal_only=True,
    storage_volume=None,
    approved_runner_bundle_sha256=None,
    approved_action_proposal_sha256=None,
    execution_repository_commit='d' * 40,
    attempt_number=None,
)
try:
    module._run_project(arguments, pathlib.Path({os.fspath(root)!r}))
except ValueError:
    pass
else:
    raise SystemExit(2)
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", harness],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 0
    assert completed.stdout == b""
    assert completed.stderr == b""
    assert not sentinel.exists()


def test_dependency_import_surface_rejects_an_unmanifested_shadow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dependency_root = tmp_path / "site-packages"
    dependency_root.mkdir()
    declared = dependency_root / "typing_extensions.py"
    declared.write_text("BOUND = True\n", encoding="utf-8")
    shadow = dependency_root / "typing_extensions"
    shadow.mkdir()
    (shadow / "__init__.py").write_text("SHADOW = True\n", encoding="utf-8")
    identity = {
        "content-byte-size": 1,
        "content-file-count": 1,
        "content-sha256": "a" * 64,
        "manifest-byte-size": 1,
        "manifest-sha256": "b" * 64,
        "name": "fixture",
        "version": "1",
    }
    monkeypatch.setattr(
        preflight,
        "_distribution_identity",
        lambda _name, _root: (
            identity,
            {PurePosixPath("typing_extensions.py")},
            {"typing_extensions"},
            {
                PurePosixPath("typing_extensions.py"): hashlib.sha256(
                    declared.read_bytes()
                ).hexdigest()
            },
        ),
    )

    with pytest.raises(preflight.DevelopmentEvaluationPreflightError, match="unmanifested"):
        preflight._dependency_identity(dependency_root)


def test_dependency_identity_rejects_unapproved_pydantic_entry_points(
    tmp_path: Path,
) -> None:
    dependency_root = tmp_path / "site-packages"
    metadata = dependency_root / "unapproved_plugin-1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: unapproved-plugin\nVersion: 1.0\n",
        encoding="utf-8",
    )
    (metadata / "entry_points.txt").write_text(
        "[pydantic]\nunapproved = unapproved_plugin:plugin\n",
        encoding="utf-8",
    )

    with pytest.raises(preflight.DevelopmentEvaluationPreflightError, match="plugin inventory"):
        preflight._dependency_identity(dependency_root)


def test_interrupted_hardlink_publication_is_narrowly_recovered(tmp_path: Path) -> None:
    root = tmp_path / "ledger"
    root.mkdir(mode=0o700)
    root.chmod(0o700)
    temporary = root / ".report-fixture.tmp"
    destination = root / "report.json"
    payload = b'{"safe":true}'
    temporary.write_bytes(payload)
    temporary.chmod(0o600)
    os.link(temporary, destination)

    assert destination.stat().st_nlink == 2
    assert (
        runner._stable_owned_bytes(
            destination, expected_size=len(payload), label="persisted report"
        )
        == payload
    )
    assert not temporary.exists()
    assert destination.stat().st_nlink == 1


def test_process_lease_distinguishes_live_and_orphaned_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path / "workspace")
    monkeypatch.setattr(runner, "open_modeling_workspace", lambda *_args, **_kwargs: workspace)
    monkeypatch.setattr(runner, "_require_exact_execution_binding", lambda **_kwargs: _proposal())
    proposal_sha256 = _proposal().content_digest
    lease = runner.acquire_p4_014a_attempt_lease(
        repository_root=tmp_path,
        storage_volume=tmp_path,
        attempt_number=1,
    )
    with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="already in progress"):
        runner.acquire_p4_014a_attempt_lease(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            attempt_number=1,
        )
    assert (
        runner.claim_p4_014a_attempt(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            approved_action_proposal_sha256=proposal_sha256,
            execution_repository_commit=_COMMIT,
            runner_bundle_sha256=_RUNNER,
            attempt_number=1,
            lease=lease,
        )
        is None
    )
    lease.close()

    recovery_lease = runner.acquire_p4_014a_attempt_lease(
        repository_root=tmp_path,
        storage_volume=tmp_path,
        attempt_number=1,
    )
    try:
        with pytest.raises(runner.DevelopmentEvaluationRunnerError, match="orphaned"):
            runner.claim_p4_014a_attempt(
                repository_root=tmp_path,
                storage_volume=tmp_path,
                approved_action_proposal_sha256=proposal_sha256,
                execution_repository_commit=_COMMIT,
                runner_bundle_sha256=_RUNNER,
                attempt_number=1,
                lease=recovery_lease,
            )
    finally:
        recovery_lease.close()
    terminal = workspace.runs / "p4-014a-development-evaluation" / "attempts" / "attempt-1.json"
    observed = P4014AAttemptRecordV1.from_json(terminal.read_bytes())
    assert observed.outcome is AttemptOutcome.ABORTED
    assert observed.failure_code == "orphaned-attempt"


def test_new_runner_sources_do_not_import_network_or_model_execution_libraries() -> None:
    root = Path(__file__).resolve().parents[2]
    forbidden = {
        "boto3",
        "botocore",
        "httpx",
        "keras",
        "requests",
        "tensorflow",
        "torch",
        "ultralytics",
    }
    for relative in (
        "scripts/phase4_qualify_development_evaluation.py",
        "src/warehouse_vpc/modeling/development_evaluation.py",
        "src/warehouse_vpc/modeling/development_evaluation_preflight.py",
        "src/warehouse_vpc/modeling/development_evaluation_runner.py",
    ):
        tree = ast.parse((root / relative).read_text(encoding="utf-8"))
        imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imports.add(node.module.split(".")[0])
        assert not imports & forbidden


def test_malformed_cli_arguments_return_only_the_safe_failure_document() -> None:
    root = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        [
            os.fspath(root / "scripts" / "phase4_qualify_development_evaluation.zsh"),
            "--repository-root",
            os.fspath(root),
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 1
    assert completed.stderr == b""
    assert completed.stdout == (
        b'{"failure_code":"development-evaluation-qualification-failed",'
        b'"outcome":"FAILED","schema_version":1}'
    )


def test_launcher_commit_pattern_accepts_exact_lowercase_sha1() -> None:
    valid = "0123456789abcdef" * 2 + "01234567"
    completed = subprocess.run(
        [
            "/bin/zsh",
            "-f",
            "-c",
            'value=$1; [[ ${#value} == 40 && "$value" != *[^0-9a-f]* ]]',
            "p4-014a-pattern",
            valid,
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 0
    assert completed.stdout == b""
    assert completed.stderr == b""


def test_bootstrap_removes_the_unused_python_zip_search_path(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    cli = _cli_module()
    launcher = (root / "scripts" / "phase4_qualify_development_evaluation.zsh").read_text(
        encoding="utf-8"
    )
    assert cli._BOOTSTRAP_CODE in launcher
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import json, sys\n"
        "print(json.dumps({'marker': getattr(sys, "
        "'_warehouse_vpc_p4_014a_bootstrap', False), 'path': sys.path}))\n",
        encoding="utf-8",
    )
    probe_bytes = probe.read_bytes()
    probe_object_id = hashlib.sha1(
        b"blob " + str(len(probe_bytes)).encode("ascii") + b"\0" + probe_bytes,
        usedforsecurity=False,
    ).hexdigest()
    completed = subprocess.run(
        [
            os.fspath(root / ".venv" / "bin" / "python"),
            "-I",
            "-S",
            "-B",
            "-X",
            "pycache_prefix=/dev/null/warehouse-vpc-p4-014a-pycache",
            "-c",
            cli._BOOTSTRAP_CODE,
            os.fspath(probe),
            os.fspath(probe),
            probe_object_id,
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    observed = json.loads(completed.stdout)
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    standard_library = Path(sys.base_prefix) / "lib" / version
    assert observed == {
        "marker": True,
        "path": [
            os.fspath(standard_library),
            os.fspath(standard_library / "lib-dynload"),
        ],
    }


@pytest.mark.parametrize(
    ("interpreter_name", "archive_name"),
    (("python3.12", "python312.zip"), ("python3.13", "python313.zip")),
)
def test_launcher_rejects_the_startup_zip_before_python_can_run(
    tmp_path: Path, interpreter_name: str, archive_name: str
) -> None:
    root = Path(__file__).resolve().parents[2]
    repository = tmp_path / "repository"
    scripts = repository / "scripts"
    scripts.mkdir(parents=True)
    launcher = scripts / "phase4_qualify_development_evaluation.zsh"
    launcher.write_bytes(
        (root / "scripts" / "phase4_qualify_development_evaluation.zsh").read_bytes()
    )
    launcher.chmod(0o755)
    runtime = tmp_path / "runtime"
    interpreter = runtime / "bin" / interpreter_name
    interpreter.parent.mkdir(parents=True)
    sentinel = tmp_path / "interpreter-ran"
    interpreter.write_text(f"#!/bin/sh\n/usr/bin/touch {sentinel}\n", encoding="utf-8")
    interpreter.chmod(0o755)
    venv_bin = repository / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(interpreter)
    startup_zip = runtime / "lib" / archive_name
    startup_zip.parent.mkdir()
    startup_zip.write_bytes(b"untrusted startup archive")

    completed = subprocess.run(
        [
            os.fspath(launcher),
            "--proposal-only",
            "--repository-root",
            os.fspath(repository),
            "--execution-repository-commit",
            _COMMIT,
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 1
    assert completed.stderr == b""
    assert completed.stdout == (
        b'{"failure_code":"development-evaluation-qualification-failed",'
        b'"outcome":"FAILED","schema_version":1}'
    )
    assert not sentinel.exists()


def test_launcher_reaches_interpreter_then_rejects_dirty_preflight_before_python(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    repository = tmp_path / "repository"
    scripts = repository / "scripts"
    source = repository / "src" / "warehouse_vpc" / "modeling"
    scripts.mkdir(parents=True)
    source.mkdir(parents=True)
    launcher = scripts / "phase4_qualify_development_evaluation.zsh"
    launcher.write_bytes(
        (root / "scripts" / "phase4_qualify_development_evaluation.zsh").read_bytes()
    )
    launcher.chmod(0o755)
    (scripts / "phase4_qualify_development_evaluation.py").write_text(
        "raise SystemExit('must not run')\n", encoding="utf-8"
    )
    preflight_source = source / "development_evaluation_preflight.py"
    preflight_source.write_text("BOUND = True\n", encoding="utf-8")
    (repository / "pyproject.toml").write_text("[project]\nname='fixture'\n", encoding="utf-8")
    (repository / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    git_environment = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_EMAIL": "p4-014a@example.invalid",
        "GIT_AUTHOR_NAME": "P4-014A test",
        "GIT_COMMITTER_EMAIL": "p4-014a@example.invalid",
        "GIT_COMMITTER_NAME": "P4-014A test",
    }
    for arguments in (("init",), ("add", "."), ("commit", "-m", "fixture")):
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), *arguments),
            check=True,
            capture_output=True,
            env=git_environment,
        )
    execution_commit = (
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), "rev-parse", "HEAD"),
            check=True,
            capture_output=True,
            env=git_environment,
        )
        .stdout.decode("ascii")
        .strip()
    )
    runtime = tmp_path / "runtime"
    interpreter = runtime / "bin" / "python3.12"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/sh\nprintf '{\"ok\":true}'\n", encoding="utf-8")
    interpreter.chmod(0o755)
    venv_bin = repository / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(interpreter)

    command = [
        os.fspath(launcher),
        "--proposal-only",
        "--repository-root",
        os.fspath(repository),
        "--execution-repository-commit",
        execution_commit,
    ]
    clean = subprocess.run(
        command,
        check=False,
        capture_output=True,
        timeout=30,
    )
    sandbox_probe = subprocess.run(
        [
            "/usr/bin/sandbox-exec",
            "-p",
            "(version 1)(allow default)",
            "/usr/bin/true",
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    if sandbox_probe.returncode == 0:
        assert clean.returncode == 0
        assert clean.stderr == b""
        assert clean.stdout == b'{"ok":true}'
    else:
        assert clean.returncode == 1
        assert clean.stderr == b""
        assert clean.stdout == (
            b'{"failure_code":"development-evaluation-qualification-failed",'
            b'"outcome":"FAILED","schema_version":1}'
        )

    preflight_source.write_text("BOUND = False\n", encoding="utf-8")

    completed = subprocess.run(
        command,
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 1
    assert completed.stderr == b""
    assert completed.stdout == (
        b'{"failure_code":"development-evaluation-qualification-failed",'
        b'"outcome":"FAILED","schema_version":1}'
    )


def test_launcher_runs_proposal_through_the_real_attested_runtime(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    shutil.copy2(root / "pyproject.toml", repository / "pyproject.toml")
    shutil.copy2(root / "uv.lock", repository / "uv.lock")
    for name in (
        "phase4_qualify_development_evaluation.py",
        "phase4_qualify_development_evaluation.zsh",
    ):
        shutil.copy2(root / "scripts" / name, repository / "scripts" / name)
    shutil.copytree(
        root / "src" / "warehouse_vpc",
        repository / "src" / "warehouse_vpc",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    git_environment = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_EMAIL": "p4-014a@example.invalid",
        "GIT_AUTHOR_NAME": "P4-014A test",
        "GIT_COMMITTER_EMAIL": "p4-014a@example.invalid",
        "GIT_COMMITTER_NAME": "P4-014A test",
    }
    for arguments in (("init",), ("add", "."), ("commit", "-m", "fixture")):
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), *arguments),
            check=True,
            capture_output=True,
            env=git_environment,
        )
    execution_commit = (
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), "rev-parse", "HEAD"),
            check=True,
            capture_output=True,
            env=git_environment,
        )
        .stdout.decode("ascii")
        .strip()
    )
    venv_bin = repository / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to((root / ".venv" / "bin" / "python").resolve())
    dependency_root = (
        repository
        / ".venv"
        / "lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )
    dependency_root.mkdir(parents=True)
    for distribution_name in preflight.RUNNER_DISTRIBUTIONS:
        distribution = importlib.metadata.distribution(distribution_name)
        assert distribution.files is not None
        for package_path in distribution.files:
            source_path = Path(str(distribution.locate_file(package_path)))
            destination = dependency_root.joinpath(*PurePosixPath(str(package_path)).parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, destination)

    completed = subprocess.run(
        [
            os.fspath(repository / "scripts" / "phase4_qualify_development_evaluation.zsh"),
            "--proposal-only",
            "--repository-root",
            os.fspath(repository),
            "--execution-repository-commit",
            execution_commit,
        ],
        check=False,
        capture_output=True,
        timeout=60,
    )
    sandbox_probe = subprocess.run(
        [
            "/usr/bin/sandbox-exec",
            "-p",
            "(version 1)(allow default)",
            "/usr/bin/true",
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    if sandbox_probe.returncode != 0:
        assert completed.returncode == 1
        assert completed.stderr == b""
        assert completed.stdout == (
            b'{"failure_code":"development-evaluation-qualification-failed",'
            b'"outcome":"FAILED","schema_version":1}'
        )
        return

    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    assert completed.stderr == b""
    proposal = P4014AActionProposalV1.from_json(completed.stdout)
    assert proposal.execution_repository_commit == execution_commit
    assert proposal.authorization.training_authorized is False
    assert proposal.authorization.deployment_authorized is False


def test_launcher_watchdog_bounds_anchor_and_terminates_descendants(tmp_path: Path) -> None:
    sandbox_probe = subprocess.run(
        [
            "/usr/bin/sandbox-exec",
            "-p",
            "(version 1)(allow default)",
            "/usr/bin/true",
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    if sandbox_probe.returncode != 0:
        pytest.skip("macOS sandbox-exec is unavailable inside this test sandbox")

    root = Path(__file__).resolve().parents[2]
    repository = tmp_path / "repository"
    scripts = repository / "scripts"
    source = repository / "src" / "warehouse_vpc" / "modeling"
    scripts.mkdir(parents=True)
    source.mkdir(parents=True)
    launcher = scripts / "phase4_qualify_development_evaluation.zsh"
    launcher_text = (root / "scripts" / "phase4_qualify_development_evaluation.zsh").read_text(
        encoding="utf-8"
    )
    launcher.write_text(
        launcher_text.replace("zselect -t 89500", "zselect -t 300").replace(
            "zselect -t 400", "zselect -t 100"
        ),
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    (scripts / "phase4_qualify_development_evaluation.py").write_text(
        "raise SystemExit('must not run')\n", encoding="utf-8"
    )
    (source / "development_evaluation_preflight.py").write_text("BOUND = True\n", encoding="utf-8")
    (repository / "pyproject.toml").write_text("[project]\nname='fixture'\n", encoding="utf-8")
    (repository / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    git_environment = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_EMAIL": "p4-014a@example.invalid",
        "GIT_AUTHOR_NAME": "P4-014A test",
        "GIT_COMMITTER_EMAIL": "p4-014a@example.invalid",
        "GIT_COMMITTER_NAME": "P4-014A test",
    }
    for arguments in (("init",), ("add", "."), ("commit", "-m", "fixture")):
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), *arguments),
            check=True,
            capture_output=True,
            env=git_environment,
        )
    execution_commit = (
        subprocess.run(
            ("/usr/bin/git", "-C", os.fspath(repository), "rev-parse", "HEAD"),
            check=True,
            capture_output=True,
            env=git_environment,
        )
        .stdout.decode("ascii")
        .strip()
    )
    runtime = tmp_path / "runtime"
    interpreter = runtime / "bin" / "python3.12"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("#!/bin/sh\nprintf '{\"ok\":true}'\n", encoding="utf-8")
    interpreter.chmod(0o755)
    venv_bin = repository / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(interpreter)

    blocking_config = tmp_path / "blocking-git-config"
    os.mkfifo(blocking_config, mode=0o600)
    with (repository / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write(f"\n[include]\n\tpath = {blocking_config}\n")

    started = time.monotonic()
    process = subprocess.Popen(
        [
            os.fspath(launcher),
            "--proposal-only",
            "--repository-root",
            os.fspath(repository),
            "--execution-repository-commit",
            execution_commit,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    writer = -1
    connection_deadline = time.monotonic() + 2
    try:
        while time.monotonic() < connection_deadline:
            try:
                writer = os.open(blocking_config, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as error:
                if error.errno != errno.ENXIO:
                    raise
                time.sleep(0.01)
        assert writer >= 0, "the anchor never opened the blocking Git config"
        stdout, stderr = process.communicate(timeout=5)
    finally:
        if writer >= 0:
            os.close(writer)
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=5)
    elapsed = time.monotonic() - started
    assert elapsed < 5
    assert process.returncode == 1, (process.returncode, stdout, stderr)
    assert stderr == b""
    assert stdout == (
        b'{"failure_code":"development-evaluation-qualification-failed",'
        b'"outcome":"FAILED","schema_version":1}'
    )
    time.sleep(0.25)
    try:
        writer = os.open(blocking_config, os.O_WRONLY | os.O_NONBLOCK)
    except OSError as error:
        assert error.errno == errno.ENXIO
    else:
        os.close(writer)
        pytest.fail("the launcher watchdog left a blocked Git descendant running")

    cancel_process = subprocess.Popen(
        [
            os.fspath(launcher),
            "--proposal-only",
            "--repository-root",
            os.fspath(repository),
            "--execution-repository-commit",
            execution_commit,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    cancel_writer = -1
    connection_deadline = time.monotonic() + 2
    try:
        while time.monotonic() < connection_deadline:
            try:
                cancel_writer = os.open(blocking_config, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as error:
                if error.errno != errno.ENXIO:
                    raise
                time.sleep(0.01)
        assert cancel_writer >= 0, "the cancellation probe never reached blocked Git"
        cancel_process.terminate()
        cancel_stdout, cancel_stderr = cancel_process.communicate(timeout=5)
    finally:
        if cancel_writer >= 0:
            os.close(cancel_writer)
        if cancel_process.poll() is None:
            cancel_process.kill()
            cancel_process.communicate(timeout=5)
    assert cancel_process.returncode == 1
    assert cancel_stderr == b""
    assert cancel_stdout == (
        b'{"failure_code":"development-evaluation-qualification-failed",'
        b'"outcome":"FAILED","schema_version":1}'
    )
    time.sleep(0.25)
    try:
        cancel_writer = os.open(blocking_config, os.O_WRONLY | os.O_NONBLOCK)
    except OSError as error:
        assert error.errno == errno.ENXIO
    else:
        os.close(cancel_writer)
        pytest.fail("external cancellation left a blocked Git descendant running")

    config_path = repository / ".git" / "config"
    include_block = f"\n[include]\n\tpath = {blocking_config}\n"
    config_payload = config_path.read_text(encoding="utf-8")
    assert include_block in config_payload
    config_path.write_text(config_payload.replace(include_block, "\n"), encoding="utf-8")
    interpreter.write_text(
        "#!/bin/sh\n"
        'printf snapshot >"$WAREHOUSE_VPC_P4_014A_RUNTIME_DIRECTORY/dependency-leak"\n'
        "exec /bin/sleep 30\n",
        encoding="utf-8",
    )
    interpreter.chmod(0o755)

    def run_worker_cleanup_probe(*, cancel: bool) -> None:
        existing_supervisors = set(Path("/private/tmp").glob("warehouse-vpc-p4-014a.*"))
        worker_process = subprocess.Popen(
            [
                os.fspath(launcher),
                "--proposal-only",
                "--repository-root",
                os.fspath(repository),
                "--execution-repository-commit",
                execution_commit,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        supervisor_path: Path | None = None
        probe_deadline = time.monotonic() + 2
        try:
            while time.monotonic() < probe_deadline:
                candidates = (
                    set(Path("/private/tmp").glob("warehouse-vpc-p4-014a.*")) - existing_supervisors
                )
                for candidate in candidates:
                    if (candidate / "runtime" / "dependency-leak").is_file():
                        supervisor_path = candidate
                        break
                if supervisor_path is not None:
                    break
                time.sleep(0.01)
            assert supervisor_path is not None, "the worker never populated its runtime tree"
            if cancel:
                worker_process.terminate()
            worker_stdout, worker_stderr = worker_process.communicate(timeout=6)
        finally:
            if worker_process.poll() is None:
                worker_process.kill()
                worker_process.communicate(timeout=5)
        assert worker_process.returncode == 1
        assert worker_stderr == b""
        assert worker_stdout == (
            b'{"failure_code":"development-evaluation-qualification-failed",'
            b'"outcome":"FAILED","schema_version":1}'
        )
        assert supervisor_path is not None
        assert not supervisor_path.exists()

    run_worker_cleanup_probe(cancel=False)
    run_worker_cleanup_probe(cancel=True)


def test_dependency_finder_rejects_unapproved_and_changed_source_bytes(tmp_path: Path) -> None:
    cli = _cli_module()
    dependency_root = tmp_path / "site-packages"
    dependency_root.mkdir()
    approved = dependency_root / "approved.py"
    approved.write_text("VALUE = 'approved'\n", encoding="utf-8")
    unapproved = dependency_root / "unapproved.py"
    unapproved.write_text("VALUE = 'unapproved'\n", encoding="utf-8")
    expected = hashlib.sha256(approved.read_bytes()).hexdigest()
    finder = cli._AttestedDependencyFinder(
        dependency_root,
        frozenset({"approved"}),
        {PurePosixPath("approved.py"): expected},
        lambda _path, _expected: (-1, tmp_path / "unused"),
    )

    with pytest.raises(ModuleNotFoundError, match="not approved"):
        finder.find_spec("unapproved")
    specification = finder.find_spec("approved")
    assert specification is not None
    assert isinstance(specification.loader, importlib.abc.InspectLoader)
    approved.write_text("VALUE = 'changed'\n", encoding="utf-8")
    with pytest.raises(ImportError, match="changed during import"):
        specification.loader.get_code("approved")


def test_extension_snapshot_is_private_read_only_and_source_independent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "extension.so"
    source.write_bytes(b"original native extension bytes")
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    runtime.chmod(0o700)
    monkeypatch.setenv("WAREHOUSE_VPC_P4_014A_RUNTIME_DIRECTORY", os.fspath(runtime))
    expected = hashlib.sha256(source.read_bytes()).hexdigest()

    descriptor, snapshot_path = preflight.open_attested_dependency_file(source, expected)
    try:
        snapshot = os.fstat(descriptor)
        assert stat.S_IMODE(snapshot.st_mode) == 0o400
        assert snapshot.st_nlink == 1
        assert tuple(runtime.iterdir()) == (snapshot_path,)
        source.write_bytes(b"changed after snapshot")
        os.lseek(descriptor, 0, os.SEEK_SET)
        assert os.read(descriptor, 1024) == b"original native extension bytes"
    finally:
        os.close(descriptor)
        snapshot_path.unlink(missing_ok=True)


def test_native_spec_inspection_does_not_materialize_a_snapshot(tmp_path: Path) -> None:
    cli = _cli_module()
    dependency_root = tmp_path / "site-packages"
    dependency_root.mkdir()
    suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
    extension = dependency_root / f"approved{suffix}"
    extension.write_bytes(b"not loaded in this test")
    expected = hashlib.sha256(extension.read_bytes()).hexdigest()

    def forbidden_snapshot(_path: Path, _expected: str) -> tuple[int, Path]:
        pytest.fail("spec inspection must not create a native snapshot")

    finder = cli._AttestedDependencyFinder(
        dependency_root,
        frozenset({"approved"}),
        {PurePosixPath(extension.name): expected},
        forbidden_snapshot,
    )

    specification = finder.find_spec("approved")
    assert specification is not None
    assert isinstance(specification.loader, importlib.machinery.ExtensionFileLoader)


def test_project_source_loader_rejects_bytes_changed_after_spec_creation(
    tmp_path: Path,
) -> None:
    cli = _cli_module()
    repository = tmp_path / "repository"
    package = repository / "src" / "warehouse_vpc"
    package.mkdir(parents=True)
    initializer = package / "__init__.py"
    initializer.write_text("BOUND = True\n", encoding="utf-8")
    relative = PurePosixPath("src/warehouse_vpc/__init__.py")
    initializer_bytes = initializer.read_bytes()
    expected = hashlib.sha1(
        b"blob " + str(len(initializer_bytes)).encode("ascii") + b"\0" + initializer_bytes,
        usedforsecurity=False,
    ).hexdigest()
    finder = cli._SourceOnlyProjectFinder(
        repository,
        "warehouse_vpc",
        {relative: expected},
    )

    specification = finder.find_spec("warehouse_vpc")
    assert specification is not None
    assert isinstance(specification.loader, importlib.abc.InspectLoader)
    initializer.write_text("BOUND = False\n", encoding="utf-8")
    with pytest.raises(ImportError, match="project source changed"):
        specification.loader.get_code("warehouse_vpc")


def test_actual_native_dependency_stack_loads_from_attested_snapshots(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    runtime.chmod(0o700)
    harness = f"""
import hashlib, importlib.util, os, pathlib, sys
root = pathlib.Path({os.fspath(root)!r})
cli_path = root / 'scripts' / 'phase4_qualify_development_evaluation.py'
spec = importlib.util.spec_from_file_location('p4_014a_isolated_cli', cli_path)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
os.environ['PYDANTIC_DISABLE_PLUGINS'] = '__all__'
os.environ['WAREHOUSE_VPC_P4_014A_RUNTIME_DIRECTORY'] = {os.fspath(runtime)!r}
preflight_path = root / 'src' / 'warehouse_vpc' / 'modeling' / 'development_evaluation_preflight.py'
preflight_bytes = preflight_path.read_bytes()
preflight_snapshot = pathlib.Path({os.fspath(runtime)!r}) / 'preflight.py'
preflight_snapshot.write_bytes(preflight_bytes)
preflight_snapshot.chmod(0o400)
preflight_descriptor = os.open(preflight_snapshot, os.O_RDONLY)
preflight_snapshot.unlink()
os.dup2(preflight_descriptor, 6)
if preflight_descriptor != 6:
    os.close(preflight_descriptor)
object_payload = b'blob ' + str(len(preflight_bytes)).encode('ascii') + b'\\0' + preflight_bytes
os.environ['WAREHOUSE_VPC_P4_014A_PREFLIGHT_FD'] = '6'
os.environ['WAREHOUSE_VPC_P4_014A_PREFLIGHT_OBJECT_ID'] = hashlib.sha1(
    object_payload, usedforsecurity=False
).hexdigest()
preflight = cli._load_preflight(root)
manifest_lines = []
for source_path in sorted((root / 'src' / 'warehouse_vpc').rglob('*.py')):
    source_bytes = source_path.read_bytes()
    source_object_id = hashlib.sha1(
        b'blob ' + str(len(source_bytes)).encode('ascii') + b'\\0' + source_bytes,
        usedforsecurity=False,
    ).hexdigest()
    manifest_lines.append(f'{{source_path.relative_to(root).as_posix()}}\\t{{source_object_id}}\\n')
manifest_bytes = ''.join(manifest_lines).encode('utf-8')
manifest_snapshot = pathlib.Path({os.fspath(runtime)!r}) / 'manifest'
manifest_snapshot.write_bytes(manifest_bytes)
manifest_snapshot.chmod(0o400)
manifest_descriptor = os.open(manifest_snapshot, os.O_RDONLY)
manifest_snapshot.unlink()
os.dup2(manifest_descriptor, 4)
if manifest_descriptor != 4:
    os.close(manifest_descriptor)
manifest_object = b'blob ' + str(len(manifest_bytes)).encode('ascii') + b'\\0' + manifest_bytes
os.environ['WAREHOUSE_VPC_P4_014A_PROJECT_MANIFEST_FD'] = '4'
os.environ['WAREHOUSE_VPC_P4_014A_PROJECT_MANIFEST_OBJECT_ID'] = hashlib.sha1(
    manifest_object, usedforsecurity=False
).hexdigest()
object_ids = preflight.project_source_object_ids(root)
cli._install_attested_dependency_path(root, preflight)
sys.meta_path.insert(0, cli._SourceOnlyProjectFinder(root, 'warehouse_vpc', object_ids))
from warehouse_vpc.modeling import development_evaluation_runner as project_runner
if not project_runner.development_evaluation_module_provenance_is_exact(root):
    raise SystemExit(2)
if not preflight.dependency_module_provenance_is_exact(root):
    raise SystemExit(3)
if tuple(pathlib.Path({os.fspath(runtime)!r}).iterdir()):
    raise SystemExit(4)
"""

    completed = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", harness],
        check=False,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    assert completed.stdout == b""
    assert completed.stderr == b""


def test_cli_fails_closed_instead_of_reexecuting_an_inexact_runtime() -> None:
    root = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        [
            os.fspath(root / ".venv" / "bin" / "python"),
            "-S",
            "-B",
            "-X",
            "pycache_prefix=/dev/null/warehouse-vpc-p4-014a-pycache",
            os.fspath(root / "scripts" / "phase4_qualify_development_evaluation.py"),
        ],
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert completed.returncode == 1
    assert completed.stderr == b""
    assert completed.stdout == (
        b'{"failure_code":"development-evaluation-qualification-failed",'
        b'"outcome":"FAILED","schema_version":1}'
    )
