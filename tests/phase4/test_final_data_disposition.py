from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.final_data_disposition import (
    MAX_P4_013_DISPOSITION_BYTES,
    EvidenceDisposition,
    EvidenceState,
    NegativeDisqualifier,
    P4013DispositionReportV1,
    _current_p4_013_disposition_template,
)

_RUNNER = "f" * 64


def _payload() -> dict[str, object]:
    return _current_p4_013_disposition_template(_RUNNER).model_dump(mode="json")


def test_current_disposition_is_complete_but_insufficient_and_non_authorizing() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)

    assert report.analysis_outcome == "COMPLETE"
    assert report.disposition is EvidenceDisposition.INSUFFICIENT_EVIDENCE
    assert report.final_test.disposition is EvidenceDisposition.INSUFFICIENT_EVIDENCE
    assert report.temporal.disposition is EvidenceDisposition.INSUFFICIENT_EVIDENCE
    assert report.negative_evidence.disposition is EvidenceDisposition.INSUFFICIENT_EVIDENCE
    assert report.g4_final_data_required is True
    assert report.blind_final_access_authorized is False
    assert report.tracker_qualification_authorized is False
    assert report.new_data_acquisition_authorized is False
    assert report.training_authorized is False


def test_current_disposition_reconciles_exact_current_counts() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)

    assert report.curation_record_count == 28_411
    assert report.media_record_count == 28_401
    assert report.annotation_only_record_count == 10
    assert report.final_test.current_record_count == 28_411
    assert report.final_test.publisher_test_record_count == 553
    assert report.final_test.eligible_final_record_count == 0
    assert [source.publisher_test_records for source in report.final_test.source_facts] == [
        412,
        141,
        0,
    ]
    assert report.temporal.qualifying_source_count == 0
    assert report.temporal.qualifying_sequence_count == 0
    assert report.temporal.qualifying_frame_count == 0
    assert report.temporal.qualifying_track_count == 0
    assert [source.media_record_count for source in report.temporal.sources] == [
        21_392,
        1_416,
        5_593,
    ]
    assert report.negative_evidence.unknown_completeness_record_count == 28_411
    assert report.negative_evidence.prohibited_negative_supervision_record_count == 28_411
    assert report.negative_evidence.qualified_negative_record_count == 0


def test_publisher_test_partitions_cannot_be_relabelled_blind_final() -> None:
    payload = _payload()
    final_test = payload["final_test"]
    assert isinstance(final_test, dict)

    final_test["publisher_test_is_final"] = True
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)

    payload = _payload()
    final_test = payload["final_test"]
    assert isinstance(final_test, dict)
    sources = final_test["source_facts"]
    assert isinstance(sources, list)
    assert isinstance(sources[0], dict)
    purposes = sources[0]["admitted_purposes"]
    assert isinstance(purposes, list)
    purposes.append("BLIND_FINAL_TEST")
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


def test_developer_storage_and_policy_only_do_not_authorize_blind_access() -> None:
    for field_name, value in (
        ("custody", "INDEPENDENT_BOUNDARY"),
        ("one_access", "ENFORCEABLE_ZERO_ACCESSES"),
        ("access_authorized", True),
        ("eligible_final_record_count", 1),
    ):
        payload = _payload()
        final_test = payload["final_test"]
        assert isinstance(final_test, dict)
        final_test[field_name] = value
        with pytest.raises(ValidationError):
            P4013DispositionReportV1.model_validate(payload)


def test_current_sources_and_source_manifest_bindings_are_exact() -> None:
    payload = _payload()
    final_test = payload["final_test"]
    assert isinstance(final_test, dict)
    sources = final_test["source_facts"]
    assert isinstance(sources, list)

    sources.pop()
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)

    payload = _payload()
    final_test = payload["final_test"]
    assert isinstance(final_test, dict)
    sources = final_test["source_facts"]
    assert isinstance(sources, list)
    assert isinstance(sources[0], dict)
    sources[0]["reason_codes"] = ["independent-final-source", "known-development-source"]
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)

    payload = _payload()
    final_test = payload["final_test"]
    assert isinstance(final_test, dict)
    sources = final_test["source_facts"]
    assert isinstance(sources, list)
    assert isinstance(sources[0], dict)
    sources[0]["source_manifest_sha256s"] = ["0" * 64]
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


def test_current_final_source_table_matches_independent_golden_facts() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)

    assert {
        source.source_id: {
            "manifests": source.source_manifest_sha256s,
            "purposes": tuple(purpose.value for purpose in source.admitted_purposes),
            "publisher_test_records": source.publisher_test_records,
            "reasons": source.reason_codes,
        }
        for source in report.final_test.source_facts
    } == {
        "addverb-warehouse": {
            "manifests": ("899bad6aac4fe81a19ad46473a335d74cb92b62ff3f214e26f64b762f11e33cb",),
            "purposes": ("DEVELOPMENT_TEST", "TRAINING", "VALIDATION"),
            "publisher_test_records": 412,
            "reasons": ("blind-purpose-not-authorized", "known-development-source"),
        },
        "construction-ppe": {
            "manifests": ("75ddb8844b433111de49695ceeea43a6ac07605ffbe5ab48dc044677b1e1ded4",),
            "purposes": ("DEVELOPMENT_TEST", "TRAINING", "VALIDATION"),
            "publisher_test_records": 141,
            "reasons": ("blind-purpose-not-authorized", "known-development-source"),
        },
        "loco": {
            "manifests": (
                "3becf1e563fbd4c75eeae9c8ba7073f8001fa6c23d86841355889c48befb14ca",
                "685e304fc772eac9112db464ebc58b7f5b5ebcc7d945b64232a07962adce3815",
            ),
            "purposes": (
                "DEVELOPMENT_TEST",
                "GAP_ANALYSIS",
                "TRAINING",
                "VALIDATION",
            ),
            "publisher_test_records": 0,
            "reasons": ("blind-purpose-not-authorized", "known-development-source"),
        },
    }


@pytest.mark.parametrize(
    "unknown_key",
    [
        "camera-identity",
        "capture-timing",
        "facility-identity",
        "physical-scene-identity",
        "temporal-sequence",
    ],
)
def test_every_unknown_independence_key_remains_visible(unknown_key: str) -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    assert unknown_key in report.final_test.unknown_grouping_keys


def test_filename_and_path_context_cannot_become_temporal_proof() -> None:
    payload = _payload()
    temporal = payload["temporal"]
    assert isinstance(temporal, dict)
    sources = temporal["sources"]
    assert isinstance(sources, list)

    for source in sources:
        assert isinstance(source, dict)
        assert source["context_use"] == EvidenceState.CONTEXT_ONLY.value
        assert source["persistent_track_identity"] == EvidenceState.NOT_PROVIDED.value
        assert source["declared_timebase"] == EvidenceState.UNKNOWN.value
        assert source["evaluation_isolation"] == EvidenceState.UNKNOWN.value
        assert source["session_reset_boundaries"] == EvidenceState.NOT_PROVIDED.value
        assert source["occlusion_entry_exit_truth"] == EvidenceState.NOT_PROVIDED.value
        assert source["motion_state_truth"] == EvidenceState.NOT_PROVIDED.value
        assert source["qualifying_sequence_count"] == 0
        assert source["qualifying_frame_count"] == 0
        assert source["qualifying_track_count"] == 0

    assert isinstance(sources[0], dict)
    sources[0]["sequence_identity"] = "PROVEN"
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


def test_temporal_reason_codes_do_not_infer_camera_identity() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    addverb = next(
        source for source in report.temporal.sources if source.source_id == "addverb-warehouse"
    )

    assert "publisher-prefix-cross-partition-dependency" in addverb.reason_codes
    assert all("cross-camera" not in reason for reason in addverb.reason_codes)


@pytest.mark.parametrize(
    "field_name,value",
    [
        ("context_use", "TEMPORAL_ORDER"),
        ("camera_identity", "PROVEN"),
        ("capture_timing", "PROVEN"),
        ("continuous_frame_coverage", "PROVEN"),
        ("persistent_track_identity", "PROVEN"),
        ("qualifying_sequence_count", 1),
        ("qualifying_frame_count", 1),
        ("qualifying_track_count", 1),
        ("disposition", "QUALIFIED"),
    ],
)
def test_temporal_evidence_cannot_be_fabricated(field_name: str, value: object) -> None:
    payload = _payload()
    temporal = payload["temporal"]
    assert isinstance(temporal, dict)
    sources = temporal["sources"]
    assert isinstance(sources, list)
    assert isinstance(sources[0], dict)
    sources[0][field_name] = value

    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


@pytest.mark.parametrize(
    "source_id,forged_method",
    [
        ("addverb-warehouse", "frame-index"),
        ("construction-ppe", "image-number-order"),
        ("loco", "coco-image-id"),
    ],
)
def test_opaque_identifiers_cannot_be_repurposed_as_tracks_or_order(
    source_id: str, forged_method: str
) -> None:
    payload = _payload()
    temporal = payload["temporal"]
    assert isinstance(temporal, dict)
    sources = temporal["sources"]
    assert isinstance(sources, list)
    source = next(item for item in sources if item["source_id"] == source_id)
    source["context_methods"] = [forged_method]

    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


def test_unqualified_pools_cannot_become_negative_supervision() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    observed = {item.reason: item.count for item in report.negative_evidence.disqualifier_counts}
    assert observed == {
        NegativeDisqualifier.BLOCKING_MAPPING_GAP: 9_979,
        NegativeDisqualifier.CONTEXT_ONLY_STATE_LABELS: 4,
        NegativeDisqualifier.EXCLUDED_OUT_OF_SCOPE_LABELS: 52,
        NegativeDisqualifier.NO_SOURCE_MEDIA: 10,
        NegativeDisqualifier.UNREFERENCED_MEDIA: 496,
        NegativeDisqualifier.UNKNOWN_ANNOTATION_COMPLETENESS: 28_411,
    }
    assert report.negative_evidence.missing_annotation_semantics == "NOT_TARGET_ABSENCE"


def test_negative_disqualifier_counts_are_assertions_not_a_partition() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    assert sum(item.count for item in report.negative_evidence.disqualifier_counts) > 28_411


@pytest.mark.parametrize(
    "field_name,value",
    [
        ("qualified_negative_record_count", 1),
        ("qualified_negative_independent_group_count", 1),
        ("qualified_negative_duration_milliseconds", 1),
        ("missing_annotation_semantics", "TARGET_ABSENCE"),
        ("disposition", "QUALIFIED"),
    ],
)
def test_negative_evidence_cannot_be_fabricated(field_name: str, value: object) -> None:
    payload = _payload()
    negative = payload["negative_evidence"]
    assert isinstance(negative, dict)
    negative[field_name] = value

    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


def test_every_upstream_artifact_identity_is_exact() -> None:
    payload = _payload()
    bindings = payload["bindings"]
    assert isinstance(bindings, dict)
    assert {
        name: (value["sha256"], value["byte_size"])
        for name, value in bindings.items()
        if name != "runner_bundle_sha256" and isinstance(value, dict)
    } == {
        "characterization_report": (
            "16df78c8cadf9bd5502375c632f342ae50fc8e39f278b161969cb819a262a107",
            8_989,
        ),
        "characterization_detail": (
            "ad802e610f0d91ef8cdb530ad8e7077771862cc45d7dc256d4017a78d9186620",
            21_156_011,
        ),
        "dependency_report": (
            "cdf6d315a4760091e5aade9f7f8072f78e7b2dd91406238af81c320e7a7dca30",
            3_268,
        ),
        "dependency_detail": (
            "8e36c734fc7dcb17900bf7e29c76b6dc33446b398e8fd54c7264f2e2de9dd7b9",
            178_432_857,
        ),
        "curation_report": (
            "8d176cae6f149e1e6e8e85ca50786e03e07f3fcb6d5b3f97acd3cef2b2268d34",
            2_726,
        ),
        "candidates": (
            "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154",
            29_824_220,
        ),
        "dispositions": (
            "edb84da365dc04b161bd37d64a4587205bdef186b7efd6a938c423305fe62866",
            17_433_559,
        ),
        "unresolved_similarity": (
            "47704fa7b3e4e10ab6db36df55810256588248ae9373a3a2859b619531ee35cc",
            258_641_990,
        ),
    }

    for field_name, value in bindings.items():
        if field_name == "runner_bundle_sha256":
            continue
        assert isinstance(value, dict)
        changed = _payload()
        changed_bindings = changed["bindings"]
        assert isinstance(changed_bindings, dict)
        changed_identity = changed_bindings[field_name]
        assert isinstance(changed_identity, dict)
        changed_identity["byte_size"] = int(changed_identity["byte_size"]) + 1
        with pytest.raises(ValidationError):
            P4013DispositionReportV1.model_validate(changed)

        changed = _payload()
        changed_bindings = changed["bindings"]
        assert isinstance(changed_bindings, dict)
        changed_identity = changed_bindings[field_name]
        assert isinstance(changed_identity, dict)
        changed_identity["sha256"] = "0" * 64
        with pytest.raises(ValidationError):
            P4013DispositionReportV1.model_validate(changed)


@pytest.mark.parametrize("value", [True, "28411", 28_411.0])
def test_counts_reject_coercion(value: object) -> None:
    payload = _payload()
    final_test = payload["final_test"]
    assert isinstance(final_test, dict)
    final_test["current_record_count"] = value
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


@pytest.mark.parametrize("value", [0, 1, "false", "true"])
def test_authorization_flags_reject_coercion(value: object) -> None:
    payload = _payload()
    payload["training_authorized"] = value
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.model_validate(payload)


def test_report_canonicalization_revalidates_forged_nested_models() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    forged_negative = report.negative_evidence.model_copy(
        update={"qualified_negative_record_count": 1}
    )
    forged = report.model_copy(update={"negative_evidence": forged_negative})

    with pytest.raises(ValidationError):
        forged.canonical_bytes()


def test_canonicalization_rejects_forged_authority_and_each_nested_section() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    forged_candidate = report.bindings.candidates.model_copy(update={"byte_size": 1})
    forged_bindings = report.bindings.model_copy(update={"candidates": forged_candidate})
    forged_final_source = report.final_test.source_facts[0].model_copy(
        update={"reason_codes": ("independent-final-source",)}
    )
    forged_final = report.final_test.model_copy(
        update={"source_facts": (forged_final_source, *report.final_test.source_facts[1:])}
    )
    forged_temporal_source = report.temporal.sources[0].model_copy(
        update={"qualifying_track_count": 1}
    )
    forged_temporal = report.temporal.model_copy(
        update={"sources": (forged_temporal_source, *report.temporal.sources[1:])}
    )
    forged_disqualifier = report.negative_evidence.disqualifier_counts[0].model_copy(
        update={"count": 1}
    )
    forged_negative = report.negative_evidence.model_copy(
        update={
            "disqualifier_counts": (
                forged_disqualifier,
                *report.negative_evidence.disqualifier_counts[1:],
            )
        }
    )

    forged_reports = (
        report.model_copy(update={"training_authorized": True}),
        report.model_copy(update={"bindings": forged_bindings}),
        report.model_copy(update={"final_test": forged_final}),
        report.model_copy(update={"temporal": forged_temporal}),
        report.model_copy(update={"negative_evidence": forged_negative}),
    )
    for forged in forged_reports:
        with pytest.raises(ValidationError):
            forged.canonical_bytes()


def test_report_ordering_is_canonical_and_digest_is_repeatable() -> None:
    first = _current_p4_013_disposition_template(_RUNNER)
    payload = first.model_dump(mode="python")
    payload["p4_013_gap_codes"] = tuple(reversed(payload["p4_013_gap_codes"]))
    final_test = payload["final_test"]
    temporal = payload["temporal"]
    negative = payload["negative_evidence"]
    assert isinstance(final_test, dict)
    assert isinstance(temporal, dict)
    assert isinstance(negative, dict)
    final_test["source_facts"] = tuple(reversed(final_test["source_facts"]))
    temporal["sources"] = tuple(reversed(temporal["sources"]))
    negative["disqualifier_counts"] = tuple(reversed(negative["disqualifier_counts"]))

    second = P4013DispositionReportV1.model_validate(payload)
    assert second.canonical_bytes() == first.canonical_bytes()
    assert second.content_digest == first.content_digest


def test_report_parser_rejects_duplicate_keys_extra_fields_and_bad_versions() -> None:
    with pytest.raises(ValueError):
        P4013DispositionReportV1.from_json(b'{"schema_version":1,"schema_version":1}')

    payload = _payload()
    payload["unexpected"] = "field"
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.from_json(json.dumps(payload))

    payload = _payload()
    payload["schema_version"] = 2
    with pytest.raises(ValidationError):
        P4013DispositionReportV1.from_json(json.dumps(payload))


def test_report_parser_rejects_oversized_input() -> None:
    with pytest.raises(ValueError):
        P4013DispositionReportV1.from_json(b" " * (MAX_P4_013_DISPOSITION_BYTES + 1))


def test_report_parser_rejects_noncanonical_bytes() -> None:
    with pytest.raises(ValueError, match="canonical JSON"):
        P4013DispositionReportV1.from_json(json.dumps(_payload(), indent=2))


def test_safe_aggregate_report_contains_no_paths_or_protected_membership() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    raw = report.canonical_bytes()

    for forbidden in (
        b"/Volumes/",
        b"/Users/",
        b"file://",
        b"source_sample_id",
        b"sample_id",
        b"media_sha256",
        b"annotation_sha256",
        b"component_id",
        b"thumbnail",
    ):
        assert forbidden not in raw


def test_report_round_trip_preserves_exact_canonical_identity() -> None:
    report = _current_p4_013_disposition_template(_RUNNER)
    parsed = P4013DispositionReportV1.from_json(report.canonical_bytes())

    assert parsed == report
    assert parsed.content_digest == report.content_digest
