from __future__ import annotations

import hashlib
import importlib
import importlib.machinery
import importlib.util
import os
import py_compile
import subprocess
import sys
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError

from scripts import phase4_characterize_data
from warehouse_vpc.modeling import characterization
from warehouse_vpc.modeling.annotations import (
    SourceAnnotation,
    SourceBox,
    SourceCoordinateFormat,
    SourceLabelQuality,
    SourceVisibility,
)
from warehouse_vpc.modeling.characterization import (
    CharacterizationArtifacts,
    CharacterizationFailureCode,
    CharacterizationOutcome,
    DataCharacterizationReportV1,
    build_sandboxed_characterization_command,
    characterization_counting_policy_sha256,
    characterization_runner_digest,
    execute_network_denied_characterization,
    persist_characterization_artifacts,
    run_sandboxed_characterization,
    verify_characterization_persistence,
)
from warehouse_vpc.modeling.construction_ppe import (
    CONSTRUCTION_PPE_INVENTORY_SHA256,
    CONSTRUCTION_PPE_SHA256,
    CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
)
from warehouse_vpc.modeling.intake import ModelingWorkspace
from warehouse_vpc.modeling.source_adapters import (
    SourceAdapterError,
    inspect_voc_source_record,
    parse_voc_source_annotation,
    source_sample_identity,
)


def _annotation(label: str = "person") -> SourceAnnotation:
    return SourceAnnotation(
        source_annotation_id="annotation-1",
        source_label=label,
        label_quality=SourceLabelQuality.RESOLVED,
        box=SourceBox(
            coordinate_format=SourceCoordinateFormat.PIXEL_XYXY,
            values=(1.0, 2.0, 9.0, 8.0),
        ),
        visibility=SourceVisibility.VISIBLE,
    )


def _binding(
    *,
    blob_sha256: str = "a" * 64,
    source_manifest_sha256: str = "b" * 64,
    content_inventory_sha256: str = "c" * 64,
) -> characterization.AdmittedInputBinding:
    return characterization.AdmittedInputBinding(
        blob_sha256=blob_sha256,
        source_manifest_sha256=source_manifest_sha256,
        content_inventory_sha256=content_inventory_sha256,
        archive_member_count=3,
        extracted_byte_size=100,
    )


def _facts(
    source_id: str = "source-a",
) -> tuple[characterization.SourceCharacterizationFacts, bytes]:
    source_contracts = {
        "addverb-warehouse": (
            "yolo-directory-v1",
            "93669cd9dd366c85dd7d80b51685eb54f4ed1c9fbe9e60a30c4051c830ca35fd",
            (
                _binding(
                    blob_sha256=characterization.ADDVERB_SHA256,
                    source_manifest_sha256=characterization.ADDVERB_SOURCE_MANIFEST_SHA256,
                    content_inventory_sha256=characterization.ADDVERB_INVENTORY_SHA256,
                ),
            ),
        ),
        "loco": (
            "coco-detection-v1",
            "f95ddc010f1700f798bb15ab141452dfd78027897ab50361e73d1c7def19267a",
            (
                _binding(
                    blob_sha256=characterization.LOCO_ANNOTATION_SHA256,
                    source_manifest_sha256=(
                        characterization.LOCO_ANNOTATION_SOURCE_MANIFEST_SHA256
                    ),
                    content_inventory_sha256=(
                        "f77381cf2cd4a59b500f8f4d7a1bd98a9996b6700e462656c453876ad88ba3d2"
                    ),
                ),
                _binding(
                    blob_sha256=characterization.LOCO_MEDIA_SHA256,
                    source_manifest_sha256=characterization.LOCO_MEDIA_SOURCE_MANIFEST_SHA256,
                    content_inventory_sha256=characterization.LOCO_MEDIA_INVENTORY_SHA256,
                ),
            ),
        ),
        "construction-ppe": (
            "construction-ppe-yolo-v1",
            characterization._construction_ppe_adapter_query_sha256(),
            (
                _binding(
                    blob_sha256=CONSTRUCTION_PPE_SHA256,
                    source_manifest_sha256=CONSTRUCTION_PPE_SOURCE_MANIFEST_SHA256,
                    content_inventory_sha256=CONSTRUCTION_PPE_INVENTORY_SHA256,
                ),
            ),
        ),
        "sh17": (
            "pascal-voc-v1",
            "2ab6e92e036f10568c22c42d15bc8a83c661e797c7de1d370e08f42743643176",
            (
                _binding(
                    blob_sha256=characterization.SH17_SHA256,
                    source_manifest_sha256=characterization.SH17_SOURCE_MANIFEST_SHA256,
                    content_inventory_sha256=characterization.SH17_INVENTORY_SHA256,
                ),
            ),
        ),
    }
    adapter_id, adapter_query_sha256, bindings = source_contracts.get(
        source_id,
        ("fixture-adapter-v1", "d" * 64, (_binding(),)),
    )
    accumulator = characterization._SourceAccumulator(
        source_id=source_id,
        adapter_id=adapter_id,
        adapter_query_sha256=adapter_query_sha256,
        input_bindings=bindings,
    )
    accumulator.add_record(
        characterization._ObservedRecord(
            source_id=source_id,
            sample_id="sample-a",
            partition="train",
            group_keys=(("publisher-group", "1" * 64),),
            media_sha256="2" * 64,
            media_byte_size=20,
            width=10,
            height=10,
            annotation_sha256="3" * 64,
            declared_labels=("person",),
            valid_annotations=(_annotation(),),
            adapter_accepted=True,
        )
    )
    accumulator.add_record(
        characterization._ObservedRecord(
            source_id=source_id,
            sample_id="sample-b",
            partition="validation",
            group_keys=(("publisher-group", "1" * 64),),
            media_sha256="2" * 64,
            media_byte_size=20,
            width=10,
            height=10,
            annotation_sha256="3" * 64,
            declared_labels=("forklift",),
            valid_annotations=(),
            adapter_accepted=False,
            issue_codes=("annotation-box-outside-media",),
        )
    )
    accumulator.add_unreferenced_media(
        characterization._ObservedMediaOnly(
            source_id=source_id,
            sample_id="sample-c",
            group_keys=(("publisher-group", "4" * 64),),
            media_sha256="5" * 64,
            media_byte_size=30,
            width=20,
            height=10,
        )
    )
    accumulator.objective["source-declared-fact"] = 7
    return accumulator.finish(), bytes(accumulator.detail)


def _complete_artifacts() -> CharacterizationArtifacts:
    first, first_detail = _facts("addverb-warehouse")
    second, second_detail = _facts("loco")
    third, third_detail = _facts("construction-ppe")
    detail = first_detail + third_detail + second_detail
    report = DataCharacterizationReportV1(
        outcome=CharacterizationOutcome.COMPLETE,
        runner_bundle_sha256="6" * 64,
        counting_policy_sha256=characterization_counting_policy_sha256(),
        protected_detail_sha256=hashlib.sha256(detail).hexdigest(),
        protected_detail_byte_size=len(detail),
        sources=(third, first, second),
    )
    return CharacterizationArtifacts(report=report, protected_detail=detail)


def _canonical_runner_paths(tmp_path: Path) -> tuple[Path, Path, Path]:
    repository_root = tmp_path / "repository"
    entry_point = repository_root / "scripts" / "phase4_characterize_data.py"
    entry_point.parent.mkdir(parents=True)
    entry_point.write_bytes(b"fixture")
    python_executable = repository_root / ".venv" / "bin" / "python"
    python_executable.parent.mkdir(parents=True)
    python_executable.write_bytes(b"fixture")
    python_executable.chmod(0o700)
    return repository_root, entry_point, python_executable


def test_accumulator_keeps_objective_denominators_and_duplicates_separate() -> None:
    facts, detail = _facts()

    assert facts.total_media_files == 3
    assert facts.annotation_records == 2
    assert facts.unreferenced_media_files == 1
    assert facts.adapter_accepted_records == 1
    assert facts.adapter_rejected_records == 1
    assert facts.declared_annotations == 2
    assert facts.valid_box_annotations == 1
    assert {item.name: item.count for item in facts.literal_label_counts} == {
        "forklift": 1,
        "person": 1,
    }
    assert facts.exact_media_duplicates.duplicate_groups == 1
    assert facts.exact_media_duplicates.cross_partition_groups == 1
    assert facts.exact_annotation_payload_duplicates.duplicate_groups == 1
    assert facts.publisher_groupings[0].cross_partition_groups == 1
    assert b"/private/" not in facts.model_dump_json().encode()
    assert b"sample-a" in detail


def test_accumulator_isolates_label_only_records_from_training_denominators() -> None:
    accumulator = characterization._SourceAccumulator(
        source_id="fixture",
        adapter_id="fixture-adapter-v1",
        adapter_query_sha256="d" * 64,
        input_bindings=(_binding(),),
    )
    accumulator.add_unreferenced_annotation(
        characterization._ObservedAnnotationOnly(
            source_id="fixture",
            sample_id="sample-orphan",
            partition="train",
            annotation_sha256="e" * 64,
            declared_labels=("helmet", "no_gloves"),
        )
    )

    facts = accumulator.finish()

    assert facts.total_media_files == 0
    assert facts.annotation_records == 0
    assert facts.unreferenced_annotation_records == 1
    assert facts.declared_annotations == 0
    assert facts.unreferenced_declared_annotations == 2
    assert {item.name: item.count for item in facts.unreferenced_literal_label_counts} == {
        "helmet": 1,
        "no_gloves": 1,
    }
    assert facts.exact_annotation_payload_duplicates.unique_payloads == 1
    assert b'"annotation_state":"UNREFERENCED_LABEL_NO_MEDIA"' in accumulator.detail


def test_complete_report_is_canonical_strict_and_deterministic() -> None:
    artifacts = _complete_artifacts()
    report = artifacts.report

    assert DataCharacterizationReportV1.from_json(report.canonical_bytes()) == report
    assert tuple(item.source_id for item in report.sources) == (
        "addverb-warehouse",
        "construction-ppe",
        "loco",
    )
    assert len(report.content_digest) == 64
    assert report.canonical_bytes() == report.canonical_bytes()

    payload = report.model_dump(mode="python")
    payload["sources"] = ()
    with pytest.raises(ValidationError, match="all three declared sources"):
        DataCharacterizationReportV1.model_validate(payload)
    with pytest.raises(ValidationError, match="only one safe failure code"):
        DataCharacterizationReportV1(
            outcome=CharacterizationOutcome.FAILED,
            failure_code=CharacterizationFailureCode.SOURCE_SCAN_FAILED,
            sources=(),
            runner_bundle_sha256="a" * 64,
        )


def test_historical_characterization_report_remains_readable() -> None:
    addverb, addverb_detail = _facts("addverb-warehouse")
    loco, loco_detail = _facts("loco")
    sh17, sh17_detail = _facts("sh17")
    detail = addverb_detail + loco_detail + sh17_detail
    report = DataCharacterizationReportV1(
        authorization_reference="p4-010",
        outcome=CharacterizationOutcome.COMPLETE,
        runner_bundle_sha256="6" * 64,
        counting_policy_sha256=characterization._HISTORICAL_COUNTING_POLICY_SHA256,
        protected_detail_sha256=hashlib.sha256(detail).hexdigest(),
        protected_detail_byte_size=len(detail),
        sources=(addverb, loco, sh17),
    )

    serialized = report.canonical_bytes()

    assert b'"unreferenced_annotation_records"' not in serialized
    assert b'"unreferenced_declared_annotations"' not in serialized
    assert b'"unreferenced_empty_annotation_records"' not in serialized
    assert b'"unreferenced_literal_label_counts"' not in serialized
    assert DataCharacterizationReportV1.from_json(serialized) == report
    assert report.authorization_reference == "p4-010"


def test_source_fact_rejects_denominator_mismatch() -> None:
    facts, _detail = _facts()
    payload = facts.model_dump(mode="python")
    payload["unreferenced_media_files"] = 0

    with pytest.raises(ValidationError, match="media and annotation record totals"):
        characterization.SourceCharacterizationFacts.model_validate(payload)


def test_complete_report_rejects_wrong_policy_or_source_binding() -> None:
    report = _complete_artifacts().report
    payload = report.model_dump(mode="python")
    payload["counting_policy_sha256"] = "f" * 64
    with pytest.raises(ValidationError, match="counting policy"):
        DataCharacterizationReportV1.model_validate(payload)

    payload = report.model_dump(mode="python")
    payload["sources"][0]["adapter_id"] = "wrong-adapter-v1"
    with pytest.raises(ValidationError, match="source binding"):
        DataCharacterizationReportV1.model_validate(payload)


def test_voc_inspection_retains_valid_facts_while_strict_parser_rejects_box(
    tmp_path: Path,
) -> None:
    annotation = tmp_path / "frame.xml"
    annotation.write_text(
        """<annotation>
<filename>frame.jpg</filename>
<size><width>16</width><height>12</height><depth>3</depth></size>
<object><name>person</name><pose>Unspecified</pose><truncated>0</truncated><difficult>0</difficult>
<bndbox><xmin>1</xmin><xmax>10</xmax><ymin>2</ymin><ymax>11</ymax></bndbox></object>
<object><name>tools</name><pose>Unspecified</pose><truncated>0</truncated><difficult>0</difficult>
<bndbox><xmin>2</xmin><xmax>17</xmax><ymin>2</ymin><ymax>11</ymax></bndbox></object>
</annotation>"""
    )

    inspected = inspect_voc_source_record(annotation, "frame.jpg")

    assert inspected.declaration.labels == ("person", "tools")
    assert tuple(item.source_label for item in inspected.valid_annotations) == ("person",)
    assert inspected.invalid_box_labels == ("tools",)
    with pytest.raises(SourceAdapterError, match="outside the source media"):
        parse_voc_source_annotation(annotation, "frame.jpg")


def test_characterization_requires_network_denied_wrapper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WAREHOUSE_VPC_P4_010_NETWORK_SANDBOX", raising=False)

    report = execute_network_denied_characterization(
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )

    assert report.outcome is CharacterizationOutcome.FAILED
    assert report.failure_code is CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED


def test_sandbox_command_is_fixed_shell_free_and_denies_network(tmp_path: Path) -> None:
    repository_root, entry_point, python_executable = _canonical_runner_paths(tmp_path)
    command = build_sandboxed_characterization_command(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=tmp_path / "volume",
    )

    assert command[:3] == (
        "/usr/bin/sandbox-exec",
        "-p",
        "(version 1)(allow default)(deny network*)",
    )
    assert "/bin/sh" not in command
    assert command[4:6] == ("-I", "-B")
    assert "--inside-network-sandbox" in command

    alternate = tmp_path / "alternate.py"
    alternate.write_bytes(b"fixture")
    with pytest.raises(ValueError, match="entry point is not canonical"):
        build_sandboxed_characterization_command(
            python_executable=python_executable,
            entry_point=alternate,
            repository_root=repository_root,
            storage_volume=tmp_path / "volume",
        )
    alternate_python = tmp_path / "python"
    alternate_python.write_bytes(b"fixture")
    alternate_python.chmod(0o700)
    with pytest.raises(ValueError, match="interpreter is not canonical"):
        build_sandboxed_characterization_command(
            python_executable=alternate_python,
            entry_point=entry_point,
            repository_root=repository_root,
            storage_volume=tmp_path / "volume",
        )


def test_parent_redacts_child_failure_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = b"/private/dataset/filename.jpg"
    repository_root, entry_point, python_executable = _canonical_runner_paths(tmp_path)
    observed_environment: dict[str, str] = {}

    def fake_run(*_args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        observed_environment.update(cast(dict[str, str], kwargs["env"]))
        return subprocess.CompletedProcess(args=[], returncode=1, stdout=secret, stderr=secret)

    monkeypatch.setattr(
        "warehouse_vpc.modeling.characterization.subprocess.run",
        fake_run,
    )
    monkeypatch.setattr(characterization, "characterization_runner_digest", lambda _root: "a" * 64)
    monkeypatch.setattr(characterization, "_isolated_runtime_active", lambda: True)
    monkeypatch.setattr(characterization, "_module_provenance_is_exact", lambda _root: True)

    report = run_sandboxed_characterization(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=tmp_path / "volume",
    )

    assert report.failure_code is CharacterizationFailureCode.SANDBOX_EXECUTION_FAILED
    assert secret not in report.canonical_bytes()
    assert observed_environment == {
        "LANG": "C",
        "LC_ALL": "C",
        "WAREHOUSE_VPC_P4_010_NETWORK_SANDBOX": "1",
    }


def test_parent_preserves_one_valid_safe_child_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository_root, entry_point, python_executable = _canonical_runner_paths(tmp_path)
    child = DataCharacterizationReportV1(
        outcome=CharacterizationOutcome.FAILED,
        failure_code=CharacterizationFailureCode.SOURCE_SCAN_FAILED,
        sources=(),
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.characterization.subprocess.run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[], returncode=1, stdout=child.canonical_bytes(), stderr=b""
        ),
    )
    monkeypatch.setattr(characterization, "characterization_runner_digest", lambda _root: "a" * 64)
    monkeypatch.setattr(characterization, "_isolated_runtime_active", lambda: True)
    monkeypatch.setattr(characterization, "_module_provenance_is_exact", lambda _root: True)

    report = run_sandboxed_characterization(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=tmp_path / "volume",
    )

    assert report == child


def test_parent_rejects_failed_child_when_runner_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository_root, entry_point, python_executable = _canonical_runner_paths(tmp_path)
    child = DataCharacterizationReportV1(
        outcome=CharacterizationOutcome.FAILED,
        failure_code=CharacterizationFailureCode.SOURCE_SCAN_FAILED,
        sources=(),
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.characterization.subprocess.run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[], returncode=1, stdout=child.canonical_bytes(), stderr=b""
        ),
    )
    runner_digests = iter(("a" * 64, "b" * 64))
    monkeypatch.setattr(
        characterization,
        "characterization_runner_digest",
        lambda _root: next(runner_digests),
    )
    monkeypatch.setattr(characterization, "_isolated_runtime_active", lambda: True)
    monkeypatch.setattr(characterization, "_module_provenance_is_exact", lambda _root: True)

    report = run_sandboxed_characterization(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=tmp_path / "volume",
    )

    assert report.failure_code is CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED


def test_persistence_is_owner_only_idempotent_and_detects_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts = _complete_artifacts()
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
        characterization, "open_modeling_workspace", lambda *_args, **_kwargs: workspace
    )

    first = persist_characterization_artifacts(
        artifacts,
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )
    second = persist_characterization_artifacts(
        artifacts,
        repository_root=tmp_path,
        storage_volume=tmp_path,
    )

    assert first == second
    assert first.report_path.read_bytes() == artifacts.report.canonical_bytes()
    assert first.protected_detail_path.read_bytes() == artifacts.protected_detail
    assert first.report_path.stat().st_mode & 0o777 == 0o600
    assert first.protected_detail_path.stat().st_mode & 0o777 == 0o600
    assert (
        verify_characterization_persistence(
            artifacts.report,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )
        == first
    )

    first.report_path.chmod(0o644)
    with pytest.raises(ValueError, match="identity conflicts"):
        persist_characterization_artifacts(
            artifacts,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )


def test_runner_digest_binds_paths_and_bytes(tmp_path: Path) -> None:
    for relative in characterization._RUNNER_SOURCE_PATHS:
        path = tmp_path.joinpath(*relative.parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(relative.as_posix().encode())

    first = characterization_runner_digest(tmp_path)
    changed = tmp_path.joinpath(*characterization._RUNNER_SOURCE_PATHS[0].parts)
    changed.write_bytes(b"changed")

    assert characterization_runner_digest(tmp_path) != first


def test_runner_digest_binds_runtime_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for relative in characterization._RUNNER_SOURCE_PATHS:
        path = tmp_path.joinpath(*relative.parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(relative.as_posix().encode())
    first = characterization_runner_digest(tmp_path)
    monkeypatch.setattr(characterization, "_runtime_identity_bytes", lambda: b"changed")

    assert characterization_runner_digest(tmp_path) != first


def test_parent_fails_closed_without_isolation_or_exact_module_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository_root, entry_point, python_executable = _canonical_runner_paths(tmp_path)
    monkeypatch.setattr(characterization, "_isolated_runtime_active", lambda: False)

    report = run_sandboxed_characterization(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=tmp_path / "volume",
    )

    assert report.failure_code is CharacterizationFailureCode.RUNNER_INTEGRITY_FAILED


def test_loaded_project_module_provenance_is_exact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    # Pytest imports every Phase 4 test module before running this test. Exclude
    # any module outside the exact P4-010 runner bundle so this fixture
    # reproduces the module set that its isolated subprocess actually loads.
    allowed_paths = set(characterization._RUNNER_SOURCE_PATHS)
    for module_name, module in tuple(sys.modules.items()):
        if not (
            module_name in {"warehouse_vpc", "warehouse_vpc.contracts", "warehouse_vpc.modeling"}
            or module_name.startswith(("warehouse_vpc.contracts.", "warehouse_vpc.modeling."))
        ):
            continue
        module_file = getattr(module, "__file__", None)
        if not isinstance(module_file, str):
            continue
        try:
            relative = PurePosixPath(
                Path(module_file).resolve(strict=True).relative_to(repository_root).as_posix()
            )
        except (OSError, ValueError):
            monkeypatch.delitem(sys.modules, module_name, raising=False)
            continue
        if relative not in allowed_paths:
            monkeypatch.delitem(sys.modules, module_name, raising=False)
    for module_name, module in tuple(sys.modules.items()):
        if not (
            module_name in {"warehouse_vpc", "warehouse_vpc.contracts", "warehouse_vpc.modeling"}
            or module_name.startswith(("warehouse_vpc.contracts.", "warehouse_vpc.modeling."))
        ):
            continue
        module_file = getattr(module, "__file__", None)
        if not isinstance(module_file, str):
            continue
        monkeypatch.setattr(
            module,
            "__loader__",
            SimpleNamespace(
                warehouse_vpc_source_only=True,
                warehouse_vpc_source_sha256=hashlib.sha256(
                    Path(module_file).read_bytes()
                ).hexdigest(),
            ),
        )
    assert characterization._module_provenance_is_exact(repository_root)

    original = sys.modules["warehouse_vpc.modeling.source_adapters"]
    monkeypatch.setattr(original, "__file__", "/tmp/alternate/source_adapters.py")
    assert not characterization._module_provenance_is_exact(repository_root)


def test_source_only_project_importer_ignores_valid_divergent_bytecode(
    tmp_path: Path,
) -> None:
    package_name = "p4_source_probe"
    package_root = tmp_path / "src" / package_name
    package_root.mkdir(parents=True)
    source_path = package_root / "__init__.py"
    cached_source = 'VALUE = "cached"\n'
    current_source = 'VALUE = "source"\n'
    assert len(cached_source) == len(current_source)
    source_path.write_text(cached_source)
    original = source_path.stat()
    py_compile.compile(
        os.fspath(source_path),
        doraise=True,
        invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
    )
    source_path.write_text(current_source)
    os.utime(source_path, ns=(original.st_atime_ns, original.st_mtime_ns))

    default_loader = importlib.machinery.SourceFileLoader(
        f"{package_name}_cached", os.fspath(source_path)
    )
    cached_spec = importlib.util.spec_from_loader(f"{package_name}_cached", default_loader)
    assert cached_spec is not None
    cached_module = importlib.util.module_from_spec(cached_spec)
    default_loader.exec_module(cached_module)
    assert cached_module.VALUE == "cached"

    finder = phase4_characterize_data._install_source_only_project_importer(
        tmp_path,
        package_name=package_name,
    )
    try:
        loaded = importlib.import_module(package_name)
        assert loaded.VALUE == "source"
        assert getattr(loaded.__loader__, "warehouse_vpc_source_only", False) is True
        assert (
            getattr(loaded.__loader__, "warehouse_vpc_source_sha256", None)
            == hashlib.sha256(current_source.encode()).hexdigest()
        )
    finally:
        sys.modules.pop(package_name, None)
        sys.meta_path.remove(finder)


def test_unsafe_characterization_directory_entry_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "frame.jpg").write_bytes(b"fixture")
    (tmp_path / ".hidden").write_bytes(b"hidden")

    with pytest.raises(SourceAdapterError, match="undeclared entry"):
        characterization._source_files(tmp_path, suffixes=frozenset({".jpg"}))


def test_secondary_yolo_counter_accepts_only_lf_or_crlf(tmp_path: Path) -> None:
    source = tmp_path / "labels.txt"
    source.write_bytes(b"0 0.5 0.5 0.1 0.1\r\n1 0.5 0.5 0.2 0.2\r\n")

    count, digest, uses_crlf = characterization._parallel_yolo_row_count(source)

    assert count == 2
    assert digest == hashlib.sha256(source.read_bytes()).hexdigest()
    assert uses_crlf is True

    source.write_bytes(b"0 0.5 0.5 0.1 0.1\r1 0.5 0.5 0.2 0.2\n")
    with pytest.raises(SourceAdapterError, match="forbidden bytes"):
        characterization._parallel_yolo_row_count(source)


def test_protected_detail_identity_must_match_before_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifacts = _complete_artifacts()
    tampered = CharacterizationArtifacts(
        report=artifacts.report,
        protected_detail=artifacts.protected_detail + b"{}\n",
    )
    monkeypatch.setattr(
        characterization,
        "open_modeling_workspace",
        lambda *_args, **_kwargs: pytest.fail("workspace must not open for invalid detail"),
    )

    with pytest.raises(ValueError, match="detail identity"):
        persist_characterization_artifacts(
            tampered,
            repository_root=tmp_path,
            storage_volume=tmp_path,
        )


def test_counting_policy_is_fixed_digest() -> None:
    assert characterization_counting_policy_sha256() == (
        "f28932cb35bdbc9792bb4806777628e00b4e999e8209d4cc88bf11fb68851da9"
    )
    assert int(characterization_counting_policy_sha256(), 16) > 0


def test_source_sample_paths_are_not_written_to_safe_report() -> None:
    artifacts = _complete_artifacts()
    unsafe = os.fspath(Path("/Volumes/WarehouseData/private/frame.jpg")).encode()

    assert unsafe not in artifacts.report.canonical_bytes()
    assert PurePosixPath("frame.jpg").as_posix().encode() not in artifacts.report.canonical_bytes()


@pytest.mark.parametrize("value", ["/absolute.jpg", "../escape.jpg", "safe/../escape.jpg"])
def test_public_sample_identity_rejects_unsafe_paths(value: str) -> None:
    with pytest.raises(SourceAdapterError, match="safe relative path"):
        source_sample_identity(PurePosixPath(value))
