"""Non-executing P4-015 disposition for the current development baseline."""

from __future__ import annotations

import hashlib
import hmac
import os
import stat
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal, cast

from pydantic import StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.development_evaluation import (
    P4_014_GATE_PACKET_IDENTITY,
    P4014AQualificationReportV1,
)
from warehouse_vpc.modeling.final_data_disposition import ArtifactIdentityV1, EvidenceDisposition
from warehouse_vpc.modeling.gate_packet import EvidenceRole, ExperimentKind, P4014GatePacketV1

P4_015_SCHEMA_VERSION = 1
MAX_P4_015_REPORT_BYTES = 32 * 1024
P4_014A_REPORT_IDENTITY = ArtifactIdentityV1(
    sha256="1e75adee4cdc91560c8512178588a63b0108b05da0270e7169a55c0172713454",
    byte_size=30_889,
)
_YOLO26S_ARTIFACT = ArtifactIdentityV1(
    sha256="646f8bc3fe0a656803d95c294f7852321748cb29d13466a1af8862e2db384a1b",
    byte_size=20_422_725,
)
_YOLO26S_SOURCE_MANIFEST_SHA256 = (
    "21c7184997a189207c35df8f7546cf455c5752bb0a8ac5118bf785aaec944e30"
)
_DERIVATION_SOURCE_PATHS = (
    PurePosixPath("scripts/phase4_disposition_baseline.py"),
    PurePosixPath("src/warehouse_vpc/modeling/baseline_disposition.py"),
)

type SafeToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z0-9][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
class P4015Disposition(StrEnum):
    NOT_COMPARABLE = "NOT_COMPARABLE"


class P4015BindingsV1(ContractModel):
    p4_014_gate_packet: ArtifactIdentityV1
    p4_014a_report: ArtifactIdentityV1
    yolo26s_artifact: ArtifactIdentityV1
    yolo26s_source_manifest_sha256: Sha256Digest
    derivation_bundle_sha256: Sha256Digest

    @field_validator(
        "p4_014_gate_packet", "p4_014a_report", "yolo26s_artifact", mode="before"
    )
    @classmethod
    def _revalidate_artifacts(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @model_validator(mode="after")
    def _require_current_evidence(self) -> P4015BindingsV1:
        if (
            self.p4_014_gate_packet != P4_014_GATE_PACKET_IDENTITY
            or self.p4_014a_report != P4_014A_REPORT_IDENTITY
            or self.yolo26s_artifact != _YOLO26S_ARTIFACT
            or self.yolo26s_source_manifest_sha256 != _YOLO26S_SOURCE_MANIFEST_SHA256
        ):
            raise ValueError("P4-015 bindings do not match the exact current evidence")
        return self


class P4015BaselineDispositionV1(ContractModel):
    """Canonical proof that no honest baseline comparison can run yet."""

    schema_version: Literal[1] = 1
    report_id: Literal["p4-015-current-data-baseline"] = "p4-015-current-data-baseline"
    ticket_id: Literal["p4-015"] = "p4-015"
    decision_reference: Literal["d4-023"] = "d4-023"
    disposition: Literal[P4015Disposition.NOT_COMPARABLE] = P4015Disposition.NOT_COMPARABLE
    bindings: P4015BindingsV1
    reason_codes: tuple[SafeToken, ...] = (
        "baseline-execution-not-authorized",
        "complete-development-evaluation-unavailable",
        "qualified-comparison-boundary-unavailable",
    )
    required_evidence: Literal[EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION] = (
        EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION
    )
    model_load_count: Literal[0] = 0
    prediction_count: Literal[0] = 0
    evaluation_attempt_count: Literal[0] = 0
    qualified_development_evaluation_available: Literal[False] = False
    release_comparison_qualified: Literal[False] = False
    development_lane_disposition_complete: Literal[True] = True
    g4_train_required: Literal[True] = True
    training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-015 schema version must be an exact integer")
        return value

    @field_validator(
        "model_load_count", "prediction_count", "evaluation_attempt_count", mode="before"
    )
    @classmethod
    def _require_exact_counts(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("P4-015 counts must be exact integers")
        return value

    @field_validator(
        "qualified_development_evaluation_available",
        "release_comparison_qualified",
        "development_lane_disposition_complete",
        "g4_train_required",
        "training_authorized",
        "promotion_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_flags(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("P4-015 flags must be exact booleans")
        return value

    @field_validator("bindings", mode="before")
    @classmethod
    def _revalidate_bindings(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("reason_codes")
    @classmethod
    def _require_exact_reasons(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        expected = (
            "baseline-execution-not-authorized",
            "complete-development-evaluation-unavailable",
            "qualified-comparison-boundary-unavailable",
        )
        if values != expected:
            raise ValueError("P4-015 reason codes must remain exact")
        return values

    @model_validator(mode="after")
    def _require_non_authorizing_disposition(self) -> P4015BaselineDispositionV1:
        if (
            self.model_load_count
            or self.prediction_count
            or self.evaluation_attempt_count
            or self.qualified_development_evaluation_available
            or self.release_comparison_qualified
            or not self.development_lane_disposition_complete
            or not self.g4_train_required
            or self.training_authorized
            or self.promotion_authorized
        ):
            raise ValueError("P4-015 disposition cannot claim execution or authority")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_P4_015_REPORT_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> P4015BaselineDispositionV1:
        encoded = raw.encode("utf-8") if isinstance(raw, str) else raw
        value = parse_json_strict(encoded, max_bytes=MAX_P4_015_REPORT_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise ValueError("P4-015 report version is invalid")
        report = cls.model_validate(value)
        if not hmac.compare_digest(report.canonical_bytes(), encoded):
            raise ValueError("P4-015 report must use canonical JSON bytes")
        return report


def _require_exact_input(
    raw: bytes,
    canonical: bytes,
    expected: ArtifactIdentityV1,
    *,
    label: str,
) -> None:
    observed = ArtifactIdentityV1(sha256=hashlib.sha256(raw).hexdigest(), byte_size=len(raw))
    if (
        observed != expected
        or not hmac.compare_digest(raw, canonical)
        or not hmac.compare_digest(observed.sha256, expected.sha256)
    ):
        raise ValueError(f"P4-015 {label} does not match the exact current artifact")


def build_p4_015_not_comparable_report(
    gate_packet_bytes: bytes,
    development_evaluation_bytes: bytes,
    *,
    derivation_bundle_sha256: str,
) -> P4015BaselineDispositionV1:
    """Derive the only honest current P4-015 result without model execution."""

    gate_packet = P4014GatePacketV1.from_json(gate_packet_bytes)
    development = P4014AQualificationReportV1.from_json(development_evaluation_bytes)
    _require_exact_input(
        gate_packet_bytes,
        gate_packet.canonical_bytes(),
        P4_014_GATE_PACKET_IDENTITY,
        label="gate packet",
    )
    _require_exact_input(
        development_evaluation_bytes,
        development.canonical_bytes(),
        P4_014A_REPORT_IDENTITY,
        label="development-evaluation report",
    )

    baseline = tuple(
        experiment
        for experiment in gate_packet.experiments
        if experiment.kind is ExperimentKind.BASELINE_EVALUATION
    )
    if (
        len(baseline) != 1
        or baseline[0].required_evidence
        != (EvidenceRole.COMPLETE_DEVELOPMENT_EVALUATION,)
        or baseline[0].execution_authorized
        or gate_packet.baseline_execution_authorized
        or gate_packet.regression.unsupported_baseline_result != "NOT_COMPARABLE"
    ):
        raise ValueError("P4-015 gate packet does not require the frozen baseline disposition")
    if (
        development.disposition is not EvidenceDisposition.INSUFFICIENT_EVIDENCE
        or development.qualified_development_evaluation_manifest is not None
        or development.evidence_universe.qualified_complete_evaluation_record_count != 0
        or development.evidence_universe.qualifying_independent_evaluation_group_count != 0
        or development.baseline_evaluation_authorized
    ):
        raise ValueError("P4-015 development evidence no longer requires NOT_COMPARABLE")

    return P4015BaselineDispositionV1(
        bindings=P4015BindingsV1(
            p4_014_gate_packet=P4_014_GATE_PACKET_IDENTITY,
            p4_014a_report=P4_014A_REPORT_IDENTITY,
            yolo26s_artifact=gate_packet.bindings.yolo26s_artifact,
            yolo26s_source_manifest_sha256=(
                gate_packet.bindings.yolo26s_source_manifest_sha256
            ),
            derivation_bundle_sha256=derivation_bundle_sha256,
        )
    )


def p4_015_derivation_bundle_sha256(repository_root: Path) -> str:
    """Bind a disposition to the two small source files that derive and persist it."""

    if not repository_root.is_absolute() or repository_root.is_symlink():
        raise ValueError("P4-015 repository root is invalid")
    root = repository_root.resolve(strict=True)
    digest = hashlib.sha256()
    for relative in _DERIVATION_SOURCE_PATHS:
        path = root.joinpath(*relative.parts)
        value = path.lstat()
        if not stat.S_ISREG(value.st_mode) or path.is_symlink() or value.st_size > 2_000_000:
            raise ValueError("P4-015 derivation source is invalid")
        content = path.read_bytes()
        encoded = relative.as_posix().encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def persist_p4_015_report(
    report: P4015BaselineDispositionV1, output_directory: Path
) -> Path:
    """Persist one deterministic owner-only report without replacing other bytes."""

    if not output_directory.is_absolute() or output_directory.is_symlink():
        raise ValueError("P4-015 output directory is invalid")
    output_directory.mkdir(mode=0o700, parents=False, exist_ok=True)
    directory_state = output_directory.lstat()
    if (
        not stat.S_ISDIR(directory_state.st_mode)
        or directory_state.st_uid != os.geteuid()
        or stat.S_IMODE(directory_state.st_mode) != 0o700
    ):
        raise ValueError("P4-015 output directory is unsafe")

    payload = report.canonical_bytes()
    destination = output_directory / f"report-{report.content_digest}.json"
    try:
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        state = destination.lstat()
        if (
            not stat.S_ISREG(state.st_mode)
            or destination.is_symlink()
            or state.st_uid != os.geteuid()
            or stat.S_IMODE(state.st_mode) != 0o600
            or state.st_nlink != 1
            or destination.read_bytes() != payload
        ):
            raise ValueError("P4-015 report identity conflicts with existing bytes") from None
        return destination
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    directory_descriptor = os.open(output_directory, os.O_RDONLY)
    try:
        os.fsync(directory_descriptor)
    finally:
        os.close(directory_descriptor)
    return destination


__all__ = [
    "MAX_P4_015_REPORT_BYTES",
    "P4_014A_REPORT_IDENTITY",
    "P4_015_SCHEMA_VERSION",
    "P4015BaselineDispositionV1",
    "P4015BindingsV1",
    "P4015Disposition",
    "build_p4_015_not_comparable_report",
    "p4_015_derivation_bundle_sha256",
    "persist_p4_015_report",
]
