from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling import semantic_audit
from warehouse_vpc.modeling.intake import ModelingWorkspace
from warehouse_vpc.modeling.source_adapters import CONSTRUCTION_PPE_CLASS_NAMES


def _sample(
    identity: str,
    *,
    source: str = "addverb-warehouse",
    partition: str = "train",
    component: str | None = None,
    media: str | None = None,
) -> semantic_audit._Sample:
    suffix = hashlib.sha256(identity.encode()).hexdigest()
    return semantic_audit._Sample(
        source_id=source,
        source_sample_id=f"sample-{suffix}",
        media_sha256=media or suffix,
        partition=partition,
        width=100,
        height=100,
        annotation_count=1,
        labels={"person": 1},
        groups=(),
        annotation_state="REFERENCED",
        adapter_accepted=True,
        issues=(),
        flags={},
        unsupported={},
        global_id=f"sample-{hashlib.sha256(('global-' + identity).encode()).hexdigest()}",
        component_id=component or f"component-{suffix}",
    )


def _complete_report() -> semantic_audit.SemanticAuditPlanReportV1:
    selected = 123
    protected_plan = b"protected-plan\n"
    return semantic_audit.SemanticAuditPlanReportV1(
        outcome=semantic_audit.SemanticAuditPlanOutcome.COMPLETE,
        runner_bundle_sha256="a" * 64,
        policy_sha256=semantic_audit.semantic_audit_policy_sha256(),
        rubric_sha256=semantic_audit.semantic_audit_rubric_sha256(),
        characterization_report_sha256=semantic_audit.P4_010B_REPORT_SHA256,
        characterization_detail_sha256=semantic_audit.P4_010B_DETAIL_SHA256,
        dependency_report_sha256=semantic_audit.P4_011A_REPORT_SHA256,
        dependency_detail_sha256=semantic_audit.P4_011A_DETAIL_SHA256,
        protected_plan_sha256=hashlib.sha256(protected_plan).hexdigest(),
        protected_plan_byte_size=len(protected_plan),
        eligible_images=semantic_audit.EXPECTED_MEDIA,
        selected_unique_images=selected,
        batch_size=semantic_audit.AUDIT_BATCH_SIZE,
        batch_count=3,
        full_batches=2,
        final_batch_images=23,
        maximum_unique_images=semantic_audit.MAX_AUDIT_IMAGES,
        maximum_pair_reviews=semantic_audit.MAX_AUDIT_PAIR_REVIEWS,
        candidate_clusters_covered=semantic_audit.EXPECTED_CANDIDATE_CLUSTERS,
        candidate_pair_reviews=semantic_audit.EXPECTED_CANDIDATE_CLUSTERS,
        exact_duplicate_control_pairs=semantic_audit.EXACT_DUPLICATE_CONTROL_PAIRS,
        independent_blind_rereview_minimum=13,
        selected_sources=(
            semantic_audit.SelectedSourceCount(source_id="addverb-warehouse", selected_images=40),
            semantic_audit.SelectedSourceCount(source_id="construction-ppe", selected_images=43),
            semantic_audit.SelectedSourceCount(source_id="loco", selected_images=40),
        ),
        construction_ppe=semantic_audit.ConstructionPpePlanCoverage(
            literal_classes=CONSTRUCTION_PPE_CLASS_NAMES,
            selected_images=43,
            media_anomaly_types=("frame-edge-quantized-annotation",),
            nonvisual_anomaly_records=semantic_audit.EXPECTED_CONSTRUCTION_ORPHAN_RECORDS,
            nonvisual_anomaly_annotations=(semantic_audit.EXPECTED_CONSTRUCTION_ORPHAN_ANNOTATIONS),
        ),
        residual_limits=semantic_audit._RESIDUAL_LIMITS,
    )


def test_policy_rubric_and_report_are_deterministic_and_strict() -> None:
    assert semantic_audit.semantic_audit_policy_sha256() == (
        semantic_audit.semantic_audit_policy_sha256()
    )
    assert semantic_audit.semantic_audit_rubric_sha256() == (
        semantic_audit.semantic_audit_rubric_sha256()
    )
    report = _complete_report()
    assert semantic_audit.SemanticAuditPlanReportV1.from_json(report.canonical_bytes()) == report
    payload = report.model_dump(mode="python")
    payload["characterization_report_sha256"] = "f" * 64
    with pytest.raises(ValidationError, match="evidence is inconsistent"):
        semantic_audit.SemanticAuditPlanReportV1.model_validate(payload)


def test_failed_report_exposes_only_one_safe_failure_code() -> None:
    report = semantic_audit._failed(semantic_audit.SemanticAuditPlanFailureCode.SELECTION_FAILED)
    assert report.outcome is semantic_audit.SemanticAuditPlanOutcome.FAILED
    assert b"sample-" not in report.canonical_bytes()
    with pytest.raises(ValidationError, match="only one safe failure code"):
        semantic_audit.SemanticAuditPlanReportV1(
            outcome=semantic_audit.SemanticAuditPlanOutcome.FAILED,
            failure_code=semantic_audit.SemanticAuditPlanFailureCode.SELECTION_FAILED,
            eligible_images=1,
        )


def test_object_area_band_boundaries() -> None:
    from warehouse_vpc.modeling.annotations import (
        SourceAnnotation,
        SourceBox,
        SourceCoordinateFormat,
        SourceLabelQuality,
        SourceVisibility,
    )

    def annotation(width_fraction: float, height_fraction: float) -> SourceAnnotation:
        return SourceAnnotation(
            source_annotation_id="annotation-1",
            source_label="person",
            label_quality=SourceLabelQuality.RESOLVED,
            box=SourceBox(
                coordinate_format=SourceCoordinateFormat.YOLO_NORMALIZED_CXCYWH,
                values=(0.5, 0.5, width_fraction, height_fraction),
            ),
            visibility=SourceVisibility.VISIBLE,
        )

    assert (
        semantic_audit._area_band(annotation(0.01, 0.1), width=100, height=100)
        is semantic_audit.ObjectAreaBand.TINY
    )
    assert (
        semantic_audit._area_band(annotation(0.1, 0.1001), width=100, height=100)
        is semantic_audit.ObjectAreaBand.MEDIUM
    )


def test_rank_is_order_sensitive_and_context_bound() -> None:
    policy = semantic_audit.semantic_audit_policy_sha256()
    assert semantic_audit._rank(policy, "one", "a", "b") != semantic_audit._rank(
        policy, "one", "b", "a"
    )
    assert semantic_audit._rank(policy, "one", "a") != semantic_audit._rank(policy, "two", "a")


def test_candidate_plan_covers_cluster_and_score_cells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = [_sample(name, partition="train" if name != "c" else "valid") for name in "abc"]
    samples = {item.global_id: item for item in values}
    candidates = (
        semantic_audit._Candidate(values[0].global_id, values[1].global_id, 0, 100),
        semantic_audit._Candidate(values[1].global_id, values[2].global_id, 7, 5_000),
    )
    monkeypatch.setattr(semantic_audit, "EXPECTED_CANDIDATE_CLUSTERS", 1)

    reviews, clusters = semantic_audit._candidate_pair_reviews(
        samples,
        candidates,
        policy_sha256=semantic_audit.semantic_audit_policy_sha256(),
    )

    assert clusters == 1
    assert {item.kind for item in reviews} == {"similarity-candidate"}
    assert {item.left for item in reviews} | {item.right for item in reviews} <= samples.keys()
    assert len({item.pair_id for item in reviews}) == len(reviews)


def test_exact_duplicate_controls_are_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _sample("a", media="f" * 64)
    second = _sample("b", media="f" * 64)
    samples = {item.global_id: item for item in (first, second)}
    monkeypatch.setattr(semantic_audit, "EXPECTED_EXACT_DUPLICATE_GROUPS", 1)
    monkeypatch.setattr(semantic_audit, "EXACT_DUPLICATE_CONTROL_PAIRS", 1)

    result = semantic_audit._exact_duplicate_reviews(
        samples, policy_sha256=semantic_audit.semantic_audit_policy_sha256()
    )

    assert len(result) == 1
    assert result[0].kind == "exact-duplicate-control"
    assert {result[0].left, result[0].right} == samples.keys()


def test_batches_keep_every_pair_together_and_respect_capacity() -> None:
    samples = {_sample(str(index)).global_id for index in range(52)}
    ordered = sorted(samples)
    pair = semantic_audit._PairReview(
        pair_id="pair-" + "a" * 64,
        kind="similarity-candidate",
        left=ordered[0],
        right=ordered[-1],
        cluster_id="cluster-" + "b" * 64,
        focus=("partition:cross",),
    )

    batches, ordinals = semantic_audit._assign_batches(
        samples,
        (pair,),
        policy_sha256=semantic_audit.semantic_audit_policy_sha256(),
    )

    assert batches[pair.left] == batches[pair.right]
    assert Counter(batches.values()) == {1: 50, 2: 2}
    assert sorted(ordinals.values()) == list(range(1, 53))


def test_plan_bytes_keep_paths_and_external_addresses_out() -> None:
    first = _sample("a")
    plan = semantic_audit._Plan(
        selected=frozenset({first.global_id}),
        reasons={first.global_id: frozenset({"label:addverb-warehouse:person"})},
        pair_reviews=(),
        batch_by_sample={first.global_id: 1},
        ordinal_by_sample={first.global_id: 1},
        candidate_cluster_count=0,
        nonvisual_anomalies=(),
    )
    raw = semantic_audit._plan_bytes(plan, {first.global_id: first}, runner_sha256="c" * 64)

    assert b"/Volumes/" not in raw
    assert b"http://" not in raw
    assert b"https://" not in raw
    assert b'"record_type":"selected-sample"' in raw


def test_persistence_is_owner_only_idempotent_and_detects_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _complete_report()
    artifacts = semantic_audit.SemanticAuditPlanArtifacts(
        report=report,
        protected_plan=b"protected-plan\n",
    )
    runs = tmp_path / "runs"
    runs.mkdir(mode=0o700)
    workspace = cast(ModelingWorkspace, SimpleNamespace(runs=runs))
    monkeypatch.setattr(
        semantic_audit, "open_modeling_workspace", lambda *_args, **_kwargs: workspace
    )

    first = semantic_audit.persist_semantic_audit_plan(
        artifacts, repository_root=tmp_path, storage_volume=tmp_path
    )
    second = semantic_audit.persist_semantic_audit_plan(
        artifacts, repository_root=tmp_path, storage_volume=tmp_path
    )
    semantic_audit.verify_semantic_audit_plan_persistence(
        first,
        artifacts,
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )

    assert first == second
    assert first.report_path.stat().st_mode & 0o777 == 0o600
    assert first.protected_plan_path.stat().st_mode & 0o777 == 0o600
    first.protected_plan_path.chmod(0o644)
    with pytest.raises(ValueError, match="identity conflicts"):
        semantic_audit.persist_semantic_audit_plan(
            artifacts, repository_root=tmp_path, storage_volume=tmp_path
        )


def test_direct_network_denied_execution_fails_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(semantic_audit._NETWORK_SANDBOX_MARKER, raising=False)
    report = semantic_audit.execute_network_denied_semantic_audit_plan(
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )
    assert report.outcome is semantic_audit.SemanticAuditPlanOutcome.FAILED
    assert (
        report.failure_code is semantic_audit.SemanticAuditPlanFailureCode.SANDBOX_EXECUTION_FAILED
    )


def test_child_classifies_persistence_failure_without_exposing_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts = semantic_audit.SemanticAuditPlanArtifacts(
        report=_complete_report(),
        protected_plan=b"protected-plan\n",
    )
    monkeypatch.setenv(semantic_audit._NETWORK_SANDBOX_MARKER, "1")
    monkeypatch.setattr(sys, "flags", SimpleNamespace(isolated=1))
    monkeypatch.setattr(semantic_audit, "prepare_semantic_audit_plan", lambda **_kwargs: artifacts)
    monkeypatch.setattr(
        semantic_audit,
        "persist_semantic_audit_plan",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("fixture")),
    )

    report = semantic_audit.execute_network_denied_semantic_audit_plan(
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )

    assert report.outcome is semantic_audit.SemanticAuditPlanOutcome.FAILED
    assert (
        report.failure_code is semantic_audit.SemanticAuditPlanFailureCode.REPORT_PERSISTENCE_FAILED
    )
    assert report.protected_plan_sha256 is None


def test_timeout_rechecks_outer_runner_integrity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repository"
    entry = root / "scripts" / "phase4_plan_semantic_audit.py"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(b"fixture")
    interpreter = root / ".venv" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"fixture")
    interpreter.chmod(0o700)
    storage = tmp_path / "storage"
    storage.mkdir()
    runner_digests = iter(("a" * 64, "b" * 64))
    monkeypatch.setattr(
        semantic_audit,
        "semantic_audit_plan_runner_digest",
        lambda _root: next(runner_digests),
    )

    def timeout(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd="fixture", timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout)

    report = semantic_audit.run_sandboxed_semantic_audit_plan(
        python_executable=interpreter,
        entry_point=entry,
        repository_root=root,
        storage_volume=storage,
    )

    assert (
        report.failure_code is semantic_audit.SemanticAuditPlanFailureCode.RUNNER_INTEGRITY_FAILED
    )


def test_sandbox_command_is_exact_and_contains_no_secret(tmp_path: Path) -> None:
    root = tmp_path / "repository"
    entry = root / "scripts" / "phase4_plan_semantic_audit.py"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(b"fixture")
    interpreter = root / ".venv" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"fixture")
    interpreter.chmod(0o700)
    storage = tmp_path / "storage"
    storage.mkdir()

    command = semantic_audit.build_sandboxed_semantic_audit_plan_command(
        python_executable=interpreter,
        entry_point=entry,
        repository_root=root,
        storage_volume=storage,
    )

    assert command[:3] == (
        "/usr/bin/sandbox-exec",
        "-p",
        "(version 1)(allow default)(deny network*)",
    )
    assert "--inside-network-sandbox" in command
    assert not any("token" in item.lower() or "password" in item.lower() for item in command)


def test_script_is_executable() -> None:
    path = Path("scripts/phase4_plan_semantic_audit.py")
    assert path.stat().st_mode & 0o111
    assert os.access(path, os.X_OK)
