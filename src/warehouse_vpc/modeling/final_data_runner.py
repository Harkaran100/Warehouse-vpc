"""Verified, deny-network execution for the P4-013 evidence disposition."""

from __future__ import annotations

import hashlib
import hmac
import os
import platform
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from warehouse_vpc.contracts.canonical import canonical_bytes, parse_json_strict
from warehouse_vpc.modeling.characterization import SourceCharacterizationFacts
from warehouse_vpc.modeling.curation import (
    AnnotationCompleteness,
    NegativeSupervision,
    RecordState,
    SourceClassUse,
)
from warehouse_vpc.modeling.curation_manifests import (
    _CURATION_RUNNER_SOURCE_PATHS,
    CurationBundleArtifacts,
    CurationManifestError,
    CurationManifestReportV1,
    CurationOutcome,
    CurationRecordV1,
    LoadedCurationEvidence,
    _verify_manifest_rows,
    curation_runner_digest,
    load_current_curation_evidence,
    verify_curation_bundle,
)
from warehouse_vpc.modeling.dependencies import DependencyDisposition
from warehouse_vpc.modeling.final_data_disposition import (
    ArtifactIdentityV1,
    EvidenceState,
    NegativeDisqualifier,
    P4013DispositionReportV1,
    SourceFinalTestFactsV1,
    SourceTemporalFactsV1,
    _current_p4_013_disposition_template,
)
from warehouse_vpc.modeling.intake import (
    AdmittedInputRecord,
    ModelingWorkspace,
    open_modeling_workspace,
)
from warehouse_vpc.modeling.manifests import AssetPurpose, SourceAssetManifestBody
from warehouse_vpc.modeling.source_adapters import read_bounded_source_bytes

FINAL_DATA_WALL_TIME_SECONDS = 10 * 60
_NETWORK_SANDBOX_MARKER = "WAREHOUSE_VPC_P4_013_NETWORK_SANDBOX"
_NETWORK_SANDBOX_PROFILE = "(version 1)(allow default)(deny network*)"
_CURATION_DIRECTORY = "p4-012d-curation"
_DISPOSITION_DIRECTORY = "p4-013-final-data-disposition"
_CURRENT_SOURCE_IDS = ("addverb-warehouse", "construction-ppe", "loco")
_RUNNER_OWN_SOURCE_PATHS = tuple(
    PurePosixPath(value)
    for value in (
        "scripts/phase4_disposition_final_data.py",
        "docs/research/PHASE_03_DATASET_RIGHTS_INVENTORY.md",
        "docs/research/PHASE_04_FINAL_DATA_DISPOSITION.md",
        "src/warehouse_vpc/modeling/final_data_disposition.py",
        "src/warehouse_vpc/modeling/final_data_runner.py",
    )
)
_RUNNER_SOURCE_PATHS = tuple(
    dict.fromkeys((*_CURATION_RUNNER_SOURCE_PATHS, *_RUNNER_OWN_SOURCE_PATHS))
)
_REQUIRED_MODULE_PATHS = {
    "warehouse_vpc": PurePosixPath("src/warehouse_vpc/__init__.py"),
    "warehouse_vpc.contracts": PurePosixPath("src/warehouse_vpc/contracts/__init__.py"),
    "warehouse_vpc.contracts.canonical": PurePosixPath("src/warehouse_vpc/contracts/canonical.py"),
    "warehouse_vpc.contracts.envelope": PurePosixPath("src/warehouse_vpc/contracts/envelope.py"),
    "warehouse_vpc.contracts.model": PurePosixPath("src/warehouse_vpc/contracts/model.py"),
    "warehouse_vpc.modeling": PurePosixPath("src/warehouse_vpc/modeling/__init__.py"),
    "warehouse_vpc.modeling.characterization": PurePosixPath(
        "src/warehouse_vpc/modeling/characterization.py"
    ),
    "warehouse_vpc.modeling.curation": PurePosixPath("src/warehouse_vpc/modeling/curation.py"),
    "warehouse_vpc.modeling.curation_manifests": PurePosixPath(
        "src/warehouse_vpc/modeling/curation_manifests.py"
    ),
    "warehouse_vpc.modeling.dependencies": PurePosixPath(
        "src/warehouse_vpc/modeling/dependencies.py"
    ),
    "warehouse_vpc.modeling.final_data_disposition": PurePosixPath(
        "src/warehouse_vpc/modeling/final_data_disposition.py"
    ),
    "warehouse_vpc.modeling.final_data_runner": PurePosixPath(
        "src/warehouse_vpc/modeling/final_data_runner.py"
    ),
    "warehouse_vpc.modeling.intake": PurePosixPath("src/warehouse_vpc/modeling/intake.py"),
    "warehouse_vpc.modeling.manifests": PurePosixPath("src/warehouse_vpc/modeling/manifests.py"),
    "warehouse_vpc.modeling.source_adapters": PurePosixPath(
        "src/warehouse_vpc/modeling/source_adapters.py"
    ),
}


class FinalDataDispositionError(ValueError):
    """Safe P4-013 verification failure."""


@dataclass(frozen=True, slots=True)
class FinalDataDispositionPersistence:
    path: Path
    sha256: str
    byte_size: int


@dataclass(frozen=True, slots=True)
class _AdmittedSourceFacts:
    source_manifest_sha256s: tuple[str, ...]
    purposes: tuple[AssetPurpose, ...]


@dataclass(frozen=True, slots=True)
class _VerifiedCuration:
    report: CurationManifestReportV1
    records: tuple[CurationRecordV1, ...]


def _signature(value: os.stat_result) -> tuple[int, int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
        value.st_nlink,
    )


def _stable_owned_bytes(
    path: Path,
    *,
    label: str,
    expected_size: int | None = None,
    maximum_size: int | None = None,
) -> bytes:
    if (expected_size is None) == (maximum_size is None):
        raise FinalDataDispositionError(f"{label} requires exactly one size boundary")
    boundary = expected_size if expected_size is not None else maximum_size
    assert boundary is not None
    if boundary < 1:
        raise FinalDataDispositionError(f"{label} size boundary is invalid")
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise FinalDataDispositionError(f"{label} is unavailable") from error
    try:
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_uid != os.geteuid()
            or before.st_nlink != 1
            or before.st_size < 1
            or (expected_size is not None and before.st_size != expected_size)
            or (maximum_size is not None and before.st_size > maximum_size)
        ):
            raise FinalDataDispositionError(f"{label} is unsafe")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(1024 * 1024, boundary - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > boundary:
                raise FinalDataDispositionError(f"{label} exceeds its size boundary")
            chunks.append(chunk)
        after = os.fstat(descriptor)
    except OSError as error:
        raise FinalDataDispositionError(f"{label} could not be read safely") from error
    finally:
        os.close(descriptor)
    try:
        current = path.stat(follow_symlinks=False)
    except OSError as error:
        raise FinalDataDispositionError(f"{label} is unavailable after read") from error
    payload = b"".join(chunks)
    if (
        len(payload) != before.st_size
        or len({_signature(before), _signature(after), _signature(current)}) != 1
    ):
        raise FinalDataDispositionError(f"{label} changed while it was read")
    return payload


def _stable_runner_file(repository_root: Path, relative: PurePosixPath) -> bytes:
    path = repository_root.joinpath(*relative.parts)
    try:
        resolved = path.resolve(strict=True)
        before = path.stat(follow_symlinks=False)
    except OSError as error:
        raise FinalDataDispositionError("P4-013 runner source is unavailable") from error
    if (
        resolved != path
        or path.is_symlink()
        or not stat.S_ISREG(before.st_mode)
        or before.st_uid != os.geteuid()
        or before.st_mode & 0o022
        or before.st_nlink != 1
        or not 0 <= before.st_size <= 4 * 1024 * 1024
    ):
        raise FinalDataDispositionError("P4-013 runner source is unsafe")
    payload = read_bounded_source_bytes(path, maximum_bytes=4 * 1024 * 1024)
    try:
        after = path.stat(follow_symlinks=False)
    except OSError as error:
        raise FinalDataDispositionError("P4-013 runner source changed") from error
    if len(payload) != before.st_size or _signature(before) != _signature(after):
        raise FinalDataDispositionError("P4-013 runner source changed while read")
    return payload


def final_data_runner_digest(repository_root: Path) -> str:
    """Bind P4-013 to the exact prior verifier, runtime, and its own source."""

    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise FinalDataDispositionError("P4-013 repository root is invalid")
    try:
        root = repository_root.resolve(strict=True)
    except OSError as error:
        raise FinalDataDispositionError("P4-013 repository root is unavailable") from error
    if root != repository_root or not root.is_dir():
        raise FinalDataDispositionError("P4-013 repository root is not canonical")
    prior_digest = curation_runner_digest(root)
    digest = hashlib.sha256()
    digest.update(b"p4-013-final-data-runner-v1\x00")
    digest.update(bytes.fromhex(prior_digest))
    for relative in _RUNNER_OWN_SOURCE_PATHS:
        payload = _stable_runner_file(root, relative)
        encoded = relative.as_posix().encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def final_data_module_provenance_is_exact(repository_root: Path) -> bool:
    """Prove every loaded project module came from the runner-bound source tree."""

    observed: dict[str, PurePosixPath] = {}
    allowed = set(_RUNNER_SOURCE_PATHS)
    for module_name in sorted(sys.modules):
        if not (
            module_name in {"warehouse_vpc", "warehouse_vpc.contracts", "warehouse_vpc.modeling"}
            or module_name.startswith(("warehouse_vpc.contracts.", "warehouse_vpc.modeling."))
        ):
            continue
        module = sys.modules[module_name]
        loader = getattr(module, "__loader__", None)
        module_file = getattr(module, "__file__", None)
        loaded_sha256 = getattr(loader, "warehouse_vpc_source_sha256", None)
        if (
            getattr(loader, "warehouse_vpc_source_only", False) is not True
            or not isinstance(module_file, str)
            or not isinstance(loaded_sha256, str)
        ):
            return False
        try:
            path = Path(module_file).resolve(strict=True)
            relative = PurePosixPath(path.relative_to(repository_root).as_posix())
            if relative not in allowed:
                return False
            current = _stable_runner_file(repository_root, relative)
        except (OSError, ValueError):
            return False
        if not hmac.compare_digest(hashlib.sha256(current).hexdigest(), loaded_sha256):
            return False
        observed[module_name] = relative
    return all(observed.get(name) == relative for name, relative in _REQUIRED_MODULE_PATHS.items())


def _safe_run_directory(
    workspace: ModelingWorkspace,
    name: str,
    *,
    create: bool,
    label: str,
) -> Path:
    root = workspace.runs / name
    if create:
        try:
            root.mkdir(mode=0o700, exist_ok=True)
        except OSError as error:
            raise FinalDataDispositionError(f"{label} directory is unavailable") from error
    try:
        resolved = root.resolve(strict=True)
        value = root.stat(follow_symlinks=False)
        runs_value = workspace.runs.stat(follow_symlinks=False)
    except OSError as error:
        raise FinalDataDispositionError(f"{label} directory is unavailable") from error
    if (
        resolved != root
        or root.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.geteuid()
        or stat.S_IMODE(value.st_mode) != 0o700
        or value.st_nlink < 2
        or value.st_dev != runs_value.st_dev
        or (workspace.storage_device_id is not None and value.st_dev != workspace.storage_device_id)
    ):
        raise FinalDataDispositionError(f"{label} directory is unsafe")
    return root


def _safe_admitted_directory(workspace: ModelingWorkspace, digest: str) -> Path:
    directory = workspace.admitted / digest
    try:
        resolved = directory.resolve(strict=True)
        value = directory.stat(follow_symlinks=False)
        admitted_value = workspace.admitted.stat(follow_symlinks=False)
    except OSError as error:
        raise FinalDataDispositionError("admitted source record is unavailable") from error
    if (
        resolved != directory
        or directory.is_symlink()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_uid != os.geteuid()
        or stat.S_IMODE(value.st_mode) != 0o700
        or value.st_nlink < 2
        or value.st_dev != admitted_value.st_dev
        or (workspace.storage_device_id is not None and value.st_dev != workspace.storage_device_id)
    ):
        raise FinalDataDispositionError("admitted source directory is unsafe")
    return directory


def _admitted_source_facts(
    workspace: ModelingWorkspace,
    source: SourceCharacterizationFacts,
) -> _AdmittedSourceFacts:
    manifests: list[str] = []
    purposes: set[AssetPurpose] = set()
    for binding in source.input_bindings:
        directory = _safe_admitted_directory(workspace, binding.blob_sha256)
        record_raw = _stable_owned_bytes(
            directory / "record.json",
            maximum_size=64 * 1024,
            label="admitted source record",
        )
        value = parse_json_strict(record_raw, max_bytes=64 * 1024)
        if canonical_bytes(value, max_bytes=64 * 1024) != record_raw:
            raise FinalDataDispositionError("admitted source record is not canonical")
        record = AdmittedInputRecord.model_validate(value)
        body = record.source_asset.body
        if not isinstance(body, SourceAssetManifestBody):
            raise FinalDataDispositionError("admitted record is not a source asset")
        if (
            record.blob.sha256 != binding.blob_sha256
            or record.content_inventory_sha256 != binding.content_inventory_sha256
            or record.archive_member_count != binding.archive_member_count
            or record.extracted_byte_size != binding.extracted_byte_size
            or record.source_asset.manifest_digest != binding.source_manifest_sha256
            or body.blob != record.blob
        ):
            raise FinalDataDispositionError(
                "admitted source record conflicts with characterization"
            )
        manifests.append(record.source_asset.manifest_digest)
        purposes.update(body.purposes)
    return _AdmittedSourceFacts(
        source_manifest_sha256s=tuple(sorted(manifests)),
        purposes=tuple(sorted(purposes, key=lambda item: item.value)),
    )


def _identity(payload: bytes) -> ArtifactIdentityV1:
    return ArtifactIdentityV1(sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload))


def _load_verified_curation(
    *, repository_root: Path, storage_volume: Path, evidence: LoadedCurationEvidence
) -> _VerifiedCuration:
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_run_directory(
        workspace, _CURATION_DIRECTORY, create=False, label="P4-012D curation evidence"
    )
    report_raw = _stable_owned_bytes(
        root / "report-8d176cae6f149e1e6e8e85ca50786e03e07f3fcb6d5b3f97acd3cef2b2268d34.json",
        expected_size=2_726,
        label="P4-012D curation report",
    )
    candidate_raw = _stable_owned_bytes(
        root / "candidates-78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154.jsonl",
        expected_size=29_824_220,
        label="P4-012D candidate manifest",
    )
    disposition_raw = _stable_owned_bytes(
        root
        / "dispositions-edb84da365dc04b161bd37d64a4587205bdef186b7efd6a938c423305fe62866.jsonl",
        expected_size=17_433_559,
        label="P4-012D disposition manifest",
    )
    unresolved_raw = _stable_owned_bytes(
        root
        / "unresolved-similarity-47704fa7b3e4e10ab6db36df55810256588248ae9373a3a2859b619531ee35cc.jsonl",
        expected_size=258_641_990,
        label="P4-012D unresolved-similarity manifest",
    )
    expected_identities = {
        "report": ("8d176cae6f149e1e6e8e85ca50786e03e07f3fcb6d5b3f97acd3cef2b2268d34", 2_726),
        "candidates": (
            "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154",
            29_824_220,
        ),
        "dispositions": (
            "edb84da365dc04b161bd37d64a4587205bdef186b7efd6a938c423305fe62866",
            17_433_559,
        ),
        "unresolved": (
            "47704fa7b3e4e10ab6db36df55810256588248ae9373a3a2859b619531ee35cc",
            258_641_990,
        ),
    }
    actual_identities = {
        "report": _identity(report_raw),
        "candidates": _identity(candidate_raw),
        "dispositions": _identity(disposition_raw),
        "unresolved": _identity(unresolved_raw),
    }
    if any(
        actual_identities[name].sha256 != sha256 or actual_identities[name].byte_size != byte_size
        for name, (sha256, byte_size) in expected_identities.items()
    ):
        raise FinalDataDispositionError("P4-012D artifact identity is invalid")
    report = CurationManifestReportV1.from_json(report_raw)
    if (
        report.canonical_bytes() != report_raw
        or report.content_digest != expected_identities["report"][0]
    ):
        raise FinalDataDispositionError("P4-012D report is not exact canonical evidence")
    if report.bindings.runner_bundle_sha256 != curation_runner_digest(repository_root):
        raise FinalDataDispositionError("P4-012D runner binding is no longer current")
    artifacts = CurationBundleArtifacts(
        report=report,
        candidate_manifest=candidate_raw,
        disposition_manifest=disposition_raw,
        unresolved_similarity_manifest=unresolved_raw,
    )
    try:
        verify_curation_bundle(
            artifacts,
            characterization_records=evidence.records,
            dependency=evidence.dependency,
        )
        candidates = _verify_manifest_rows(
            candidate_raw, expected_outcome=CurationOutcome.CANDIDATE
        )
        dispositions = _verify_manifest_rows(disposition_raw, expected_outcome=None)
    except (CurationManifestError, ValueError) as error:
        raise FinalDataDispositionError("P4-012D protected evidence is inconsistent") from error
    return _VerifiedCuration(
        report=report,
        records=tuple(sorted((*candidates, *dispositions), key=lambda item: item.record_id)),
    )


def _source_final_facts(
    *,
    evidence: LoadedCurationEvidence,
    workspace: ModelingWorkspace,
) -> tuple[SourceFinalTestFactsV1, ...]:
    result: list[SourceFinalTestFactsV1] = []
    for source in evidence.characterization_report.sources:
        admitted = _admitted_source_facts(workspace, source)
        result.append(
            SourceFinalTestFactsV1(
                source_id=source.source_id,
                source_manifest_sha256s=admitted.source_manifest_sha256s,
                admitted_purposes=admitted.purposes,
                publisher_test_records=sum(
                    record.source_id == source.source_id and record.partition == "test"
                    for record in evidence.records
                ),
                reason_codes=("blind-purpose-not-authorized", "known-development-source"),
            )
        )
    return tuple(result)


def _source_temporal_facts(
    *, evidence: LoadedCurationEvidence, curation: CurationManifestReportV1
) -> tuple[SourceTemporalFactsV1, ...]:
    summaries = {item.source_id: item for item in curation.source_summaries}
    dependency_sources = {item.source_id: item for item in evidence.dependency_report.sources}
    source_ids = tuple(source.source_id for source in evidence.characterization_report.sources)
    if (
        source_ids != _CURRENT_SOURCE_IDS
        or set(summaries) != set(_CURRENT_SOURCE_IDS)
        or set(dependency_sources) != set(_CURRENT_SOURCE_IDS)
        or evidence.dependency_report.explicit_unknowns
        != (
            "camera identity",
            "capture timing",
            "facility identity",
            "physical scene identity",
            "temporal sequence",
        )
    ):
        raise FinalDataDispositionError("P4-011A temporal unknowns changed")
    result: list[SourceTemporalFactsV1] = []
    for source in evidence.characterization_report.sources:
        dependency_source = dependency_sources[source.source_id]
        characterization_groupings = {item.method: item for item in source.publisher_groupings}
        dependency_groupings = {item.method: item for item in dependency_source.evidence}
        if (
            dependency_source.media_scanned != source.total_media_files
            or set(dependency_groupings) != set(characterization_groupings)
            or any(
                (
                    dependency_groupings[method].distinct_groups,
                    dependency_groupings[method].grouped_members,
                    dependency_groupings[method].repeated_groups,
                    dependency_groupings[method].largest_group,
                    dependency_groupings[method].cross_publisher_partition_groups,
                )
                != (
                    grouping.distinct_groups,
                    grouping.grouped_members,
                    grouping.repeated_groups,
                    grouping.largest_group,
                    grouping.cross_partition_groups,
                )
                for method, grouping in characterization_groupings.items()
            )
        ):
            raise FinalDataDispositionError("P4-010B/P4-011A temporal summaries conflict")
        methods = tuple(
            item.method
            for item in dependency_source.evidence
            if item.disposition is not DependencyDisposition.IGNORED
        )
        reasons: tuple[str, ...]
        if source.source_id == "addverb-warehouse":
            grouping = characterization_groupings.get("publisher-export-prefix")
            if grouping is None or grouping.cross_partition_groups != 305:
                raise FinalDataDispositionError("Addverb partition dependency facts changed")
            fixed_camera = EvidenceState.UNKNOWN
            reasons = (
                "filename-semantics-unverified",
                "frame-continuity-unproven",
                "publisher-prefix-cross-partition-dependency",
                "sequence-identity-unknown",
                "track-identity-not-provided",
            )
        elif source.source_id == "construction-ppe":
            fixed_camera = EvidenceState.UNKNOWN
            reasons = (
                "filename-order-not-temporal-evidence",
                "sequence-identity-unknown",
                "track-identity-not-provided",
            )
        elif source.source_id == "loco":
            fixed_camera = EvidenceState.NOT_PROVIDED
            reasons = (
                "admitted-subset-continuity-unproven",
                "publisher-path-context-only",
                "sequence-identity-unknown",
                "track-identity-not-provided",
                "walking-camera-not-fixed-camera",
            )
        else:
            raise FinalDataDispositionError("P4-013 encountered an unknown source")
        result.append(
            SourceTemporalFactsV1(
                source_id=source.source_id,
                media_record_count=summaries[source.source_id].media_records,
                context_methods=methods,
                fixed_camera_provenance=fixed_camera,
                reason_codes=reasons,
            )
        )
    return tuple(result)


def _negative_disqualifiers(
    records: tuple[CurationRecordV1, ...],
) -> dict[NegativeDisqualifier, int]:
    if any(
        record.annotation_completeness is not AnnotationCompleteness.UNKNOWN
        or record.negative_supervision is not NegativeSupervision.PROHIBITED
        or record.direct_standard_yolo_export_allowed
        or record.publisher_partition_is_final_split
        for record in records
    ):
        raise FinalDataDispositionError("P4-012D negative-supervision boundary changed")
    no_positive = tuple(record for record in records if "no-mapped-positive" in record.reason_codes)
    counts = {
        NegativeDisqualifier.BLOCKING_MAPPING_GAP: sum(
            any(label.use is SourceClassUse.BLOCKING_MAPPING_GAP for label in record.source_labels)
            for record in records
        ),
        NegativeDisqualifier.CONTEXT_ONLY_STATE_LABELS: sum(
            any(label.use is SourceClassUse.CONTEXT_ONLY for label in record.source_labels)
            for record in no_positive
        ),
        NegativeDisqualifier.EXCLUDED_OUT_OF_SCOPE_LABELS: sum(
            any(label.use is SourceClassUse.EXCLUDED_OUT_OF_SCOPE for label in record.source_labels)
            for record in no_positive
        ),
        NegativeDisqualifier.NO_SOURCE_MEDIA: sum(
            record.record_state is RecordState.UNREFERENCED_LABEL_NO_MEDIA for record in records
        ),
        NegativeDisqualifier.UNREFERENCED_MEDIA: sum(
            record.record_state is RecordState.UNREFERENCED_MEDIA for record in records
        ),
        NegativeDisqualifier.UNKNOWN_ANNOTATION_COMPLETENESS: len(records),
    }
    return counts


def build_verified_current_p4_013_disposition(
    *, repository_root: Path, storage_volume: Path
) -> P4013DispositionReportV1:
    """Verify exact protected evidence and derive the current aggregate disposition."""

    runner_before = final_data_runner_digest(repository_root)
    try:
        evidence = load_current_curation_evidence(
            repository_root=repository_root, storage_volume=storage_volume
        )
    except (CurationManifestError, ValueError) as error:
        raise FinalDataDispositionError("P4-010B/P4-011A evidence is invalid") from error
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    curation = _load_verified_curation(
        repository_root=repository_root,
        storage_volume=storage_volume,
        evidence=evidence,
    )
    report = _current_p4_013_disposition_template(runner_before)
    actual_final = _source_final_facts(evidence=evidence, workspace=workspace)
    actual_temporal = _source_temporal_facts(evidence=evidence, curation=curation.report)
    actual_negative = _negative_disqualifiers(curation.records)
    expected_negative = {
        item.reason: item.count for item in report.negative_evidence.disqualifier_counts
    }
    if (
        actual_final != report.final_test.source_facts
        or actual_temporal != report.temporal.sources
        or actual_negative != expected_negative
        or curation.report.total_records != report.curation_record_count
        or curation.report.media_records != report.media_record_count
        or curation.report.annotation_only_records != report.annotation_only_record_count
        or len(curation.records) != report.curation_record_count
        or curation.report.training_authorized
        or AssetPurpose.BLIND_FINAL_TEST
        in {purpose for source in actual_final for purpose in source.admitted_purposes}
    ):
        raise FinalDataDispositionError(
            "P4-013 derived facts do not match the fail-closed contract"
        )
    if final_data_runner_digest(repository_root) != runner_before:
        raise FinalDataDispositionError("P4-013 runner changed during evidence verification")
    return report


def _persist_exact(root: Path, destination: Path, payload: bytes) -> Path:
    if not payload or destination.parent != root:
        raise FinalDataDispositionError("P4-013 artifact destination is invalid")
    if destination.exists():
        current = _stable_owned_bytes(
            destination, expected_size=len(payload), label="existing P4-013 disposition"
        )
        if current != payload:
            raise FinalDataDispositionError(
                "P4-013 artifact identity conflicts with existing bytes"
            )
        return destination
    descriptor, name = tempfile.mkstemp(prefix=".artifact-", suffix=".tmp", dir=root)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, destination, follow_symlinks=False)
        except FileExistsError:
            current = _stable_owned_bytes(
                destination, expected_size=len(payload), label="existing P4-013 disposition"
            )
            if current != payload:
                raise FinalDataDispositionError(
                    "P4-013 artifact identity conflicts with existing bytes"
                )
        temporary.unlink()
        directory_descriptor = os.open(root, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def persist_final_data_disposition(
    report: P4013DispositionReportV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> FinalDataDispositionPersistence:
    """Persist one content-addressed, owner-only aggregate disposition."""

    expected = build_verified_current_p4_013_disposition(
        repository_root=repository_root, storage_volume=storage_volume
    )
    if report != expected:
        raise FinalDataDispositionError("P4-013 report does not match verified current evidence")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_run_directory(
        workspace, _DISPOSITION_DIRECTORY, create=True, label="P4-013 disposition"
    )
    payload = report.canonical_bytes()
    destination = root / f"report-{report.content_digest}.json"
    path = _persist_exact(root, destination, payload)
    reopened = _stable_owned_bytes(
        path, expected_size=len(payload), label="persisted P4-013 disposition"
    )
    if reopened != payload or P4013DispositionReportV1.from_json(reopened) != report:
        raise FinalDataDispositionError("persisted P4-013 disposition is invalid")
    return FinalDataDispositionPersistence(
        path=path,
        sha256=report.content_digest,
        byte_size=len(payload),
    )


def verify_final_data_disposition_persistence(
    report: P4013DispositionReportV1,
    *,
    repository_root: Path,
    storage_volume: Path,
) -> FinalDataDispositionPersistence:
    """Re-derive and reopen the exact persisted aggregate report."""

    expected = build_verified_current_p4_013_disposition(
        repository_root=repository_root, storage_volume=storage_volume
    )
    if report != expected:
        raise FinalDataDispositionError("P4-013 persisted report is stale")
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _safe_run_directory(
        workspace, _DISPOSITION_DIRECTORY, create=False, label="P4-013 disposition"
    )
    payload = report.canonical_bytes()
    path = root / f"report-{report.content_digest}.json"
    reopened = _stable_owned_bytes(
        path, expected_size=len(payload), label="persisted P4-013 disposition"
    )
    if reopened != payload or P4013DispositionReportV1.from_json(reopened) != report:
        raise FinalDataDispositionError("persisted P4-013 disposition is invalid")
    return FinalDataDispositionPersistence(
        path=path,
        sha256=report.content_digest,
        byte_size=len(payload),
    )


def _canonical_execution_paths(
    *, python_executable: Path, entry_point: Path, repository_root: Path
) -> tuple[Path, Path, Path]:
    if any(not item.is_absolute() for item in (python_executable, entry_point, repository_root)):
        raise FinalDataDispositionError("P4-013 runner paths must be absolute")
    try:
        root = repository_root.resolve(strict=True)
        canonical_entry = root / "scripts" / "phase4_disposition_final_data.py"
        canonical_python = root / ".venv" / "bin" / "python"
        resolved_python = canonical_python.resolve(strict=True)
        python_value = resolved_python.stat(follow_symlinks=False)
    except OSError as error:
        raise FinalDataDispositionError("P4-013 runner path is unavailable") from error
    if (
        root != repository_root
        or repository_root.is_symlink()
        or entry_point.is_symlink()
        or entry_point.resolve(strict=True) != canonical_entry
        or python_executable != canonical_python
        or python_executable.resolve(strict=True) != resolved_python
        or resolved_python.is_symlink()
        or not stat.S_ISREG(python_value.st_mode)
        or python_value.st_uid != os.geteuid()
        or python_value.st_mode & 0o022
        or not python_value.st_mode & stat.S_IXUSR
    ):
        raise FinalDataDispositionError("P4-013 runner path is not canonical")
    return canonical_python, canonical_entry, root


def build_sandboxed_final_data_command(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> tuple[str, ...]:
    """Build the only supported real-evidence P4-013 command."""

    if (
        platform.system() != "Darwin"
        or not Path("/usr/bin/sandbox-exec").is_file()
        or not storage_volume.is_absolute()
    ):
        raise FinalDataDispositionError("P4-013 network sandbox is unavailable")
    interpreter, entry, root = _canonical_execution_paths(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
    )
    return (
        "/usr/bin/sandbox-exec",
        "-p",
        _NETWORK_SANDBOX_PROFILE,
        os.fspath(interpreter),
        "-I",
        "-B",
        os.fspath(entry),
        "--inside-network-sandbox",
        "--repository-root",
        os.fspath(root),
        "--storage-volume",
        os.fspath(storage_volume),
    )


def final_data_network_sandbox_is_active() -> bool:
    return os.environ.get(_NETWORK_SANDBOX_MARKER) == "1" and sys.flags.isolated == 1


def run_sandboxed_final_data_disposition(
    *,
    python_executable: Path,
    entry_point: Path,
    repository_root: Path,
    storage_volume: Path,
) -> P4013DispositionReportV1:
    """Run P4-013 without network access, then independently verify persistence."""

    if sys.flags.isolated != 1 or not final_data_module_provenance_is_exact(repository_root):
        raise FinalDataDispositionError("P4-013 runner provenance is invalid")
    command = build_sandboxed_final_data_command(
        python_executable=python_executable,
        entry_point=entry_point,
        repository_root=repository_root,
        storage_volume=storage_volume,
    )
    runner_before = final_data_runner_digest(repository_root)
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=FINAL_DATA_WALL_TIME_SECONDS,
            env={"LANG": "C", "LC_ALL": "C", _NETWORK_SANDBOX_MARKER: "1"},
        )
    except subprocess.TimeoutExpired as error:
        raise FinalDataDispositionError("P4-013 network sandbox timed out") from error
    if (
        completed.returncode != 0
        or completed.stderr
        or not completed.stdout
        or final_data_runner_digest(repository_root) != runner_before
    ):
        raise FinalDataDispositionError("P4-013 network sandbox execution failed")
    report = P4013DispositionReportV1.from_json(completed.stdout)
    if report.bindings.runner_bundle_sha256 != runner_before:
        raise FinalDataDispositionError("P4-013 report runner binding is invalid")
    verify_final_data_disposition_persistence(
        report,
        repository_root=repository_root,
        storage_volume=storage_volume,
    )
    if final_data_runner_digest(
        repository_root
    ) != runner_before or not final_data_module_provenance_is_exact(repository_root):
        raise FinalDataDispositionError("P4-013 runner changed during verification")
    return report


__all__ = [
    "FINAL_DATA_WALL_TIME_SECONDS",
    "FinalDataDispositionError",
    "FinalDataDispositionPersistence",
    "build_sandboxed_final_data_command",
    "build_verified_current_p4_013_disposition",
    "final_data_module_provenance_is_exact",
    "final_data_network_sandbox_is_active",
    "final_data_runner_digest",
    "persist_final_data_disposition",
    "run_sandboxed_final_data_disposition",
    "verify_final_data_disposition_persistence",
]
