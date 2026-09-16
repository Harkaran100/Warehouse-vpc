from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.baseline_disposition import (
    P4_014A_REPORT_IDENTITY,
    P4015BaselineDispositionV1,
    P4015Disposition,
    build_p4_015_not_comparable_report,
    p4_015_derivation_bundle_sha256,
    persist_p4_015_report,
)
from warehouse_vpc.modeling.development_evaluation import (
    P4_013_RUNNER_SHA256,
    P4_014_RUNNER_SHA256,
    P4014AQualificationReportV1,
    build_p4_014a_action_proposal,
    build_p4_014a_insufficiency_report,
)
from warehouse_vpc.modeling.final_data_disposition import (
    _current_p4_013_disposition_template,
)
from warehouse_vpc.modeling.gate_packet import (
    P4014GatePacketV1,
    build_proposed_p4_014_gate_packet,
)

_COMMIT = "d22ff8262dd1c0fea0c47efd3bf446af23e6bfb8"
_P4_014A_RUNNER = "9eb00e84d723907cc4bb9e7ca24f48ac6140e9a2adfb3d6d1aeb6d8cc65b7f52"
_BUNDLE = "a" * 64


def _gate_packet(*, runner: str = P4_014_RUNNER_SHA256) -> P4014GatePacketV1:
    return build_proposed_p4_014_gate_packet(
        _current_p4_013_disposition_template(P4_013_RUNNER_SHA256),
        gate_packet_runner_sha256=runner,
    )


def _development_report(*, attempt: int = 1) -> P4014AQualificationReportV1:
    disposition = _current_p4_013_disposition_template(P4_013_RUNNER_SHA256)
    gate_packet = _gate_packet()
    proposal = build_p4_014a_action_proposal(
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_P4_014A_RUNNER,
    )
    return build_p4_014a_insufficiency_report(
        disposition,
        gate_packet,
        proposal,
        approved_action_proposal_sha256=proposal.content_digest,
        execution_repository_commit=_COMMIT,
        runner_bundle_sha256=_P4_014A_RUNNER,
        attempt_number=attempt,
    )


def _report() -> P4015BaselineDispositionV1:
    return build_p4_015_not_comparable_report(
        _gate_packet().canonical_bytes(),
        _development_report().canonical_bytes(),
        derivation_bundle_sha256=_BUNDLE,
    )


def test_exact_input_factories_reproduce_external_evidence_identities() -> None:
    gate_packet = _gate_packet()
    development = _development_report()

    assert gate_packet.content_digest == (
        "5961711f49f468dacbc718cfec60dfe0f59d7355cfce0295899d5802e7eaa30d"
    )
    assert len(gate_packet.canonical_bytes()) == 18_698
    assert development.content_digest == P4_014A_REPORT_IDENTITY.sha256
    assert len(development.canonical_bytes()) == P4_014A_REPORT_IDENTITY.byte_size


def test_current_baseline_is_explicitly_not_comparable_without_execution() -> None:
    report = _report()

    assert report.disposition is P4015Disposition.NOT_COMPARABLE
    assert report.reason_codes == (
        "baseline-execution-not-authorized",
        "complete-development-evaluation-unavailable",
        "qualified-comparison-boundary-unavailable",
    )
    assert report.model_load_count == 0
    assert report.prediction_count == 0
    assert report.evaluation_attempt_count == 0
    assert not report.qualified_development_evaluation_available
    assert not report.release_comparison_qualified
    assert report.development_lane_disposition_complete
    assert report.g4_train_required
    assert not report.training_authorized
    assert not report.promotion_authorized
    assert P4015BaselineDispositionV1.from_json(report.canonical_bytes()) == report


def test_builder_rejects_noncanonical_or_noncurrent_evidence() -> None:
    gate = _gate_packet().canonical_bytes()
    development = _development_report().canonical_bytes()

    with pytest.raises(ValueError):
        build_p4_015_not_comparable_report(
            b" " + gate,
            development,
            derivation_bundle_sha256=_BUNDLE,
        )
    with pytest.raises(ValueError, match="exact current artifact"):
        build_p4_015_not_comparable_report(
            _gate_packet(runner="f" * 64).canonical_bytes(),
            development,
            derivation_bundle_sha256=_BUNDLE,
        )
    with pytest.raises(ValueError, match="exact current artifact"):
        build_p4_015_not_comparable_report(
            gate,
            _development_report(attempt=2).canonical_bytes(),
            derivation_bundle_sha256=_BUNDLE,
        )


def test_report_contract_rejects_claim_expansion_and_reason_drift() -> None:
    value = _report().model_dump(mode="python")
    value["training_authorized"] = True
    with pytest.raises(ValidationError):
        P4015BaselineDispositionV1.model_validate(value)

    value = _report().model_dump(mode="python")
    value["reason_codes"] = ("baseline-execution-not-authorized",)
    with pytest.raises(ValidationError, match="reason codes"):
        P4015BaselineDispositionV1.model_validate(value)

    value = _report().model_dump(mode="python")
    value["schema_version"] = "1"
    with pytest.raises(ValidationError, match="exact integer"):
        P4015BaselineDispositionV1.model_validate(value)

    value = _report().model_dump(mode="python")
    bindings = dict(value["bindings"])
    bindings["yolo26s_artifact"] = {"sha256": "f" * 64, "byte_size": 1}
    value["bindings"] = bindings
    with pytest.raises(ValidationError, match="exact current evidence"):
        P4015BaselineDispositionV1.model_validate(value)


def test_derivation_bundle_binds_only_the_two_runtime_sources(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    script = repository / "scripts/phase4_disposition_baseline.py"
    module = repository / "src/warehouse_vpc/modeling/baseline_disposition.py"
    script.parent.mkdir(parents=True)
    module.parent.mkdir(parents=True)
    script.write_bytes(b"script")
    module.write_bytes(b"module")

    first = p4_015_derivation_bundle_sha256(repository)
    module.write_bytes(b"changed")
    second = p4_015_derivation_bundle_sha256(repository)

    assert first != second
    assert len(first) == len(second) == 64


def test_persistence_is_owner_only_idempotent_and_conflict_safe(tmp_path: Path) -> None:
    output = tmp_path / "p4-015"
    report = _report()

    first = persist_p4_015_report(report, output)
    second = persist_p4_015_report(report, output)

    assert first == second
    assert first.read_bytes() == report.canonical_bytes()
    assert stat.S_IMODE(output.stat().st_mode) == 0o700
    assert stat.S_IMODE(first.stat().st_mode) == 0o600

    first.write_bytes(b"different")
    with pytest.raises(ValueError, match="conflicts"):
        persist_p4_015_report(report, output)


def test_persistence_rejects_a_hardlinked_existing_report(tmp_path: Path) -> None:
    output = tmp_path / "p4-015"
    report = _report()
    destination = persist_p4_015_report(report, output)
    alias = tmp_path / "alias.json"
    os.link(destination, alias)

    with pytest.raises(ValueError, match="conflicts"):
        persist_p4_015_report(report, output)


def test_cli_writes_one_canonical_report_without_model_or_data_access(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[2]
    gate = tmp_path / "gate.json"
    development = tmp_path / "development.json"
    output = tmp_path / "p4-015"
    gate.write_bytes(_gate_packet().canonical_bytes())
    development.write_bytes(_development_report().canonical_bytes())

    completed = subprocess.run(
        [
            os.fspath(repository / ".venv/bin/python"),
            os.fspath(repository / "scripts/phase4_disposition_baseline.py"),
            "--repository-root",
            os.fspath(repository),
            "--gate-packet",
            os.fspath(gate),
            "--development-evaluation",
            os.fspath(development),
            "--output-directory",
            os.fspath(output),
        ],
        cwd=repository,
        check=False,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": os.fspath(repository / "src")},
        text=True,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr
    safe = json.loads(completed.stdout)
    assert safe["event"] == "p4_015.completed"
    assert safe["disposition"] == "NOT_COMPARABLE"
    report_path = output / safe["report_file"]
    parsed = P4015BaselineDispositionV1.from_json(report_path.read_bytes())
    assert parsed.content_digest == safe["report_sha256"]
    assert parsed.model_load_count == 0
    assert parsed.prediction_count == 0
