from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import cast

import pytest

from warehouse_vpc.modeling import final_data_runner
from warehouse_vpc.modeling.curation import (
    AnnotationCompleteness,
    NegativeSupervision,
    RecordState,
    SourceClassUse,
)
from warehouse_vpc.modeling.curation_manifests import (
    CurationManifestReportV1,
    CurationRecordV1,
    LoadedCurationEvidence,
)
from warehouse_vpc.modeling.dependencies import DependencyDisposition
from warehouse_vpc.modeling.final_data_disposition import (
    EvidenceState,
    NegativeDisqualifier,
    P4013DispositionReportV1,
    _current_p4_013_disposition_template,
)
from warehouse_vpc.modeling.intake import ModelingWorkspace


def _workspace(root: Path, *, storage_device_id: int | None = None) -> ModelingWorkspace:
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
        storage_device_id=(root.stat().st_dev if storage_device_id is None else storage_device_id),
    )


def test_runner_digest_binds_prior_evidence_and_every_p4_013_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve(strict=True)
    payloads = {
        path: f"source:{path.as_posix()}".encode()
        for path in final_data_runner._RUNNER_OWN_SOURCE_PATHS
    }
    observed: list[PurePosixPath] = []

    def stable(_root: Path, relative: PurePosixPath) -> bytes:
        observed.append(relative)
        return payloads[relative]

    monkeypatch.setattr(final_data_runner, "curation_runner_digest", lambda _root: "a" * 64)
    monkeypatch.setattr(final_data_runner, "_stable_runner_file", stable)

    first = final_data_runner.final_data_runner_digest(root)
    assert observed == list(final_data_runner._RUNNER_OWN_SOURCE_PATHS)
    assert PurePosixPath("docs/research/PHASE_03_DATASET_RIGHTS_INVENTORY.md") in observed
    assert PurePosixPath("docs/research/PHASE_04_FINAL_DATA_DISPOSITION.md") in observed

    payloads[PurePosixPath("docs/research/PHASE_04_FINAL_DATA_DISPOSITION.md")] += b"changed"
    assert final_data_runner.final_data_runner_digest(root) != first

    monkeypatch.setattr(final_data_runner, "curation_runner_digest", lambda _root: "b" * 64)
    assert final_data_runner.final_data_runner_digest(root) != first


def test_runner_source_accepts_an_owner_controlled_empty_package_marker(tmp_path: Path) -> None:
    marker = tmp_path / "__init__.py"
    marker.write_bytes(b"")
    marker.chmod(0o644)

    assert (
        final_data_runner._stable_runner_file(
            tmp_path.resolve(strict=True), PurePosixPath("__init__.py")
        )
        == b""
    )


def test_stable_owned_read_enforces_exact_owner_only_regular_file(
    tmp_path: Path,
) -> None:
    source = tmp_path / "evidence.json"
    source.write_bytes(b"evidence")
    source.chmod(0o600)

    assert (
        final_data_runner._stable_owned_bytes(source, expected_size=8, label="test evidence")
        == b"evidence"
    )
    assert (
        final_data_runner._stable_owned_bytes(source, maximum_size=8, label="test evidence")
        == b"evidence"
    )
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unsafe"):
        final_data_runner._stable_owned_bytes(source, expected_size=7, label="test evidence")

    source.chmod(0o640)
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unsafe"):
        final_data_runner._stable_owned_bytes(source, maximum_size=8, label="test evidence")


def test_stable_owned_read_rejects_redirects_and_hardlinks(tmp_path: Path) -> None:
    source = tmp_path / "evidence.json"
    source.write_bytes(b"evidence")
    source.chmod(0o600)
    alias = tmp_path / "alias.json"
    os.link(source, alias)
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unsafe"):
        final_data_runner._stable_owned_bytes(source, expected_size=8, label="test evidence")

    source.unlink()
    alias.unlink()
    target = tmp_path / "target.json"
    target.write_bytes(b"evidence")
    target.chmod(0o600)
    source.symlink_to(target)
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unavailable"):
        final_data_runner._stable_owned_bytes(source, expected_size=8, label="test evidence")


def test_protected_directories_reject_redirects_and_device_mismatch(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    run = workspace.runs / "p4-012d-curation"
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    run.symlink_to(outside, target_is_directory=True)
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unsafe"):
        final_data_runner._safe_run_directory(
            workspace,
            "p4-012d-curation",
            create=False,
            label="test evidence",
        )

    admitted = workspace.admitted / ("a" * 64)
    admitted.mkdir(mode=0o700)
    admitted.chmod(0o700)
    mismatched = _workspace(tmp_path / "other", storage_device_id=tmp_path.stat().st_dev + 1)
    mismatched_admitted = mismatched.admitted / ("a" * 64)
    mismatched_admitted.mkdir(mode=0o700)
    mismatched_admitted.chmod(0o700)
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unsafe"):
        final_data_runner._safe_admitted_directory(mismatched, "a" * 64)


def test_temporal_derivation_requires_every_current_source_exactly_once() -> None:
    evidence = SimpleNamespace(
        characterization_report=SimpleNamespace(sources=()),
        dependency_report=SimpleNamespace(
            sources=(),
            explicit_unknowns=(
                "camera identity",
                "capture timing",
                "facility identity",
                "physical scene identity",
                "temporal sequence",
            ),
        ),
    )
    curation = SimpleNamespace(source_summaries=())

    with pytest.raises(final_data_runner.FinalDataDispositionError, match="unknowns changed"):
        final_data_runner._source_temporal_facts(
            evidence=cast(LoadedCurationEvidence, evidence),
            curation=cast(CurationManifestReportV1, curation),
        )


def _grouping(method: str, *, cross_partitions: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        method=method,
        distinct_groups=400,
        grouped_members=500,
        repeated_groups=350,
        largest_group=10,
        cross_partition_groups=cross_partitions,
    )


def _dependency_grouping(
    grouping: SimpleNamespace,
    *,
    disposition: DependencyDisposition = DependencyDisposition.CONTEXT_ONLY,
) -> SimpleNamespace:
    return SimpleNamespace(
        method=grouping.method,
        disposition=disposition,
        distinct_groups=grouping.distinct_groups,
        grouped_members=grouping.grouped_members,
        repeated_groups=grouping.repeated_groups,
        largest_group=grouping.largest_group,
        cross_publisher_partition_groups=grouping.cross_partition_groups,
    )


def _temporal_evidence() -> tuple[SimpleNamespace, SimpleNamespace]:
    groupings = {
        "addverb-warehouse": (_grouping("publisher-export-prefix", cross_partitions=305),),
        "construction-ppe": (_grouping("publisher-filename-stem"),),
        "loco": (
            _grouping("publisher-dataset-id"),
            _grouping("publisher-parent-path"),
            _grouping("publisher-top-level-path"),
        ),
    }
    counts = {
        "addverb-warehouse": 21_392,
        "construction-ppe": 1_416,
        "loco": 5_593,
    }
    sources = tuple(
        SimpleNamespace(
            source_id=source_id,
            total_media_files=count,
            publisher_groupings=groupings[source_id],
        )
        for source_id, count in counts.items()
    )
    dependency_sources = tuple(
        SimpleNamespace(
            source_id=source.source_id,
            media_scanned=source.total_media_files,
            evidence=tuple(
                _dependency_grouping(
                    grouping,
                    disposition=(
                        DependencyDisposition.IGNORED
                        if grouping.method == "publisher-dataset-id"
                        else (
                            DependencyDisposition.AUTO_CONNECTED
                            if grouping.method
                            in {"publisher-export-prefix", "publisher-top-level-path"}
                            else DependencyDisposition.CONTEXT_ONLY
                        )
                    ),
                )
                for grouping in source.publisher_groupings
            ),
        )
        for source in sources
    )
    evidence = SimpleNamespace(
        characterization_report=SimpleNamespace(sources=sources),
        dependency_report=SimpleNamespace(
            sources=dependency_sources,
            explicit_unknowns=(
                "camera identity",
                "capture timing",
                "facility identity",
                "physical scene identity",
                "temporal sequence",
            ),
        ),
    )
    curation = SimpleNamespace(
        source_summaries=tuple(
            SimpleNamespace(source_id=source_id, media_records=count)
            for source_id, count in counts.items()
        )
    )
    return evidence, curation


def test_temporal_derivation_keeps_context_methods_and_zero_qualification() -> None:
    evidence, curation = _temporal_evidence()

    facts = final_data_runner._source_temporal_facts(
        evidence=cast(LoadedCurationEvidence, evidence),
        curation=cast(CurationManifestReportV1, curation),
    )

    assert tuple(item.source_id for item in facts) == (
        "addverb-warehouse",
        "construction-ppe",
        "loco",
    )
    addverb = facts[0]
    loco = facts[-1]
    assert addverb.context_methods == ("publisher-export-prefix",)
    assert loco.context_methods == ("publisher-parent-path", "publisher-top-level-path")
    assert loco.fixed_camera_provenance is EvidenceState.NOT_PROVIDED
    assert all(item.qualifying_sequence_count == 0 for item in facts)

    evidence.dependency_report.sources[0].evidence[0].grouped_members += 1
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="summaries conflict"):
        final_data_runner._source_temporal_facts(
            evidence=cast(LoadedCurationEvidence, evidence),
            curation=cast(CurationManifestReportV1, curation),
        )


def _negative_record(
    *,
    reason_codes: tuple[str, ...] = ("candidate",),
    uses: tuple[SourceClassUse, ...] = (),
    state: RecordState = RecordState.REFERENCED_ADAPTER_ACCEPTED,
) -> SimpleNamespace:
    return SimpleNamespace(
        annotation_completeness=AnnotationCompleteness.UNKNOWN,
        negative_supervision=NegativeSupervision.PROHIBITED,
        direct_standard_yolo_export_allowed=False,
        publisher_partition_is_final_split=False,
        reason_codes=reason_codes,
        source_labels=tuple(SimpleNamespace(use=value) for value in uses),
        record_state=state,
    )


def test_negative_derivation_counts_overlapping_disqualifiers_exactly() -> None:
    records = (
        _negative_record(
            reason_codes=("no-mapped-positive",),
            uses=(SourceClassUse.BLOCKING_MAPPING_GAP, SourceClassUse.CONTEXT_ONLY),
            state=RecordState.UNREFERENCED_LABEL_NO_MEDIA,
        ),
        _negative_record(
            reason_codes=("no-mapped-positive",),
            uses=(SourceClassUse.EXCLUDED_OUT_OF_SCOPE,),
            state=RecordState.UNREFERENCED_MEDIA,
        ),
        _negative_record(),
    )

    assert final_data_runner._negative_disqualifiers(
        cast(tuple[CurationRecordV1, ...], records)
    ) == {
        NegativeDisqualifier.BLOCKING_MAPPING_GAP: 1,
        NegativeDisqualifier.CONTEXT_ONLY_STATE_LABELS: 1,
        NegativeDisqualifier.EXCLUDED_OUT_OF_SCOPE_LABELS: 1,
        NegativeDisqualifier.NO_SOURCE_MEDIA: 1,
        NegativeDisqualifier.UNREFERENCED_MEDIA: 1,
        NegativeDisqualifier.UNKNOWN_ANNOTATION_COMPLETENESS: 3,
    }


@pytest.mark.parametrize(
    "field_name,value",
    [
        ("annotation_completeness", "COMPLETE"),
        ("negative_supervision", "ALLOWED"),
        ("direct_standard_yolo_export_allowed", True),
        ("publisher_partition_is_final_split", True),
    ],
)
def test_negative_derivation_rejects_any_relaxed_safety_field(
    field_name: str, value: object
) -> None:
    record = _negative_record()
    setattr(record, field_name, value)

    with pytest.raises(final_data_runner.FinalDataDispositionError, match="boundary changed"):
        final_data_runner._negative_disqualifiers(cast(tuple[CurationRecordV1, ...], (record,)))


def test_persistence_is_owner_only_idempotent_and_conflict_detecting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = _workspace(tmp_path)
    report = _current_p4_013_disposition_template("f" * 64)
    monkeypatch.setattr(
        final_data_runner,
        "build_verified_current_p4_013_disposition",
        lambda **_kwargs: report,
    )
    monkeypatch.setattr(
        final_data_runner,
        "open_modeling_workspace",
        lambda *_args, **_kwargs: workspace,
    )

    first = final_data_runner.persist_final_data_disposition(
        report, repository_root=tmp_path, storage_volume=tmp_path
    )
    second = final_data_runner.persist_final_data_disposition(
        report, repository_root=tmp_path, storage_volume=tmp_path
    )
    assert second == first
    assert first.sha256 == hashlib.sha256(first.path.read_bytes()).hexdigest()
    assert first.byte_size == len(first.path.read_bytes())
    assert stat_mode(first.path) == 0o600
    assert (
        final_data_runner.verify_final_data_disposition_persistence(
            report, repository_root=tmp_path, storage_volume=tmp_path
        )
        == first
    )

    content = first.path.read_bytes()
    first.path.write_bytes(bytes((content[0] ^ 1,)) + content[1:])
    first.path.chmod(0o600)
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="conflicts"):
        final_data_runner.persist_final_data_disposition(
            report, repository_root=tmp_path, storage_volume=tmp_path
        )


def stat_mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_sandbox_command_is_exact_and_network_denied(monkeypatch: pytest.MonkeyPatch) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    monkeypatch.setattr(platform, "system", lambda: "Darwin")

    command = final_data_runner.build_sandboxed_final_data_command(
        python_executable=repository_root / ".venv" / "bin" / "python",
        entry_point=repository_root / "scripts" / "phase4_disposition_final_data.py",
        repository_root=repository_root,
        storage_volume=Path("/Volumes/WarehouseData"),
    )

    assert command[:3] == (
        "/usr/bin/sandbox-exec",
        "-p",
        "(version 1)(allow default)(deny network*)",
    )
    assert command[3:6] == (
        os.fspath(repository_root / ".venv" / "bin" / "python"),
        "-I",
        "-B",
    )
    assert command[-2:] == ("--storage-volume", "/Volumes/WarehouseData")


def test_outer_runner_rejects_stderr_and_accepts_only_bound_persisted_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _current_p4_013_disposition_template("a" * 64)
    verified: list[P4013DispositionReportV1] = []
    monkeypatch.setattr(sys, "flags", SimpleNamespace(isolated=1))
    monkeypatch.setattr(
        final_data_runner,
        "final_data_module_provenance_is_exact",
        lambda _root: True,
    )
    monkeypatch.setattr(
        final_data_runner,
        "build_sandboxed_final_data_command",
        lambda **_kwargs: ("safe",),
    )
    monkeypatch.setattr(final_data_runner, "final_data_runner_digest", lambda _root: "a" * 64)
    monkeypatch.setattr(
        final_data_runner,
        "verify_final_data_disposition_persistence",
        lambda value, **_kwargs: verified.append(value),
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=report.canonical_bytes(),
            stderr=b"",
        ),
    )

    actual = final_data_runner.run_sandboxed_final_data_disposition(
        python_executable=tmp_path / "python",
        entry_point=tmp_path / "entry.py",
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )
    assert actual == report
    assert verified == [report]

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=report.canonical_bytes(),
            stderr=b"warning",
        ),
    )
    with pytest.raises(final_data_runner.FinalDataDispositionError, match="execution failed"):
        final_data_runner.run_sandboxed_final_data_disposition(
            python_executable=tmp_path / "python",
            entry_point=tmp_path / "entry.py",
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )
