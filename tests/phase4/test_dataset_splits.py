from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling import (
    AssetPurpose,
    BlindFinalAccessError,
    BlobIdentity,
    CanonicalArtifact,
    CanonicalRecordIdentity,
    DatasetGroupingSample,
    DatasetManifestBody,
    DatasetPartition,
    GroupingError,
    GroupingKey,
    GroupingPolicyV1,
    GroupingRequestV1,
    GroupKeyKind,
    LineageAuthority,
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    NearDuplicateObservation,
    PartitionMembershipArtifact,
    PartitionTarget,
    QuarantineReason,
    SourceGroupingRequirement,
    SplitAccessRole,
    SplitGenerationError,
    SplitPolicyV1,
    build_grouping,
    generate_split,
    read_partition_sample_ids,
)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _source(name: str = "source-a") -> ManifestReference:
    return ManifestReference(
        manifest_kind=ManifestKind.SOURCE_ASSET,
        manifest_digest=_digest(name),
    )


def _key(kind: GroupKeyKind, value: str) -> GroupingKey:
    return GroupingKey(kind=kind, value_sha256=_digest(value))


def _canonical_annotations(name: str = "canonical-annotations") -> BlobIdentity:
    return BlobIdentity(
        sha256=_digest(name),
        byte_size=100,
        media_type="application/x-ndjson",
    )


def _sample(
    sample_id: str,
    *,
    source: ManifestReference | None = None,
    keys: tuple[tuple[GroupKeyKind, str], ...] | None = None,
    media: str | None = None,
    lineage: LineageAuthority = LineageAuthority.ORIGINAL,
    parents: tuple[str, ...] = (),
) -> DatasetGroupingSample:
    selected_keys = keys or ((GroupKeyKind.SEQUENCE, f"sequence-{sample_id}"),)
    return DatasetGroupingSample(
        sample_id=sample_id,
        source_asset=source or _source(),
        source_media_sha256=_digest(media or f"media-{sample_id}"),
        grouping_keys=tuple(_key(kind, value) for kind, value in selected_keys),
        lineage_authority=lineage,
        derivative_parent_ids=parents,
    )


def _grouping_policy(
    *sources: ManifestReference,
    required: tuple[GroupKeyKind, ...] = (GroupKeyKind.SEQUENCE,),
    permitted_sensitive: tuple[GroupKeyKind, ...] = (),
    threshold: float = 0.9,
) -> GroupingPolicyV1:
    selected_sources = sources or (_source(),)
    return GroupingPolicyV1(
        policy_id="synthetic-grouping-policy",
        policy_version=1,
        source_requirements=tuple(
            SourceGroupingRequirement(
                source_asset=source,
                required_key_kinds=required,
            )
            for source in selected_sources
        ),
        permitted_sensitive_key_kinds=permitted_sensitive,
        near_duplicate_detector_id="synthetic-near-duplicate-detector",
        near_duplicate_detector_version=1,
        near_duplicate_detector_sha256=_digest("near-duplicate-detector"),
        near_duplicate_similarity_threshold=threshold,
    )


def _request(
    samples: tuple[DatasetGroupingSample, ...],
    *,
    policy: GroupingPolicyV1 | None = None,
    observations: tuple[NearDuplicateObservation, ...] = (),
) -> GroupingRequestV1:
    return GroupingRequestV1(
        policy=policy or _grouping_policy(),
        canonical_annotations=_canonical_annotations(),
        samples=samples,
        near_duplicate_scan_complete=True,
        near_duplicate_observations=observations,
    )


def _dataset(
    grouping_record: CanonicalRecordIdentity,
    *,
    sample_count: int,
    sources: tuple[ManifestReference, ...] = (_source(),),
    canonical_annotations: BlobIdentity | None = None,
    purposes: tuple[AssetPurpose, ...] = (
        AssetPurpose.TRAINING,
        AssetPurpose.VALIDATION,
        AssetPurpose.DEVELOPMENT_TEST,
        AssetPurpose.BLIND_FINAL_TEST,
        AssetPurpose.GAP_ANALYSIS,
    ),
) -> ManifestDocumentV1:
    return ManifestDocumentV1.create(
        DatasetManifestBody(
            dataset_id="synthetic-dataset",
            dataset_version=1,
            source_assets=sources,
            conversion=ManifestReference(
                manifest_kind=ManifestKind.ONTOLOGY_CONVERSION,
                manifest_digest=_digest("conversion"),
            ),
            canonical_annotations=canonical_annotations or _canonical_annotations(),
            grouping_record=grouping_record,
            sample_count=sample_count,
            annotation_count=sample_count,
            purposes=purposes,
        )
    )


def _split_policy(
    grouping_policy: CanonicalRecordIdentity,
    *,
    seed: int = 41,
    targets: tuple[tuple[DatasetPartition, int], ...] = (
        (DatasetPartition.TRAIN, 6_000),
        (DatasetPartition.VALIDATION, 1_500),
        (DatasetPartition.DEVELOPMENT_TEST, 1_000),
        (DatasetPartition.BLIND_FINAL_TEST, 1_000),
        (DatasetPartition.GAP_ANALYSIS, 500),
    ),
) -> SplitPolicyV1:
    return SplitPolicyV1(
        policy_id="synthetic-split-policy",
        policy_version=1,
        grouping_policy=grouping_policy,
        assignment_seed=seed,
        partition_targets=tuple(
            PartitionTarget(partition=partition, target_basis_points=weight)
            for partition, weight in targets
        ),
    )


@dataclass
class _SyntheticBlindCustodian:
    sealed: PartitionMembershipArtifact | None = None

    def seal_blind_final(self, membership: PartitionMembershipArtifact) -> CanonicalRecordIdentity:
        assert membership.partition is DatasetPartition.BLIND_FINAL_TEST
        self.sealed = membership
        return membership.artifact.identity


class _DishonestBlindCustodian:
    def seal_blind_final(self, membership: PartitionMembershipArtifact) -> CanonicalRecordIdentity:
        return CanonicalRecordIdentity(sha256=_digest("wrong"), byte_size=1)


def _connected_fixture() -> GroupingRequestV1:
    samples = (
        _sample(
            "sample-a",
            keys=((GroupKeyKind.SEQUENCE, "shared-sequence"),),
        ),
        _sample(
            "sample-b",
            keys=((GroupKeyKind.SEQUENCE, "shared-sequence"),),
        ),
        _sample(
            "sample-c",
            lineage=LineageAuthority.DERIVATIVE,
            parents=("sample-b",),
        ),
        _sample("sample-d", media="media-sample-c"),
        _sample("sample-e"),
        _sample("sample-f"),
    )
    observations = (
        NearDuplicateObservation(sample_ids=("sample-e", "sample-d"), similarity=0.95),
        NearDuplicateObservation(sample_ids=("sample-f", "sample-e"), similarity=0.89),
    )
    return _request(samples, observations=observations)


def test_grouping_uses_transitive_keys_derivatives_exact_and_near_duplicates() -> None:
    grouping = build_grouping(_connected_fixture())

    assert {group.sample_ids for group in grouping.eligible_groups} == {
        ("sample-f",),
        ("sample-a", "sample-b", "sample-c", "sample-d", "sample-e"),
    }
    assert grouping.quarantined_samples == ()
    assert grouping.eligible_sample_count == 6
    assert b'"exact_duplicate_group_count":1' in grouping.duplicate_report.payload
    assert b'"near_duplicate_match_count":1' in grouping.duplicate_report.payload


def test_missing_group_authority_quarantines_the_whole_connected_component() -> None:
    source = _source()
    policy = _grouping_policy(
        source,
        required=(GroupKeyKind.CAMERA, GroupKeyKind.SEQUENCE),
    )
    bad = _sample(
        "sample-a",
        keys=((GroupKeyKind.SEQUENCE, "shared"),),
    )
    connected = _sample(
        "sample-b",
        keys=(
            (GroupKeyKind.CAMERA, "camera-a"),
            (GroupKeyKind.SEQUENCE, "shared"),
        ),
    )
    eligible = _sample(
        "sample-c",
        keys=(
            (GroupKeyKind.CAMERA, "camera-b"),
            (GroupKeyKind.SEQUENCE, "isolated"),
        ),
    )
    grouping = build_grouping(_request((eligible, connected, bad), policy=policy))
    reasons = {item.sample_id: item.reasons for item in grouping.quarantined_samples}

    assert [group.sample_ids for group in grouping.eligible_groups] == [("sample-c",)]
    assert reasons["sample-a"] == (QuarantineReason.MISSING_REQUIRED_GROUP_KEY,)
    assert reasons["sample-b"] == (QuarantineReason.CONNECTED_TO_QUARANTINED_SAMPLE,)


def test_unknown_sources_lineage_missing_parents_and_cycles_are_quarantined() -> None:
    unknown_source = _source("unknown-source")
    samples = (
        _sample("sample-a", source=unknown_source),
        _sample("sample-b", lineage=LineageAuthority.UNKNOWN),
        _sample(
            "sample-c",
            lineage=LineageAuthority.DERIVATIVE,
            parents=("absent-parent",),
        ),
        _sample(
            "sample-d",
            lineage=LineageAuthority.DERIVATIVE,
            parents=("sample-e",),
        ),
        _sample(
            "sample-e",
            lineage=LineageAuthority.DERIVATIVE,
            parents=("sample-d",),
        ),
    )
    grouping = build_grouping(_request(samples))
    reasons = {item.sample_id: set(item.reasons) for item in grouping.quarantined_samples}

    assert grouping.eligible_groups == ()
    assert QuarantineReason.UNKNOWN_SOURCE_REQUIREMENT in reasons["sample-a"]
    assert QuarantineReason.UNPROVEN_LINEAGE in reasons["sample-b"]
    assert QuarantineReason.MISSING_DERIVATIVE_PARENT in reasons["sample-c"]
    assert QuarantineReason.CYCLIC_DERIVATIVE_LINEAGE in reasons["sample-d"]
    assert QuarantineReason.CYCLIC_DERIVATIVE_LINEAGE in reasons["sample-e"]


def test_missing_near_duplicate_endpoint_quarantines_present_sample() -> None:
    request = _request(
        (_sample("sample-a"),),
        observations=(
            NearDuplicateObservation(sample_ids=("sample-a", "sample-missing"), similarity=0.99),
        ),
    )

    grouping = build_grouping(request)

    assert grouping.eligible_groups == ()
    assert grouping.quarantined_samples[0].reasons == (
        QuarantineReason.MISSING_NEAR_DUPLICATE_ENDPOINT,
    )
    with pytest.raises(GroupingError, match="no dataset endpoint"):
        build_grouping(
            _request(
                (_sample("sample-a"),),
                observations=(
                    NearDuplicateObservation(sample_ids=("sample-x", "sample-y"), similarity=0.99),
                ),
            )
        )


def test_sensitive_group_keys_require_explicit_policy_permission() -> None:
    sample = _sample(
        "sample-a",
        keys=(
            (GroupKeyKind.SEQUENCE, "sequence-a"),
            (GroupKeyKind.PARTICIPANT, "pseudonymous-participant-a"),
        ),
    )

    denied = build_grouping(_request((sample,)))
    allowed = build_grouping(
        _request(
            (sample,),
            policy=_grouping_policy(permitted_sensitive=(GroupKeyKind.PARTICIPANT,)),
        )
    )

    assert denied.quarantined_samples[0].reasons == (
        QuarantineReason.SENSITIVE_GROUP_KEY_NOT_PERMITTED,
    )
    assert allowed.quarantined_samples == ()
    assert allowed.eligible_sample_count == 1


def test_grouping_artifacts_are_order_independent_and_repeatable() -> None:
    request = _connected_fixture()
    reversed_request = GroupingRequestV1(
        policy=request.policy,
        canonical_annotations=request.canonical_annotations,
        samples=tuple(reversed(request.samples)),
        near_duplicate_scan_complete=True,
        near_duplicate_observations=tuple(reversed(request.near_duplicate_observations)),
    )

    first = build_grouping(request)
    second = build_grouping(reversed_request)

    assert first.grouping_record == second.grouping_record
    assert first.duplicate_report == second.duplicate_report
    assert first.eligible_groups == second.eligible_groups


def _many_group_request(group_count: int = 12) -> GroupingRequestV1:
    samples = tuple(
        _sample(
            f"sample-{group_index:02d}-{member_index}",
            keys=((GroupKeyKind.SEQUENCE, f"sequence-{group_index:02d}"),),
        )
        for group_index in range(group_count)
        for member_index in range(1 + (group_index % 3))
    )
    return _request(samples)


def test_split_is_repeatable_keeps_groups_whole_and_hides_blind_membership() -> None:
    grouping = build_grouping(_many_group_request())
    dataset = _dataset(
        grouping.grouping_record.identity,
        sample_count=grouping.eligible_sample_count,
    )
    policy = _split_policy(grouping.policy_artifact.identity)
    first_custodian = _SyntheticBlindCustodian()
    second_custodian = _SyntheticBlindCustodian()

    first = generate_split(
        grouping=grouping,
        dataset=dataset,
        policy=policy,
        split_id="synthetic-split",
        split_version=1,
        access_role=SplitAccessRole.BLIND_FINAL_CUSTODIAN,
        blind_final_custodian=first_custodian,
    )
    second = generate_split(
        grouping=grouping,
        dataset=dataset,
        policy=policy,
        split_id="synthetic-split",
        split_version=1,
        access_role=SplitAccessRole.BLIND_FINAL_CUSTODIAN,
        blind_final_custodian=second_custodian,
    )

    assert first.manifest == second.manifest
    assert first.manifest.manifest_digest == second.manifest.manifest_digest
    assert first.visible_memberships == second.visible_memberships
    assert first_custodian.sealed == second_custodian.sealed
    assert all(
        membership.partition is not DatasetPartition.BLIND_FINAL_TEST
        for membership in first.visible_memberships
    )
    with pytest.raises(BlindFinalAccessError):
        first.membership_for(DatasetPartition.BLIND_FINAL_TEST)

    assert first_custodian.sealed is not None
    memberships = (*first.visible_memberships, first_custodian.sealed)
    sample_partitions: dict[str, DatasetPartition] = {}
    for membership in memberships:
        for sample_id in read_partition_sample_ids(membership):
            assert sample_id not in sample_partitions
            sample_partitions[sample_id] = membership.partition
    assert set(sample_partitions) == {sample.sample_id for sample in grouping.request.samples}
    for group in grouping.eligible_groups:
        assert len({sample_partitions[sample_id] for sample_id in group.sample_ids}) == 1
    assert b"label" not in first_custodian.sealed.artifact.payload.lower()


def test_property_many_seeds_never_split_a_connected_group() -> None:
    grouping = build_grouping(_many_group_request(group_count=24))
    dataset = _dataset(
        grouping.grouping_record.identity,
        sample_count=grouping.eligible_sample_count,
        purposes=(
            AssetPurpose.TRAINING,
            AssetPurpose.VALIDATION,
            AssetPurpose.DEVELOPMENT_TEST,
            AssetPurpose.GAP_ANALYSIS,
        ),
    )
    targets = (
        (DatasetPartition.TRAIN, 7_000),
        (DatasetPartition.VALIDATION, 1_500),
        (DatasetPartition.DEVELOPMENT_TEST, 1_000),
        (DatasetPartition.GAP_ANALYSIS, 500),
    )

    for seed in range(50):
        result = generate_split(
            grouping=grouping,
            dataset=dataset,
            policy=_split_policy(
                grouping.policy_artifact.identity,
                seed=seed,
                targets=targets,
            ),
            split_id=f"property-split-{seed}",
            split_version=1,
        )
        sample_partitions = {
            sample_id: membership.partition
            for membership in result.visible_memberships
            for sample_id in read_partition_sample_ids(membership)
        }
        assert len(sample_partitions) == grouping.eligible_sample_count
        for group in grouping.eligible_groups:
            assert len({sample_partitions[item] for item in group.sample_ids}) == 1


def test_blind_final_requires_a_custodian_that_confirms_exact_bytes() -> None:
    grouping = build_grouping(_many_group_request())
    dataset = _dataset(
        grouping.grouping_record.identity,
        sample_count=grouping.eligible_sample_count,
    )
    policy = _split_policy(grouping.policy_artifact.identity)

    with pytest.raises(BlindFinalAccessError, match="custodian role"):
        generate_split(
            grouping=grouping,
            dataset=dataset,
            policy=policy,
            split_id="developer-blind-access",
            split_version=1,
            blind_final_custodian=_SyntheticBlindCustodian(),
        )
    with pytest.raises(SplitGenerationError, match="separate custodian"):
        generate_split(
            grouping=grouping,
            dataset=dataset,
            policy=policy,
            split_id="missing-custodian",
            split_version=1,
            access_role=SplitAccessRole.BLIND_FINAL_CUSTODIAN,
        )
    with pytest.raises(SplitGenerationError, match="exact sealed membership"):
        generate_split(
            grouping=grouping,
            dataset=dataset,
            policy=policy,
            split_id="dishonest-custodian",
            split_version=1,
            access_role=SplitAccessRole.BLIND_FINAL_CUSTODIAN,
            blind_final_custodian=_DishonestBlindCustodian(),
        )
    unused_custodian = _SyntheticBlindCustodian()
    with pytest.raises(SplitGenerationError, match="split input is invalid"):
        generate_split(
            grouping=grouping,
            dataset=dataset,
            policy=policy,
            split_id="INVALID SPLIT ID",
            split_version=1,
            access_role=SplitAccessRole.BLIND_FINAL_CUSTODIAN,
            blind_final_custodian=unused_custodian,
        )
    assert unused_custodian.sealed is None


def test_split_rejects_wrong_dataset_grouping_count_source_and_purpose() -> None:
    grouping = build_grouping(_many_group_request())
    policy = _split_policy(
        grouping.policy_artifact.identity,
        targets=(
            (DatasetPartition.TRAIN, 8_000),
            (DatasetPartition.VALIDATION, 2_000),
        ),
    )

    bad_datasets = (
        _dataset(
            CanonicalRecordIdentity(sha256=_digest("wrong-grouping"), byte_size=5),
            sample_count=grouping.eligible_sample_count,
        ),
        _dataset(
            grouping.grouping_record.identity,
            sample_count=grouping.eligible_sample_count + 1,
        ),
        _dataset(
            grouping.grouping_record.identity,
            sample_count=grouping.eligible_sample_count,
            canonical_annotations=_canonical_annotations("wrong-canonical-annotations"),
        ),
        _dataset(
            grouping.grouping_record.identity,
            sample_count=grouping.eligible_sample_count,
            sources=(_source("other-source"),),
        ),
        _dataset(
            grouping.grouping_record.identity,
            sample_count=grouping.eligible_sample_count,
            purposes=(AssetPurpose.TRAINING,),
        ),
    )

    expected = (
        "grouping record",
        "sample count",
        "canonical-annotation artifact",
        "source assets",
        "dataset purposes",
    )
    for dataset, message in zip(bad_datasets, expected, strict=True):
        with pytest.raises(SplitGenerationError, match=message):
            generate_split(
                grouping=grouping,
                dataset=dataset,
                policy=policy,
                split_id="rejected-split",
                split_version=1,
            )


def test_split_requires_one_independent_group_per_partition() -> None:
    grouping = build_grouping(_connected_fixture())
    dataset = _dataset(
        grouping.grouping_record.identity,
        sample_count=grouping.eligible_sample_count,
    )

    with pytest.raises(SplitGenerationError, match="independent connected group"):
        generate_split(
            grouping=grouping,
            dataset=dataset,
            policy=_split_policy(grouping.policy_artifact.identity),
            split_id="too-few-groups",
            split_version=1,
            access_role=SplitAccessRole.BLIND_FINAL_CUSTODIAN,
            blind_final_custodian=_SyntheticBlindCustodian(),
        )


def test_split_policy_and_request_reject_coercion_or_incomplete_authority() -> None:
    with pytest.raises(ValidationError, match="explicitly true"):
        GroupingRequestV1.model_validate(
            {
                "policy": _grouping_policy().model_dump(mode="python"),
                "canonical_annotations": _canonical_annotations().model_dump(mode="python"),
                "samples": (_sample("sample-a").model_dump(mode="python"),),
                "near_duplicate_scan_complete": 1,
            }
        )
    with pytest.raises(ValidationError, match="10,000 basis points"):
        _split_policy(
            CanonicalRecordIdentity(sha256=_digest("policy"), byte_size=1),
            targets=(
                (DatasetPartition.TRAIN, 8_000),
                (DatasetPartition.VALIDATION, 1_999),
            ),
        )
    with pytest.raises(ValidationError, match="at least one parent"):
        _sample("sample-a", lineage=LineageAuthority.DERIVATIVE)
    with pytest.raises(ValidationError, match="explicit permission"):
        _grouping_policy(required=(GroupKeyKind.SEQUENCE, GroupKeyKind.PARTICIPANT))


def test_partition_reader_rejects_tampered_or_noncanonical_bytes() -> None:
    grouping = build_grouping(_many_group_request())
    dataset = _dataset(
        grouping.grouping_record.identity,
        sample_count=grouping.eligible_sample_count,
        purposes=(AssetPurpose.TRAINING, AssetPurpose.VALIDATION),
    )
    result = generate_split(
        grouping=grouping,
        dataset=dataset,
        policy=_split_policy(
            grouping.policy_artifact.identity,
            targets=(
                (DatasetPartition.TRAIN, 8_000),
                (DatasetPartition.VALIDATION, 2_000),
            ),
        ),
        split_id="reader-split",
        split_version=1,
    )
    membership = result.membership_for(DatasetPartition.TRAIN)
    with pytest.raises(ValueError, match="identity does not match"):
        CanonicalArtifact(
            payload=membership.artifact.payload + b" ",
            identity=membership.artifact.identity,
        )
    with pytest.raises(ValueError, match="immutable bytes"):
        CanonicalArtifact(
            payload=bytearray(membership.artifact.payload),  # type: ignore[arg-type]
            identity=membership.artifact.identity,
        )
    invalid_identity = membership.artifact.identity.model_copy(update={"sha256": "not-a-digest"})
    with pytest.raises(ValueError, match="identity is invalid"):
        CanonicalArtifact(
            payload=membership.artifact.payload,
            identity=invalid_identity,
        )

    first_line, remainder = membership.artifact.payload.split(b"\n", 1)
    noncanonical_payload = first_line + b" " + b"\n" + remainder
    noncanonical = PartitionMembershipArtifact(
        partition=membership.partition,
        artifact=CanonicalArtifact(
            payload=noncanonical_payload,
            identity=CanonicalRecordIdentity(
                sha256=hashlib.sha256(noncanonical_payload).hexdigest(),
                byte_size=len(noncanonical_payload),
            ),
        ),
    )
    with pytest.raises(SplitGenerationError, match="not canonical"):
        read_partition_sample_ids(noncanonical)

    coercible_version_payload = membership.artifact.payload.replace(
        b'"schema_version":1', b'"schema_version":true'
    )
    coercible_version = PartitionMembershipArtifact(
        partition=membership.partition,
        artifact=CanonicalArtifact(
            payload=coercible_version_payload,
            identity=CanonicalRecordIdentity(
                sha256=hashlib.sha256(coercible_version_payload).hexdigest(),
                byte_size=len(coercible_version_payload),
            ),
        ),
    )
    with pytest.raises(SplitGenerationError, match="record is invalid"):
        read_partition_sample_ids(coercible_version)


def test_grouping_boundary_has_no_framework_network_or_source_specific_adapter() -> None:
    source = Path(__file__).parents[2] / "src/warehouse_vpc/modeling/splits.py"
    content = source.read_text()
    forbidden = (
        "ultralytics",
        "torch",
        "requests",
        "httpx",
        "urllib",
        "socket",
        "addverb",
        "loco",
        "sh17",
    )

    assert all(
        f"import {name}" not in content and f"from {name}" not in content for name in forbidden
    )


def test_randomized_input_order_does_not_change_group_or_split_digest() -> None:
    request = _many_group_request()
    baseline_grouping = build_grouping(request)
    baseline_dataset = _dataset(
        baseline_grouping.grouping_record.identity,
        sample_count=baseline_grouping.eligible_sample_count,
        purposes=(AssetPurpose.TRAINING, AssetPurpose.VALIDATION),
    )
    policy = _split_policy(
        baseline_grouping.policy_artifact.identity,
        targets=(
            (DatasetPartition.TRAIN, 8_000),
            (DatasetPartition.VALIDATION, 2_000),
        ),
    )
    baseline_split = generate_split(
        grouping=baseline_grouping,
        dataset=baseline_dataset,
        policy=policy,
        split_id="stable-split",
        split_version=1,
    )

    shuffled = list(request.samples)
    random.Random(4006).shuffle(shuffled)
    reordered_grouping = build_grouping(_request(tuple(shuffled), policy=request.policy))
    reordered_split = generate_split(
        grouping=reordered_grouping,
        dataset=baseline_dataset,
        policy=policy,
        split_id="stable-split",
        split_version=1,
    )

    assert reordered_grouping.grouping_record == baseline_grouping.grouping_record
    assert reordered_split.manifest == baseline_split.manifest
    assert reordered_split.visible_memberships == baseline_split.visible_memberships
