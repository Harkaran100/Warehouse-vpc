from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import cast

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling import dependencies
from warehouse_vpc.modeling.characterization import (
    CharacterizationOutcome,
    DataCharacterizationReportV1,
    SourceCharacterizationFacts,
)
from warehouse_vpc.modeling.dependencies import (
    DataDependencyReportV1,
    DependencyConfidence,
    DependencyDisposition,
    DependencyFailureCode,
    DependencyOutcome,
    build_sandboxed_dependency_command,
    dependency_policy_sha256,
    execute_network_denied_dependency_analysis,
    persist_dependency_artifacts,
    run_sandboxed_dependency_analysis,
    verify_dependency_persistence,
)
from warehouse_vpc.modeling.intake import AdmissionResult, ModelingWorkspace
from warehouse_vpc.modeling.source_adapters import source_sample_identity


def _detail(
    *,
    source: str,
    sample: str,
    media: str,
    partition: str,
    groups: tuple[tuple[str, str], ...],
    annotation_state: str = "REFERENCED",
) -> dependencies._DetailRecord:
    return dependencies._DetailRecord(
        source_id=source,
        sample_id=sample,
        media_sha256=media,
        media_byte_size=100,
        width=32,
        height=32,
        annotation_state=annotation_state,
        partition=partition,
        groups=groups,
    )


def _descriptor(
    *,
    source: str,
    sample: str,
    media: str,
    pixels: str,
    phash: int,
    dhash: int,
    thumb: int,
    partition: str,
    groups: tuple[tuple[str, str], ...],
    annotation_state: str = "REFERENCED",
) -> dependencies._Descriptor:
    detail = _detail(
        source=source,
        sample=sample,
        media=media,
        partition=partition,
        groups=groups,
        annotation_state=annotation_state,
    )
    return dependencies._Descriptor(
        global_id=dependencies._global_id(source, sample),
        detail=detail,
        decoded_pixel_sha256=pixels,
        phash=phash,
        dhash=dhash,
        thumbnail=bytes([thumb]) * 256,
    )


def _fixture_descriptors() -> tuple[dependencies._Descriptor, ...]:
    dataset = "1" * 64
    addverb_group = "2" * 64
    loco_top = "3" * 64
    construction_stem = "4" * 64
    return tuple(
        sorted(
            (
                _descriptor(
                    source="addverb-warehouse",
                    sample="a",
                    media="a" * 64,
                    pixels="b" * 64,
                    phash=0,
                    dhash=0,
                    thumb=10,
                    partition="train",
                    groups=(("publisher-export-prefix", addverb_group),),
                ),
                _descriptor(
                    source="addverb-warehouse",
                    sample="b",
                    media="c" * 64,
                    pixels="d" * 64,
                    phash=1,
                    dhash=0,
                    thumb=11,
                    partition="valid",
                    groups=(("publisher-export-prefix", addverb_group),),
                ),
                _descriptor(
                    source="loco",
                    sample="c",
                    media="e" * 64,
                    pixels="f" * 64,
                    phash=0xFFFF,
                    dhash=0xFFFF,
                    thumb=200,
                    partition="unspecified",
                    groups=(
                        ("publisher-dataset-id", dataset),
                        ("publisher-parent-path", "5" * 64),
                        ("publisher-top-level-path", loco_top),
                    ),
                ),
                _descriptor(
                    source="loco",
                    sample="d",
                    media="6" * 64,
                    pixels="7" * 64,
                    phash=0xFFFE,
                    dhash=0xFFFF,
                    thumb=201,
                    partition="unreferenced",
                    groups=(
                        ("publisher-dataset-id", dataset),
                        ("publisher-parent-path", "8" * 64),
                        ("publisher-top-level-path", loco_top),
                    ),
                    annotation_state="UNREFERENCED",
                ),
                _descriptor(
                    source="construction-ppe",
                    sample="e",
                    media="9" * 64,
                    pixels="0" * 64,
                    phash=0xAAAA,
                    dhash=0xAAAA,
                    thumb=90,
                    partition="train",
                    groups=(("publisher-filename-stem", construction_stem),),
                ),
                _descriptor(
                    source="construction-ppe",
                    sample="f",
                    media="1" * 64,
                    pixels="2" * 64,
                    phash=0xAAAB,
                    dhash=0xAAAA,
                    thumb=91,
                    partition="validation",
                    groups=(("publisher-filename-stem", construction_stem),),
                ),
                # A different Addverb publisher component creates an ambiguous
                # similarity candidate with sample a, but must not be auto-connected.
                _descriptor(
                    source="addverb-warehouse",
                    sample="g",
                    media="3" * 64,
                    pixels="4" * 64,
                    phash=2,
                    dhash=0,
                    thumb=12,
                    partition="test",
                    groups=(("publisher-export-prefix", "a" * 64),),
                ),
            ),
            key=lambda item: item.global_id,
        )
    )


def test_policy_is_frozen_deterministic_and_never_auto_connects_perceptual_hashes() -> None:
    assert dependency_policy_sha256() == (
        "c6228b588c0a1df27c785a4297a0ff85beee5ef3f2ee2605b47fd4588337a671"
    )
    assert dependencies.SIMILARITY_INDEX_BLOCKS == dependencies.SIMILARITY_HAMMING_RADIUS + 1


def test_multi_index_is_complete_within_declared_hamming_radius() -> None:
    base = int("1234567890abcdef1234567890abcdef", 16)
    for bit_count in range(dependencies.SIMILARITY_HAMMING_RADIUS + 1):
        changed = base
        for bit in range(bit_count):
            changed ^= 1 << (bit * 11 % 128)
        assert any(
            left == right
            for left, right in zip(
                dependencies._block_fragments(base),
                dependencies._block_fragments(changed),
                strict=True,
            )
        )


def test_grouping_binds_only_frozen_exact_pixel_and_publisher_evidence() -> None:
    artifacts = dependencies._analyze_descriptors(_fixture_descriptors(), runner_sha256="f" * 64)
    report = artifacts.report

    assert report.outcome is DependencyOutcome.COMPLETE
    assert report.total_media_scanned == 7
    assert report.connected_components is not None
    assert report.connected_components.components == 5
    assert report.connected_components.non_singleton_components == 2
    assert report.similarity is not None
    assert report.similarity.candidate_pairs >= 1
    assert report.similarity.candidate_component_pairs >= 1
    loco = next(item for item in report.sources if item.source_id == "loco")
    methods = {item.method: item for item in loco.evidence}
    assert methods["publisher-top-level-path"].disposition is DependencyDisposition.AUTO_CONNECTED
    assert methods["publisher-parent-path"].disposition is DependencyDisposition.CONTEXT_ONLY
    assert methods["publisher-dataset-id"].disposition is DependencyDisposition.IGNORED
    assert methods["publisher-dataset-id"].confidence is DependencyConfidence.UNKNOWN
    construction = next(item for item in report.sources if item.source_id == "construction-ppe")
    construction_methods = {item.method: item for item in construction.evidence}
    assert (
        construction_methods["publisher-filename-stem"].disposition
        is DependencyDisposition.CONTEXT_ONLY
    )


def test_historical_dependency_report_contract_remains_readable() -> None:
    report = dependencies._analyze_descriptors(
        _fixture_descriptors(), runner_sha256="f" * 64
    ).report
    payload = report.model_dump(mode="python")
    payload.update(
        authorization_reference="p4-011",
        policy_sha256=dependencies._HISTORICAL_DEPENDENCY_POLICY_SHA256,
        characterization_report_sha256=dependencies._HISTORICAL_P4_010_REPORT_SHA256,
        characterization_detail_sha256=dependencies._HISTORICAL_P4_010_DETAIL_SHA256,
    )
    payload["sources"] = tuple(
        {**item, "source_id": "sh17"} if item["source_id"] == "construction-ppe" else item
        for item in payload["sources"]
    )

    historical = DataDependencyReportV1.model_validate(payload)

    assert DataDependencyReportV1.from_json(historical.canonical_bytes()) == historical
    assert historical.authorization_reference == "p4-011"


def test_exact_bytes_and_exact_pixels_connect_across_sources() -> None:
    values = list(_fixture_descriptors())
    first, last = values[0], values[-1]
    values[-1] = dependencies._Descriptor(
        global_id=last.global_id,
        detail=dependencies._DetailRecord(
            source_id=last.detail.source_id,
            sample_id=last.detail.sample_id,
            media_sha256=first.detail.media_sha256,
            media_byte_size=last.detail.media_byte_size,
            width=last.detail.width,
            height=last.detail.height,
            annotation_state=last.detail.annotation_state,
            partition=last.detail.partition,
            groups=last.detail.groups,
        ),
        decoded_pixel_sha256=first.decoded_pixel_sha256,
        phash=last.phash,
        dhash=last.dhash,
        thumbnail=last.thumbnail,
    )
    report = dependencies._analyze_descriptors(tuple(values), runner_sha256="f" * 64).report
    assert report.exact_media_evidence is not None
    assert report.exact_media_evidence.repeated_groups >= 1
    assert report.connected_components is not None
    assert report.connected_components.cross_source_components >= 1


def test_publisher_partition_crossing_is_scoped_within_one_source() -> None:
    left = _descriptor(
        source="addverb-warehouse",
        sample="left",
        media="a" * 64,
        pixels="b" * 64,
        phash=0,
        dhash=0,
        thumb=0,
        partition="train",
        groups=(),
    )
    other_source = _descriptor(
        source="construction-ppe",
        sample="other",
        media="c" * 64,
        pixels="d" * 64,
        phash=0,
        dhash=0,
        thumb=0,
        partition="val",
        groups=(),
    )
    same_source = _descriptor(
        source="addverb-warehouse",
        sample="same",
        media="e" * 64,
        pixels="f" * 64,
        phash=0,
        dhash=0,
        thumb=0,
        partition="valid",
        groups=(),
    )

    assert not dependencies._partition_crosses([left, other_source])
    assert not dependencies._candidate_pair_crosses_publisher_partition(left, other_source)
    assert dependencies._partition_crosses([left, same_source])
    assert dependencies._candidate_pair_crosses_publisher_partition(left, same_source)


def test_characterization_detail_excludes_construction_label_only_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report_bytes = b"fixture-report"
    detail_bytes = (
        b'{"annotation_state":"REFERENCED","groups":[{"key_sha256":"'
        + b"b" * 64
        + b'","method":"publisher-filename-stem"}],"height":32,'
        b'"media_byte_size":100,"media_sha256":"'
        + b"a"
        * 64
        + b'","partition":"train","sample_id":"sample-media",'
        b'"source_id":"construction-ppe","width":32}\n'
        b'{"annotation_state":"UNREFERENCED_LABEL_NO_MEDIA",'
        b'"declared_annotation_count":2,"partition":"train",'
        b'"sample_id":"sample-label-only","source_id":"construction-ppe"}\n'
    )
    report_sha256 = hashlib.sha256(report_bytes).hexdigest()
    detail_sha256 = hashlib.sha256(detail_bytes).hexdigest()
    source = SourceCharacterizationFacts.model_construct(
        total_media_files=1,
        unreferenced_annotation_records=1,
    )
    report = DataCharacterizationReportV1.model_construct(
        outcome=CharacterizationOutcome.COMPLETE,
        authorization_reference="p4-010b",
        protected_detail_sha256=detail_sha256,
        protected_detail_byte_size=len(detail_bytes),
        sources=(source,),
    )

    def parse_report(
        _cls: type[DataCharacterizationReportV1], raw: bytes | str
    ) -> DataCharacterizationReportV1:
        assert raw == report_bytes
        return report

    def content_digest(_report: DataCharacterizationReportV1) -> str:
        return report_sha256

    def read_fixture(_path: Path, *, maximum_bytes: int, label: str) -> bytes:
        if label == "P4-010 report":
            assert maximum_bytes == dependencies.MAX_DEPENDENCY_REPORT_BYTES
            return report_bytes
        assert label == "P4-010B detail"
        assert maximum_bytes == len(detail_bytes)
        return detail_bytes

    monkeypatch.setattr(dependencies, "P4_010B_REPORT_SHA256", report_sha256)
    monkeypatch.setattr(dependencies, "P4_010B_DETAIL_SHA256", detail_sha256)
    monkeypatch.setattr(dependencies, "P4_010B_DETAIL_BYTE_SIZE", len(detail_bytes))
    monkeypatch.setattr(
        DataCharacterizationReportV1,
        "from_json",
        classmethod(parse_report),
    )
    monkeypatch.setattr(
        DataCharacterizationReportV1,
        "content_digest",
        property(content_digest),
    )
    monkeypatch.setattr(dependencies, "_stable_regular_bytes", read_fixture)
    workspace = cast(ModelingWorkspace, SimpleNamespace(runs=tmp_path))

    loaded_report, records = dependencies._load_characterization_detail(workspace)

    assert loaded_report is report
    assert set(records) == {("construction-ppe", "sample-media")}
    assert records[("construction-ppe", "sample-media")].media_sha256 == "a" * 64


def test_source_samples_maps_the_exact_construction_tree_and_rejects_extras(
    tmp_path: Path,
) -> None:
    input_directories = {
        name: tmp_path / name for name in ("addverb", "construction-ppe", "loco-media")
    }
    for partition in ("test", "train", "valid"):
        (input_directories["addverb"] / "payload" / partition / "images").mkdir(parents=True)
    for partition in ("test", "train", "val"):
        (input_directories["construction-ppe"] / "payload" / "images" / partition).mkdir(
            parents=True
        )
    (input_directories["loco-media"] / "payload").mkdir(parents=True)
    construction_image = (
        input_directories["construction-ppe"] / "payload" / "images" / "val" / "ppe.jpg"
    )
    construction_image.write_bytes(b"fixture")
    sample_id = source_sample_identity(PurePosixPath("images", "val", "ppe.jpg"))
    records = {
        ("construction-ppe", sample_id): _detail(
            source="construction-ppe",
            sample=sample_id,
            media="a" * 64,
            partition="val",
            groups=(("publisher-filename-stem", "b" * 64),),
        )
    }
    inputs = cast(
        dict[str, AdmissionResult],
        {
            name: SimpleNamespace(directory=directory)
            for name, directory in input_directories.items()
        },
    )

    samples = dependencies._source_samples(inputs, records)

    assert len(samples) == 1
    assert samples[0].detail.source_id == "construction-ppe"
    assert samples[0].detail.sample_id == sample_id
    assert samples[0].path == construction_image

    extra_image = (
        input_directories["construction-ppe"] / "payload" / "images" / "train" / "extra.jpeg"
    )
    extra_image.write_bytes(b"fixture")
    with pytest.raises(ValueError, match="live source tree"):
        dependencies._source_samples(inputs, records)


def test_candidate_bound_fails_instead_of_truncating(monkeypatch: pytest.MonkeyPatch) -> None:
    descriptors = _fixture_descriptors()
    union = dependencies._UnionFind([item.global_id for item in descriptors])
    monkeypatch.setattr(dependencies, "MAX_INDEX_COMPARISONS", 1)
    with pytest.raises(dependencies.DependencyBoundError, match="comparison bound"):
        dependencies._similarity_candidates(descriptors, union)


def test_thumbnail_threshold_uses_exact_mean_without_flooring() -> None:
    values = list(_fixture_descriptors())
    left = values[0]
    right = values[-1]
    values[-1] = dependencies._Descriptor(
        global_id=right.global_id,
        detail=right.detail,
        decoded_pixel_sha256=right.decoded_pixel_sha256,
        phash=left.phash,
        dhash=left.dhash,
        thumbnail=bytes([dependencies.SIMILARITY_THUMBNAIL_MAE + 1])
        + bytes([dependencies.SIMILARITY_THUMBNAIL_MAE]) * 255,
    )
    values[0] = dependencies._Descriptor(
        global_id=left.global_id,
        detail=left.detail,
        decoded_pixel_sha256=left.decoded_pixel_sha256,
        phash=left.phash,
        dhash=left.dhash,
        thumbnail=bytes(256),
    )
    union = dependencies._UnionFind([item.global_id for item in values])
    pairs, _, _ = dependencies._similarity_candidates(tuple(values), union)
    assert not any(
        {item.global_id for item in pair[:2]} == {left.global_id, right.global_id} for pair in pairs
    )


def test_descriptor_is_mirror_invariant_but_pixel_identity_is_not(tmp_path: Path) -> None:
    image = np.zeros((32, 32, 3), dtype=np.uint8)
    image[3:20, 2:8] = (20, 140, 250)
    image[21:29, 14:30] = (220, 30, 60)
    mirror = cv2.flip(image, 1)
    values: list[dependencies._Descriptor] = []
    for name, value in (("left", image), ("right", mirror)):
        ok, encoded = cv2.imencode(".png", value)
        assert ok
        content = encoded.tobytes()
        path = tmp_path / f"{name}.png"
        path.write_bytes(content)
        detail = dependencies._DetailRecord(
            source_id="source",
            sample_id=name,
            media_sha256=hashlib.sha256(content).hexdigest(),
            media_byte_size=len(content),
            width=32,
            height=32,
            annotation_state="REFERENCED",
            partition="train",
            groups=(),
        )
        values.append(dependencies._descriptor(dependencies._SourceSample(detail, path)))
    assert values[0].fingerprint == values[1].fingerprint
    assert values[0].orientation_variants == values[1].orientation_variants
    assert values[0].thumbnail == values[1].thumbnail
    assert values[0].decoded_pixel_sha256 != values[1].decoded_pixel_sha256


def test_perturbed_mirror_remains_a_similarity_candidate() -> None:
    image = np.random.RandomState(3443).randint(0, 256, (64, 64)).astype(np.uint8)
    perturbed_mirror = cv2.flip(image, 1)
    assert perturbed_mirror[0, 0] == 243
    perturbed_mirror[0, 0] = 244

    values: list[dependencies._Descriptor] = []
    for sample, value in (("original", image), ("perturbed-mirror", perturbed_mirror)):
        variants = sorted(
            (
                dependencies._phash64(orientation),
                dependencies._dhash64(orientation),
                cv2.resize(orientation, (16, 16), interpolation=cv2.INTER_AREA).tobytes(),
            )
            for orientation in (value, cv2.flip(value, 1))
        )
        first, second = variants
        values.append(
            dependencies._Descriptor(
                global_id=dependencies._global_id("source", sample),
                detail=_detail(
                    source="source",
                    sample=sample,
                    media=hashlib.sha256(value.tobytes()).hexdigest(),
                    partition="train",
                    groups=(),
                ),
                decoded_pixel_sha256=hashlib.sha256(b"pixels" + value.tobytes()).hexdigest(),
                phash=first[0],
                dhash=first[1],
                thumbnail=first[2],
                alternate_phash=second[0],
                alternate_dhash=second[1],
                alternate_thumbnail=second[2],
            )
        )
    descriptors = tuple(sorted(values, key=lambda item: item.global_id))
    # The former one-orientation canonicalization missed this pair.
    assert (descriptors[0].fingerprint ^ descriptors[1].fingerprint).bit_count() > 10

    union = dependencies._UnionFind([item.global_id for item in descriptors])
    pairs, _, _ = dependencies._similarity_candidates(descriptors, union)

    assert len(pairs) == 1
    assert pairs[0][2:] == (0, 0)


def test_safe_report_excludes_sample_ids_paths_and_media() -> None:
    artifacts = dependencies._analyze_descriptors(_fixture_descriptors(), runner_sha256="f" * 64)
    safe = artifacts.report.canonical_bytes()
    assert b"sample-" not in safe
    assert b"/private/" not in safe
    assert b"thumbnail_hex" not in safe
    assert b"sample-" in artifacts.protected_detail
    assert b"thumbnail_hex" in artifacts.protected_detail
    assert b'"record_type":"dependency-component-membership"' in artifacts.protected_detail
    assert max(len(line) for line in artifacts.protected_detail.splitlines()) < 64 * 1024


def test_complete_report_is_strict_and_failed_report_is_minimal() -> None:
    report = dependencies._analyze_descriptors(
        _fixture_descriptors(), runner_sha256="f" * 64
    ).report
    assert DataDependencyReportV1.from_json(report.canonical_bytes()) == report
    failed = DataDependencyReportV1(
        outcome=DependencyOutcome.FAILED,
        failure_code=DependencyFailureCode.SOURCE_SCAN_FAILED,
        sources=(),
        explicit_unknowns=(),
    )
    assert failed.runner_bundle_sha256 is None
    with pytest.raises(ValidationError):
        DataDependencyReportV1.model_validate(
            {**failed.model_dump(mode="json"), "total_media_scanned": 1}
        )
    with pytest.raises(ValidationError):
        DataDependencyReportV1.model_validate(
            {
                **report.model_dump(mode="json"),
                "characterization_detail_sha256": "0" * 64,
            }
        )


def test_network_denied_entry_rejects_direct_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WAREHOUSE_VPC_P4_011_NETWORK_SANDBOX", raising=False)
    report = execute_network_denied_dependency_analysis(
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )
    assert report.outcome is DependencyOutcome.FAILED
    assert report.failure_code is DependencyFailureCode.SANDBOX_EXECUTION_FAILED


def test_sandbox_command_is_exact_and_has_no_secret_argument(tmp_path: Path) -> None:
    root = tmp_path / "repository"
    entry = root / "scripts" / "phase4_analyze_dependencies.py"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(b"fixture")
    interpreter = root / ".venv" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"fixture")
    interpreter.chmod(0o700)
    storage = tmp_path / "storage"
    storage.mkdir()
    command = build_sandboxed_dependency_command(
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
    assert not any("token" in value.lower() or "password" in value.lower() for value in command)
    assert os.fspath(storage) in command


def test_persistence_is_owner_only_idempotent_and_detects_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts = dependencies._analyze_descriptors(_fixture_descriptors(), runner_sha256="f" * 64)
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
        dependencies, "open_modeling_workspace", lambda *_args, **_kwargs: workspace
    )

    first = persist_dependency_artifacts(
        artifacts, repository_root=tmp_path, storage_volume=tmp_path
    )
    second = persist_dependency_artifacts(
        artifacts, repository_root=tmp_path, storage_volume=tmp_path
    )

    assert first == second
    assert first.report_path.stat().st_mode & 0o777 == 0o600
    assert first.protected_detail_path.stat().st_mode & 0o777 == 0o600
    assert (
        verify_dependency_persistence(
            artifacts.report, repository_root=tmp_path, storage_volume=tmp_path
        )
        == first
    )

    first.report_path.chmod(0o644)
    with pytest.raises(ValueError, match="identity conflicts"):
        persist_dependency_artifacts(artifacts, repository_root=tmp_path, storage_volume=tmp_path)


def test_child_classifies_persistence_failure_without_exposing_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts = dependencies._analyze_descriptors(_fixture_descriptors(), runner_sha256="f" * 64)
    monkeypatch.setenv("WAREHOUSE_VPC_P4_011_NETWORK_SANDBOX", "1")
    monkeypatch.setattr(sys, "flags", SimpleNamespace(isolated=1))
    monkeypatch.setattr(dependencies, "dependency_module_provenance_is_exact", lambda _root: True)
    monkeypatch.setattr(dependencies, "analyze_admitted_dependencies", lambda **_kwargs: artifacts)
    monkeypatch.setattr(
        dependencies,
        "persist_dependency_artifacts",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("fixture")),
    )

    report = execute_network_denied_dependency_analysis(
        repository_root=tmp_path, storage_volume=tmp_path
    )

    assert report.outcome is DependencyOutcome.FAILED
    assert report.failure_code is DependencyFailureCode.REPORT_PERSISTENCE_FAILED
    assert report.protected_detail_sha256 is None


def test_timeout_rechecks_runner_integrity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repository"
    entry = root / "scripts" / "phase4_analyze_dependencies.py"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(b"fixture")
    interpreter = root / ".venv" / "bin" / "python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"fixture")
    interpreter.chmod(0o700)
    storage = tmp_path / "storage"
    storage.mkdir()
    monkeypatch.setattr(sys, "flags", SimpleNamespace(isolated=1))
    monkeypatch.setattr(dependencies, "dependency_module_provenance_is_exact", lambda _root: True)
    runner_digests = iter(("a" * 64, "b" * 64))
    monkeypatch.setattr(
        dependencies, "dependency_runner_digest", lambda _root: next(runner_digests)
    )

    def timeout(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(cmd="fixture", timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout)

    report = run_sandboxed_dependency_analysis(
        python_executable=interpreter,
        entry_point=entry,
        repository_root=root,
        storage_volume=storage,
    )

    assert report.failure_code is DependencyFailureCode.RUNNER_INTEGRITY_FAILED
