from __future__ import annotations

import hashlib
import os
import platform
import subprocess
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.modeling import curation_manifests
from warehouse_vpc.modeling.curation import (
    AnnotationCompleteness,
    NegativeSupervision,
    build_current_source_aware_curation_policy,
)
from warehouse_vpc.modeling.curation_manifests import (
    CurationBundleArtifacts,
    CurationManifestError,
    CurationOutcome,
    CurationRecordV1,
    current_curation_bindings,
    parse_characterization_detail,
    parse_dependency_detail,
    persist_curation_bundle,
    verify_curation_bundle,
    verify_curation_persistence,
)
from warehouse_vpc.modeling.intake import ModelingWorkspace


def _sample(character: str) -> str:
    return "sample-" + character * 64


def _line(value: JsonValue) -> bytes:
    return canonical_bytes(value, max_bytes=64 * 1024) + b"\n"


def _groups(source: str, character: str) -> list[JsonValue]:
    methods = {
        "addverb-warehouse": "publisher-export-prefix",
        "construction-ppe": "publisher-filename-stem",
        "loco": "publisher-top-level-path",
    }
    return [{"key_sha256": character * 64, "method": methods[source]}]


def _referenced(
    source: str,
    sample: str,
    labels: tuple[tuple[str, int], ...],
    *,
    character: str,
    accepted: bool = True,
) -> JsonValue:
    return {
        "adapter_accepted": accepted,
        "annotation_sha256": hashlib.sha256(f"annotation-{character}".encode()).hexdigest(),
        "annotation_state": "REFERENCED",
        "declared_annotation_count": sum(count for _, count in labels),
        "flags": [],
        "groups": _groups(source, character),
        "height": 32,
        "issues": [] if accepted else ["invalid-box"],
        "labels": [{"count": count, "name": name} for name, count in sorted(labels)],
        "media_byte_size": 100,
        "media_sha256": character * 64,
        "partition": "train",
        "sample_id": sample,
        "source_id": source,
        "unsupported_fields": [],
        "valid_box_count": sum(count for _, count in labels) if accepted else 0,
        "width": 32,
    }


def _label_only(sample: str) -> JsonValue:
    return {
        "annotation_sha256": "9" * 64,
        "annotation_state": "UNREFERENCED_LABEL_NO_MEDIA",
        "declared_annotation_count": 1,
        "issues": ["unreferenced-label-no-media"],
        "labels": [{"count": 1, "name": "helmet"}],
        "partition": "train",
        "sample_id": sample,
        "source_id": "construction-ppe",
    }


def _characterization_rows() -> tuple[JsonValue, ...]:
    return (
        _referenced("addverb-warehouse", _sample("a"), (("person", 1),), character="a"),
        _referenced(
            "construction-ppe",
            _sample("b"),
            (("Person", 1), ("no_helmet", 1)),
            character="b",
        ),
        _label_only(_sample("d")),
        _referenced("loco", _sample("c"), (("pallet_truck", 1),), character="c"),
    )


def _characterization(rows: tuple[JsonValue, ...] | None = None) -> bytes:
    return b"".join(_line(item) for item in (rows or _characterization_rows()))


def _global(source: str, sample: str) -> str:
    return curation_manifests.dependency_global_sample_id(source, sample)


def _component(global_id: str) -> str:
    return "component-" + hashlib.sha256(global_id.encode("ascii")).hexdigest()


def _dependency() -> bytes:
    media = (
        ("addverb-warehouse", _sample("a"), "a"),
        ("construction-ppe", _sample("b"), "b"),
        ("loco", _sample("c"), "c"),
    )
    samples: list[JsonValue] = []
    for source, sample, character in media:
        samples.append(
            {
                "annotation_state": "REFERENCED",
                "decoded_pixel_sha256": hashlib.sha256(f"pixels-{character}".encode()).hexdigest(),
                "global_sample_id": _global(source, sample),
                "groups": _groups(source, character),
                "media_sha256": character * 64,
                "orientation_variants": [
                    {
                        "dhash_hex": "0" * 16,
                        "phash_hex": "0" * 16,
                        "thumbnail_hex": "00" * 256,
                    }
                ],
                "partition": "train",
                "record_type": "sample",
                "source_id": source,
                "source_sample_id": sample,
            }
        )
    left = _global("addverb-warehouse", _sample("a"))
    right = _global("construction-ppe", _sample("b"))
    pair = sorted((left, right))
    relationship: JsonValue = {
        "confidence": "AMBIGUOUS",
        "disposition": "P4_012_REVIEW",
        "fingerprint_hamming": 1,
        "record_type": "similarity-candidate",
        "sample_ids": cast(JsonValue, pair),
        "thumbnail_l1": 2,
    }
    memberships: list[JsonValue] = [
        {
            "component_id": _component(_global(source, sample)),
            "global_sample_id": _global(source, sample),
            "record_type": "dependency-component-membership",
        }
        for source, sample, _ in media
    ]
    header: JsonValue = {
        "characterization_detail_sha256": "1" * 64,
        "characterization_report_sha256": "2" * 64,
        "policy_sha256": "3" * 64,
        "record_type": "header",
        "runner_bundle_sha256": "4" * 64,
        "schema_version": 1,
    }
    footer: JsonValue = {
        "candidate_pairs": 1,
        "component_pairs": 1,
        "index_comparisons": 1,
        "media_scanned": 3,
        "record_type": "footer",
    }
    return b"".join(_line(item) for item in (header, *samples, relationship, *memberships, footer))


def _bundle(*, source_order: tuple[str, ...] | None = None) -> CurationBundleArtifacts:
    if source_order is None:
        return curation_manifests._build_curation_bundle_from_validated_details(
            _characterization(), _dependency(), runner_bundle_sha256="e" * 64
        )
    return curation_manifests._build_curation_bundle_from_validated_details(
        _characterization(),
        _dependency(),
        runner_bundle_sha256="e" * 64,
        source_order=source_order,
    )


def _shards() -> tuple[curation_manifests.SourceShardArtifact, ...]:
    records = parse_characterization_detail(_characterization())
    dependency = parse_dependency_detail(_dependency())
    policy = build_current_source_aware_curation_policy()
    bindings = current_curation_bindings("e" * 64)
    return tuple(
        curation_manifests.build_source_shard(
            records,
            source_id=source_id,
            policy=policy,
            dependency=dependency,
            bindings=bindings,
        )
        for source_id in curation_manifests.current_curation_source_ids()
    )


def _records_and_dependency() -> tuple[
    tuple[curation_manifests.CharacterizationRecord, ...],
    curation_manifests.DependencyIndex,
]:
    return (
        parse_characterization_detail(_characterization()),
        parse_dependency_detail(_dependency()),
    )


def _verify(bundle: CurationBundleArtifacts) -> None:
    records, dependency = _records_and_dependency()
    verify_curation_bundle(
        bundle,
        characterization_records=records,
        dependency=dependency,
    )


def _repack_source_shard(
    shard: curation_manifests.SourceShardArtifact,
    records: tuple[CurationRecordV1, ...],
) -> curation_manifests.SourceShardArtifact:
    record_payload = b"".join(
        _line(cast(JsonValue, item.model_dump(mode="json"))) for item in records
    )
    header = curation_manifests.CurationShardHeaderV1(
        source_id=shard.source_id,
        bindings=shard.bindings,
    )
    footer = curation_manifests.CurationShardFooterV1(
        source_id=shard.source_id,
        record_count=len(records),
        record_payload_sha256=hashlib.sha256(record_payload).hexdigest(),
    )
    payload = (
        _line(cast(JsonValue, header.model_dump(mode="json")))
        + record_payload
        + _line(cast(JsonValue, footer.model_dump(mode="json")))
    )
    return curation_manifests.SourceShardArtifact(
        bindings=shard.bindings,
        source_id=shard.source_id,
        records=records,
        payload=payload,
    )


def _replace_bundle_payload(
    bundle: CurationBundleArtifacts,
    *,
    artifact_name: str,
    payload: bytes,
) -> CurationBundleArtifacts:
    report_value = bundle.report.model_dump(mode="python")
    prior = getattr(bundle.report, artifact_name)
    report_value[artifact_name] = {
        "sha256": hashlib.sha256(payload).hexdigest(),
        "byte_size": len(payload),
        "row_count": prior.row_count,
    }
    return CurationBundleArtifacts(
        report=curation_manifests.CurationManifestReportV1.model_validate(report_value),
        candidate_manifest=(
            payload if artifact_name == "candidates" else bundle.candidate_manifest
        ),
        disposition_manifest=(
            payload if artifact_name == "dispositions" else bundle.disposition_manifest
        ),
        unresolved_similarity_manifest=(
            payload
            if artifact_name == "unresolved_similarity"
            else bundle.unresolved_similarity_manifest
        ),
    )


def test_bundle_assigns_every_record_once_and_preserves_safety_semantics() -> None:
    bundle = _bundle()

    _verify(bundle)
    assert bundle.report.total_records == 4
    assert bundle.report.media_records == 3
    assert bundle.report.annotation_only_records == 1
    assert {item.name: item.count for item in bundle.report.outcome_counts} == {
        "CANDIDATE": 2,
        "EXCLUDED": 1,
        "GAP": 1,
    }
    assert bundle.report.unresolved_similarity_records == 2
    assert bundle.report.unresolved_similarity_relationships == 1

    candidate_values = [parse_json_strict(item) for item in bundle.candidate_manifest.splitlines()]
    candidates = tuple(CurationRecordV1.model_validate(item) for item in candidate_values)
    mixed = next(item for item in candidates if item.source_id == "construction-ppe")
    assert mixed.annotation_completeness is AnnotationCompleteness.UNKNOWN
    assert mixed.negative_supervision is NegativeSupervision.PROHIBITED
    assert mixed.direct_standard_yolo_export_allowed is False
    assert {item.canonical_class_id.value for item in mixed.mapped_positive_counts} == {"person"}
    assert {item.source_label: item.use for item in mixed.source_labels}["no_helmet"] is not None
    assert b"background" not in bundle.candidate_manifest
    assert b"/Volumes/" not in bundle.candidate_manifest


def test_public_builder_rejects_unbound_evidence() -> None:
    with pytest.raises(CurationManifestError, match="exact admitted evidence"):
        curation_manifests.build_curation_bundle(
            _characterization(), _dependency(), runner_bundle_sha256="e" * 64
        )


def test_source_execution_order_does_not_change_any_final_identity() -> None:
    first = _bundle()
    second = _bundle(source_order=("loco", "addverb-warehouse", "construction-ppe"))

    assert second == first
    assert second.report.content_digest == first.report.content_digest


def test_runner_digest_binds_the_current_source_bundle() -> None:
    repository_root = Path(__file__).resolve().parents[2]

    first = curation_manifests.curation_runner_digest(repository_root)
    second = curation_manifests.curation_runner_digest(repository_root)

    assert first == second
    assert len(first) == 64


def test_runner_digest_binds_runtime_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    first = curation_manifests.curation_runner_digest(repository_root)
    monkeypatch.setattr(platform, "machine", lambda: "changed-machine")

    assert curation_manifests.curation_runner_digest(repository_root) != first


def test_runner_paths_preserve_the_virtual_environment_launcher() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    interpreter = repository_root / ".venv" / "bin" / "python"
    selected, entry, root = curation_manifests._canonical_curation_execution_paths(
        python_executable=interpreter,
        entry_point=repository_root / "scripts" / "phase4_build_curation_manifests.py",
        repository_root=repository_root,
    )

    assert selected == interpreter
    assert selected != interpreter.resolve(strict=True)
    assert entry == repository_root / "scripts" / "phase4_build_curation_manifests.py"
    assert root == repository_root


def test_unknown_and_blocking_labels_fail_closed_to_gap() -> None:
    rows = list(_characterization_rows())
    rows[-1] = _referenced(
        "loco",
        _sample("c"),
        (("forklift", 1), ("future_label", 1)),
        character="c",
    )
    records = parse_characterization_detail(_characterization(tuple(rows)))
    dependency = parse_dependency_detail(_dependency())
    policy = build_current_source_aware_curation_policy()
    shard = curation_manifests.build_source_shard(
        records,
        source_id="loco",
        policy=policy,
        dependency=dependency,
        bindings=current_curation_bindings("e" * 64),
    )

    assert shard.records[0].outcome is CurationOutcome.GAP
    assert shard.records[0].reason_codes == ("unknown-source-label",)


def test_adapter_rejection_precedes_a_blocking_mapping() -> None:
    rows = list(_characterization_rows())
    rows[-1] = _referenced(
        "loco",
        _sample("c"),
        (("pallet_truck", 1),),
        character="c",
        accepted=False,
    )
    records = parse_characterization_detail(_characterization(tuple(rows)))
    shard = curation_manifests.build_source_shard(
        records,
        source_id="loco",
        policy=build_current_source_aware_curation_policy(),
        dependency=parse_dependency_detail(_dependency()),
        bindings=current_curation_bindings("e" * 64),
    )

    assert shard.records[0].outcome is CurationOutcome.QUARANTINED
    assert shard.records[0].reason_codes == ("source-adapter-rejected",)


@pytest.mark.parametrize("bad_value", [True, "1"])
def test_characterization_rejects_non_exact_integer_counts(bad_value: object) -> None:
    rows = list(_characterization_rows())
    referenced = cast(dict[str, JsonValue], rows[0]).copy()
    referenced["declared_annotation_count"] = cast(JsonValue, bad_value)
    rows[0] = referenced

    with pytest.raises(CurationManifestError, match="exact integer"):
        parse_characterization_detail(_characterization(tuple(rows)))


def test_characterization_rejects_noncanonical_float_counts() -> None:
    raw = _characterization().replace(
        b'"declared_annotation_count":1', b'"declared_annotation_count":1.0', 1
    )

    with pytest.raises(CurationManifestError, match="not canonical"):
        parse_characterization_detail(raw)


def test_characterization_rejects_unknown_fields_and_duplicate_identities() -> None:
    rows = list(_characterization_rows())
    changed = cast(dict[str, JsonValue], rows[0]).copy()
    changed["path"] = "/private/source.jpg"
    rows[0] = changed
    with pytest.raises(CurationManifestError, match="fields"):
        parse_characterization_detail(_characterization(tuple(rows)))

    duplicated = _characterization_rows() + (_characterization_rows()[0],)
    with pytest.raises(CurationManifestError, match="duplicated"):
        parse_characterization_detail(_characterization(duplicated))


def test_characterization_rejects_invalid_boxes_promoted_by_accepted_record() -> None:
    rows = list(_characterization_rows())
    changed = cast(dict[str, JsonValue], rows[0]).copy()
    changed["valid_box_count"] = 0
    rows[0] = changed

    with pytest.raises(CurationManifestError, match="counts do not reconcile"):
        parse_characterization_detail(_characterization(tuple(rows)))


def test_dependency_rejects_missing_membership_and_invalid_component() -> None:
    values = [
        cast(dict[str, JsonValue], parse_json_strict(line)) for line in _dependency().splitlines()
    ]
    missing = values[:]
    del missing[-2]
    missing[-1] = missing[-1].copy()
    missing[-1]["media_scanned"] = 3
    with pytest.raises(CurationManifestError, match="membership is incomplete"):
        parse_dependency_detail(b"".join(_line(item) for item in missing))

    invalid = values[:]
    membership = invalid[-2].copy()
    membership["component_id"] = "component-" + "f" * 64
    invalid[-2] = membership
    with pytest.raises(CurationManifestError, match="component identity"):
        parse_dependency_detail(b"".join(_line(item) for item in invalid))


def test_dependency_normalizes_endpoint_order_and_rejects_noncanonical_json() -> None:
    values = [
        cast(dict[str, JsonValue], parse_json_strict(line)) for line in _dependency().splitlines()
    ]
    relationship = values[4].copy()
    relationship["sample_ids"] = list(reversed(cast(list[str], relationship["sample_ids"])))
    values[4] = relationship
    parsed = parse_dependency_detail(b"".join(_line(item) for item in values))
    assert parsed.relationships[0].sample_ids == tuple(
        sorted(cast(list[str], relationship["sample_ids"]))
    )

    noncanonical = _dependency().replace(b'"candidate_pairs":1', b'"candidate_pairs": 1')
    with pytest.raises(CurationManifestError, match="not canonical"):
        parse_dependency_detail(noncanonical)


def test_bundle_verification_detects_protected_artifact_tampering() -> None:
    bundle = _bundle()
    changed = bundle.candidate_manifest.replace(b'"person"', b'"forklift"', 1)
    tampered = curation_manifests.CurationBundleArtifacts(
        report=bundle.report,
        candidate_manifest=changed,
        disposition_manifest=bundle.disposition_manifest,
        unresolved_similarity_manifest=bundle.unresolved_similarity_manifest,
    )

    with pytest.raises((CurationManifestError, ValidationError, ValueError)):
        _verify(tampered)


def test_bundle_verification_recomputes_safe_report_summaries() -> None:
    bundle = _bundle()
    report_value = bundle.report.model_dump(mode="python")
    report_value["reason_counts"] = ({"name": "invented-reason", "count": 4},)
    changed_report = curation_manifests.CurationManifestReportV1.model_validate(report_value)
    tampered = curation_manifests.CurationBundleArtifacts(
        report=changed_report,
        candidate_manifest=bundle.candidate_manifest,
        disposition_manifest=bundle.disposition_manifest,
        unresolved_similarity_manifest=bundle.unresolved_similarity_manifest,
    )

    with pytest.raises(CurationManifestError, match="summaries"):
        _verify(tampered)


def test_bundle_verification_rejects_similarity_lineage_disagreement() -> None:
    bundle = _bundle()
    row = cast(
        dict[str, JsonValue],
        parse_json_strict(bundle.unresolved_similarity_manifest.splitlines()[0]),
    )
    row["component_ids"] = ["component-" + "f" * 64, "component-" + "e" * 64]
    changed = _line(row)
    report_value = bundle.report.model_dump(mode="python")
    report_value["unresolved_similarity"] = {
        "sha256": hashlib.sha256(changed).hexdigest(),
        "byte_size": len(changed),
        "row_count": 1,
    }
    changed_report = curation_manifests.CurationManifestReportV1.model_validate(report_value)
    tampered = curation_manifests.CurationBundleArtifacts(
        report=changed_report,
        candidate_manifest=bundle.candidate_manifest,
        disposition_manifest=bundle.disposition_manifest,
        unresolved_similarity_manifest=changed,
    )

    with pytest.raises(CurationManifestError, match="dependency evidence"):
        _verify(tampered)


@pytest.mark.parametrize(
    "drop_state", ["UNREFERENCED_LABEL_NO_MEDIA", "REFERENCED_ADAPTER_ACCEPTED"]
)
def test_reducer_rejects_a_coherently_rehashed_incomplete_record_universe(
    drop_state: str,
) -> None:
    shards = list(_shards())
    records, dependency = _records_and_dependency()
    index = next(
        index
        for index, shard in enumerate(shards)
        if len(shard.records) > 1
        and any(item.record_state.value == drop_state for item in shard.records)
    )
    target = shards[index]
    retained = tuple(item for item in target.records if item.record_state.value != drop_state)
    shards[index] = _repack_source_shard(target, retained)

    with pytest.raises(CurationManifestError, match="exact characterization"):
        curation_manifests.reduce_source_shards(
            tuple(shards),
            characterization_records=records,
            dependency=dependency,
        )


def test_bundle_verification_rejects_coherently_rehashed_policy_mapping() -> None:
    bundle = _bundle()
    rows = [
        cast(dict[str, JsonValue], parse_json_strict(line))
        for line in bundle.candidate_manifest.splitlines()
    ]
    target = next(item for item in rows if item["source_id"] == "construction-ppe")
    source_labels = cast(list[dict[str, JsonValue]], target["source_labels"])
    no_helmet = next(item for item in source_labels if item["source_label"] == "no_helmet")
    no_helmet["use"] = "POSITIVE_BOX_ONLY"
    no_helmet["canonical_class_id"] = "hard-hat"
    no_helmet["reason_code"] = "invented-positive"
    mapped = cast(list[JsonValue], target["mapped_positive_counts"])
    mapped.append({"canonical_class_id": "hard-hat", "count": 1})
    mapped.sort(key=lambda item: cast(str, cast(dict[str, JsonValue], item)["canonical_class_id"]))
    changed = b"".join(_line(item) for item in rows)
    tampered = _replace_bundle_payload(bundle, artifact_name="candidates", payload=changed)

    with pytest.raises(CurationManifestError, match="exact characterization"):
        _verify(tampered)


def test_bundle_verification_rejects_coherently_rehashed_similarity_metric() -> None:
    bundle = _bundle()
    row = cast(
        dict[str, JsonValue],
        parse_json_strict(bundle.unresolved_similarity_manifest.splitlines()[0]),
    )
    row["fingerprint_hamming"] = 999
    changed = _line(row)
    tampered = _replace_bundle_payload(
        bundle,
        artifact_name="unresolved_similarity",
        payload=changed,
    )

    with pytest.raises(CurationManifestError, match="exact dependency evidence"):
        _verify(tampered)


def test_source_shard_parser_rejects_duplicate_records() -> None:
    shard = _shards()[0]
    duplicated = _repack_source_shard(shard, shard.records + (shard.records[-1],))

    with pytest.raises(CurationManifestError, match="do not reconcile"):
        curation_manifests.parse_source_shard(duplicated.payload)


def test_cli_reports_an_unsafe_workspace_without_a_traceback() -> None:
    repository_root = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        (
            os.fspath(repository_root / ".venv" / "bin" / "python"),
            os.fspath(repository_root / "scripts" / "phase4_build_curation_manifests.py"),
            "--action",
            "combine",
            "--repository-root",
            os.fspath(repository_root),
            "--storage-volume",
            "/tmp",
        ),
        check=False,
        capture_output=True,
        timeout=30,
    )

    assert completed.returncode == 1
    assert completed.stderr == b""
    assert completed.stdout == (
        b'{"failure_code":"source-shard-build-failed","outcome":"FAILED","schema_version":1}'
    )


def test_evidence_root_rejects_a_symlinked_parent(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (runs / "p4-010-characterization").symlink_to(outside, target_is_directory=True)
    workspace = ModelingWorkspace(
        repository_root=tmp_path,
        root=tmp_path,
        incoming=tmp_path / "incoming",
        quarantine=tmp_path / "quarantine",
        admitted=tmp_path / "admitted",
        derived=tmp_path / "derived",
        splits=tmp_path / "splits",
        runs=runs,
        releases=tmp_path / "releases",
    )

    with pytest.raises(CurationManifestError, match="unsafe"):
        curation_manifests._safe_evidence_root(
            workspace,
            "p4-010-characterization",
            label="test evidence",
        )


def test_artifact_root_rejects_redirects_and_device_mismatch(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    artifact_root = runs / "p4-012d-curation"
    artifact_root.symlink_to(outside, target_is_directory=True)
    workspace = ModelingWorkspace(
        repository_root=tmp_path,
        root=tmp_path,
        incoming=tmp_path / "incoming",
        quarantine=tmp_path / "quarantine",
        admitted=tmp_path / "admitted",
        derived=tmp_path / "derived",
        splits=tmp_path / "splits",
        runs=runs,
        releases=tmp_path / "releases",
    )
    with pytest.raises(CurationManifestError, match="unsafe"):
        curation_manifests._safe_artifact_root(workspace)

    artifact_root.unlink()
    mismatched = ModelingWorkspace(
        repository_root=tmp_path,
        root=tmp_path,
        incoming=tmp_path / "incoming",
        quarantine=tmp_path / "quarantine",
        admitted=tmp_path / "admitted",
        derived=tmp_path / "derived",
        splits=tmp_path / "splits",
        runs=runs,
        releases=tmp_path / "releases",
        storage_volume=tmp_path,
        storage_device_id=runs.stat().st_dev + 1,
    )
    with pytest.raises(CurationManifestError, match="unsafe"):
        curation_manifests._safe_artifact_root(mismatched)


def test_persistence_is_owner_only_idempotent_and_rejects_hardlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _bundle()
    runs = tmp_path / "runs"
    runs.mkdir(mode=0o700)
    workspace = ModelingWorkspace(
        repository_root=tmp_path,
        root=tmp_path,
        incoming=tmp_path / "incoming",
        quarantine=tmp_path / "quarantine",
        admitted=tmp_path / "admitted",
        derived=tmp_path / "derived",
        splits=tmp_path / "splits",
        runs=runs,
        releases=tmp_path / "releases",
    )
    monkeypatch.setattr(
        curation_manifests, "open_modeling_workspace", lambda *_args, **_kwargs: workspace
    )
    monkeypatch.setattr(
        curation_manifests, "curation_runner_digest", lambda _repository_root: "e" * 64
    )

    shards = _shards()
    records, dependency = _records_and_dependency()
    stale_bundle = curation_manifests._build_curation_bundle_from_validated_details(
        _characterization(),
        _dependency(),
        runner_bundle_sha256="f" * 64,
    )
    with pytest.raises(CurationManifestError, match="runner binding"):
        persist_curation_bundle(
            stale_bundle,
            characterization_records=records,
            dependency=dependency,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )
    shard_persistence = tuple(
        curation_manifests.persist_source_shard(
            shard,
            characterization_records=records,
            dependency=dependency,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )
        for shard in shards
    )
    assert (
        curation_manifests.load_current_source_shards(
            repository_root=tmp_path,
            storage_volume=tmp_path,
            bindings=current_curation_bindings("e" * 64),
        )
        == shards
    )
    assert all(item.path.stat().st_mode & 0o777 == 0o600 for item in shard_persistence)

    first = persist_curation_bundle(
        bundle,
        characterization_records=records,
        dependency=dependency,
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )
    second = persist_curation_bundle(
        bundle,
        characterization_records=records,
        dependency=dependency,
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )
    assert first == second
    assert (
        verify_curation_persistence(
            bundle.report,
            characterization_records=records,
            dependency=dependency,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )
        == first
    )
    assert all(
        path.stat().st_mode & 0o777 == 0o600
        for path in (
            first.report_path,
            first.candidate_path,
            first.disposition_path,
            first.unresolved_similarity_path,
        )
    )

    alias = tmp_path / "alias.jsonl"
    os.link(first.candidate_path, alias)
    with pytest.raises(CurationManifestError, match="unsafe"):
        verify_curation_persistence(
            bundle.report,
            characterization_records=records,
            dependency=dependency,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )
