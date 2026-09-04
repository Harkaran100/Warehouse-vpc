"""Deterministic connected-group and leakage-safe dataset splits for Phase 4."""

from __future__ import annotations

import hashlib
import hmac
from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from typing import Annotated, Literal, Protocol, cast

from pydantic import Field, Strict, StrictBool, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.manifests import (
    PARTITION_PURPOSES,
    BlobIdentity,
    CanonicalRecordIdentity,
    DatasetManifestBody,
    DatasetPartition,
    ManifestDocumentV1,
    ManifestKind,
    ManifestReference,
    SplitManifestBody,
    SplitPartitionRecord,
)

GROUPING_SCHEMA_VERSION = 1
SPLIT_POLICY_SCHEMA_VERSION = 1
MAX_GROUPING_SAMPLES = 250_000
MAX_NEAR_DUPLICATE_OBSERVATIONS = 1_000_000
MAX_SPLIT_ARTIFACT_BYTES = 512 * 1024 * 1024

type SplitToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]
type PositiveCount = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeCount = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type AssignmentSeed = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type BasisPoints = Annotated[int, Strict(), Field(ge=1, le=9_999)]
type SimilarityScore = Annotated[
    float,
    Strict(),
    Field(ge=0.0, le=1.0, allow_inf_nan=False),
]


class GroupKeyKind(StrEnum):
    ORIGINAL_MEDIA = "ORIGINAL_MEDIA"
    FACILITY_LAYOUT = "FACILITY_LAYOUT"
    CAMERA = "CAMERA"
    SEQUENCE = "SEQUENCE"
    CAPTURE_RUN = "CAPTURE_RUN"
    SOURCE_LOCATOR = "SOURCE_LOCATOR"
    PARTICIPANT = "PARTICIPANT"
    OBJECT_OR_LOAD = "OBJECT_OR_LOAD"
    STAGED_EVENT = "STAGED_EVENT"
    REPEATED_SCENE = "REPEATED_SCENE"
    SIMULATION_RUN = "SIMULATION_RUN"


_SENSITIVE_GROUP_KEY_KINDS = frozenset({GroupKeyKind.PARTICIPANT, GroupKeyKind.OBJECT_OR_LOAD})


class LineageAuthority(StrEnum):
    ORIGINAL = "ORIGINAL"
    DERIVATIVE = "DERIVATIVE"
    UNKNOWN = "UNKNOWN"


class SplitAccessRole(StrEnum):
    DEVELOPER = "DEVELOPER"
    BLIND_FINAL_CUSTODIAN = "BLIND_FINAL_CUSTODIAN"


class QuarantineReason(StrEnum):
    UNKNOWN_SOURCE_REQUIREMENT = "UNKNOWN_SOURCE_REQUIREMENT"
    MISSING_REQUIRED_GROUP_KEY = "MISSING_REQUIRED_GROUP_KEY"
    UNPROVEN_LINEAGE = "UNPROVEN_LINEAGE"
    MISSING_DERIVATIVE_PARENT = "MISSING_DERIVATIVE_PARENT"
    CYCLIC_DERIVATIVE_LINEAGE = "CYCLIC_DERIVATIVE_LINEAGE"
    MISSING_NEAR_DUPLICATE_ENDPOINT = "MISSING_NEAR_DUPLICATE_ENDPOINT"
    SENSITIVE_GROUP_KEY_NOT_PERMITTED = "SENSITIVE_GROUP_KEY_NOT_PERMITTED"
    CONNECTED_TO_QUARANTINED_SAMPLE = "CONNECTED_TO_QUARANTINED_SAMPLE"


class GroupingError(ValueError):
    """Grouping evidence cannot safely produce a split candidate."""


class SplitGenerationError(ValueError):
    """A leakage-safe split cannot be generated from the supplied records."""


class BlindFinalAccessError(PermissionError):
    """Blind-final membership is unavailable through the developer interface."""


class GroupingKey(ContractModel):
    kind: GroupKeyKind
    value_sha256: Sha256Digest


class DatasetGroupingSample(ContractModel):
    sample_id: SplitToken
    source_asset: ManifestReference
    source_media_sha256: Sha256Digest
    grouping_keys: tuple[GroupingKey, ...] = Field(min_length=1, max_length=32)
    lineage_authority: LineageAuthority
    derivative_parent_ids: tuple[SplitToken, ...] = Field(default=(), max_length=32)

    @field_validator("source_asset", mode="before")
    @classmethod
    def _revalidate_source_asset(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("grouping_keys", mode="before")
    @classmethod
    def _revalidate_grouping_keys(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("grouping_keys")
    @classmethod
    def _sort_grouping_keys(cls, values: tuple[GroupingKey, ...]) -> tuple[GroupingKey, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.kind.value, item.value_sha256)))
        identities = {(item.kind, item.value_sha256) for item in ordered}
        if len(identities) != len(ordered):
            raise ValueError("grouping keys must be unique within a sample")
        return ordered

    @field_validator("derivative_parent_ids")
    @classmethod
    def _sort_parent_ids(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        ordered = tuple(sorted(values))
        if len(set(ordered)) != len(ordered):
            raise ValueError("derivative parent identities must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_lineage_and_source(self) -> DatasetGroupingSample:
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("grouping samples require a source-asset reference")
        if self.sample_id in self.derivative_parent_ids:
            raise ValueError("a grouping sample cannot be its own derivative parent")
        if self.lineage_authority is LineageAuthority.DERIVATIVE:
            if not self.derivative_parent_ids:
                raise ValueError("a derivative sample requires at least one parent")
        elif self.derivative_parent_ids:
            raise ValueError("only derivative samples can declare parent identities")
        return self


class SourceGroupingRequirement(ContractModel):
    source_asset: ManifestReference
    required_key_kinds: tuple[GroupKeyKind, ...] = Field(min_length=1, max_length=11)

    @field_validator("source_asset", mode="before")
    @classmethod
    def _revalidate_source_asset(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("required_key_kinds")
    @classmethod
    def _sort_required_kinds(cls, values: tuple[GroupKeyKind, ...]) -> tuple[GroupKeyKind, ...]:
        if len(set(values)) != len(values):
            raise ValueError("required grouping-key kinds must be unique")
        return tuple(sorted(values, key=lambda item: item.value))

    @model_validator(mode="after")
    def _validate_source(self) -> SourceGroupingRequirement:
        if self.source_asset.manifest_kind is not ManifestKind.SOURCE_ASSET:
            raise ValueError("grouping requirements require a source-asset reference")
        return self


class GroupingPolicyV1(ContractModel):
    schema_version: Literal[1] = 1
    policy_id: SplitToken
    policy_version: PositiveCount
    source_requirements: tuple[SourceGroupingRequirement, ...] = Field(min_length=1, max_length=128)
    permitted_sensitive_key_kinds: tuple[GroupKeyKind, ...] = Field(default=(), max_length=2)
    near_duplicate_detector_id: SplitToken
    near_duplicate_detector_version: PositiveCount
    near_duplicate_detector_sha256: Sha256Digest
    near_duplicate_similarity_threshold: SimilarityScore

    @field_validator(
        "schema_version", "policy_version", "near_duplicate_detector_version", mode="before"
    )
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("grouping policy versions must be exact integers")
        return value

    @field_validator("source_requirements", mode="before")
    @classmethod
    def _revalidate_requirements(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("source_requirements")
    @classmethod
    def _sort_requirements(
        cls, values: tuple[SourceGroupingRequirement, ...]
    ) -> tuple[SourceGroupingRequirement, ...]:
        ordered = tuple(
            sorted(
                values,
                key=lambda item: (
                    item.source_asset.manifest_kind.value,
                    item.source_asset.manifest_digest,
                ),
            )
        )
        identities = {
            (item.source_asset.manifest_kind, item.source_asset.manifest_digest) for item in ordered
        }
        if len(identities) != len(ordered):
            raise ValueError("source grouping requirements must be unique")
        return ordered

    @field_validator("permitted_sensitive_key_kinds")
    @classmethod
    def _sort_sensitive_kinds(cls, values: tuple[GroupKeyKind, ...]) -> tuple[GroupKeyKind, ...]:
        if len(set(values)) != len(values):
            raise ValueError("permitted sensitive grouping-key kinds must be unique")
        if not set(values).issubset(_SENSITIVE_GROUP_KEY_KINDS):
            raise ValueError("only participant/object keys use the sensitive-key permission")
        return tuple(sorted(values, key=lambda item: item.value))

    @model_validator(mode="after")
    def _validate_threshold(self) -> GroupingPolicyV1:
        if self.near_duplicate_similarity_threshold <= 0.0:
            raise ValueError("near-duplicate similarity threshold must be positive")
        required_sensitive = {
            kind
            for requirement in self.source_requirements
            for kind in requirement.required_key_kinds
            if kind in _SENSITIVE_GROUP_KEY_KINDS
        }
        if not required_sensitive.issubset(self.permitted_sensitive_key_kinds):
            raise ValueError("required participant/object grouping keys need explicit permission")
        return self


class NearDuplicateObservation(ContractModel):
    sample_ids: tuple[SplitToken, SplitToken]
    similarity: SimilarityScore

    @field_validator("sample_ids")
    @classmethod
    def _sort_sample_ids(cls, values: tuple[str, str]) -> tuple[str, str]:
        if values[0] == values[1]:
            raise ValueError("near-duplicate observations require two different samples")
        return cast(tuple[str, str], tuple(sorted(values)))


class GroupingRequestV1(ContractModel):
    schema_version: Literal[1] = 1
    policy: GroupingPolicyV1
    canonical_annotations: BlobIdentity
    samples: tuple[DatasetGroupingSample, ...] = Field(
        min_length=1, max_length=MAX_GROUPING_SAMPLES
    )
    near_duplicate_scan_complete: Literal[True]
    near_duplicate_observations: tuple[NearDuplicateObservation, ...] = Field(
        default=(), max_length=MAX_NEAR_DUPLICATE_OBSERVATIONS
    )

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("grouping request version must be an exact integer")
        return value

    @field_validator("near_duplicate_scan_complete", mode="before")
    @classmethod
    def _require_complete_scan(cls, value: object) -> object:
        if type(value) is not bool or value is not True:
            raise ValueError("near-duplicate scan completion must be explicitly true")
        return value

    @field_validator("policy", "canonical_annotations", mode="before")
    @classmethod
    def _revalidate_policy(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("samples", "near_duplicate_observations", mode="before")
    @classmethod
    def _revalidate_collections(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("samples")
    @classmethod
    def _sort_samples(
        cls, values: tuple[DatasetGroupingSample, ...]
    ) -> tuple[DatasetGroupingSample, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.sample_id))
        if len({item.sample_id for item in ordered}) != len(ordered):
            raise ValueError("grouping sample identities must be unique")
        return ordered

    @field_validator("near_duplicate_observations")
    @classmethod
    def _sort_near_duplicates(
        cls, values: tuple[NearDuplicateObservation, ...]
    ) -> tuple[NearDuplicateObservation, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.sample_ids))
        if len({item.sample_ids for item in ordered}) != len(ordered):
            raise ValueError("near-duplicate sample pairs must be unique")
        return ordered


class PartitionTarget(ContractModel):
    partition: DatasetPartition
    target_basis_points: BasisPoints


class SplitPolicyV1(ContractModel):
    schema_version: Literal[1] = 1
    policy_id: SplitToken
    policy_version: PositiveCount
    grouping_policy: CanonicalRecordIdentity
    assignment_seed: AssignmentSeed
    partition_targets: tuple[PartitionTarget, ...] = Field(min_length=2, max_length=5)

    @field_validator("schema_version", "policy_version", mode="before")
    @classmethod
    def _require_exact_integer(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("split policy versions must be exact integers")
        return value

    @field_validator("grouping_policy", mode="before")
    @classmethod
    def _revalidate_grouping_policy(cls, value: object) -> object:
        if isinstance(value, ContractModel):
            return value.model_dump(mode="python")
        return value

    @field_validator("partition_targets", mode="before")
    @classmethod
    def _revalidate_targets(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("partition_targets")
    @classmethod
    def _sort_targets(cls, values: tuple[PartitionTarget, ...]) -> tuple[PartitionTarget, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.partition.value))
        if len({item.partition for item in ordered}) != len(ordered):
            raise ValueError("split partition targets must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_targets(self) -> SplitPolicyV1:
        if sum(item.target_basis_points for item in self.partition_targets) != 10_000:
            raise ValueError("split partition targets must total 10,000 basis points")
        if not any(item.partition is DatasetPartition.TRAIN for item in self.partition_targets):
            raise ValueError("a model-development split requires a training partition")
        return self


class _SplitIdentity(ContractModel):
    split_id: SplitToken
    split_version: PositiveCount

    @field_validator("split_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("split version must be an exact integer")
        return value


class GroupingRecordHeaderV1(ContractModel):
    record_type: Literal["grouping-header"] = "grouping-header"
    schema_version: Literal[1] = 1
    policy: CanonicalRecordIdentity
    canonical_annotations: BlobIdentity
    sample_count: PositiveCount
    connected_group_count: PositiveCount
    eligible_sample_count: NonNegativeCount
    eligible_group_count: NonNegativeCount
    quarantined_sample_count: NonNegativeCount

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("grouping record version must be an exact integer")
        return value


class GroupingMembershipRowV1(ContractModel):
    record_type: Literal["grouping-membership"] = "grouping-membership"
    sample_id: SplitToken
    source_asset: ManifestReference
    source_media_sha256: Sha256Digest
    grouping_keys: tuple[GroupingKey, ...]
    lineage_authority: LineageAuthority
    derivative_parent_ids: tuple[SplitToken, ...]
    connected_group_sha256: Sha256Digest
    quarantine_reasons: tuple[QuarantineReason, ...]

    @field_validator("quarantine_reasons")
    @classmethod
    def _sort_reasons(cls, values: tuple[QuarantineReason, ...]) -> tuple[QuarantineReason, ...]:
        if len(set(values)) != len(values):
            raise ValueError("quarantine reasons must be unique")
        return tuple(sorted(values, key=lambda item: item.value))


class DuplicateReportHeaderV1(ContractModel):
    record_type: Literal["duplicate-header"] = "duplicate-header"
    schema_version: Literal[1] = 1
    policy: CanonicalRecordIdentity
    grouping_record: CanonicalRecordIdentity
    canonical_annotations: BlobIdentity
    sample_count: PositiveCount
    near_duplicate_scan_complete: Literal[True] = True
    exact_duplicate_group_count: NonNegativeCount
    exact_duplicate_sample_count: NonNegativeCount
    near_duplicate_observation_count: NonNegativeCount
    near_duplicate_match_count: NonNegativeCount

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("duplicate report version must be an exact integer")
        return value


class ExactDuplicateMembershipRowV1(ContractModel):
    record_type: Literal["exact-duplicate-membership"] = "exact-duplicate-membership"
    source_media_sha256: Sha256Digest
    exact_duplicate_group_sha256: Sha256Digest
    sample_id: SplitToken


class NearDuplicateReportRowV1(ContractModel):
    record_type: Literal["near-duplicate-observation"] = "near-duplicate-observation"
    sample_ids: tuple[SplitToken, SplitToken]
    similarity: SimilarityScore
    connected: StrictBool


class PartitionMembershipHeaderV1(ContractModel):
    record_type: Literal["partition-membership-header"] = "partition-membership-header"
    schema_version: Literal[1] = 1
    dataset: ManifestReference
    grouping_record: CanonicalRecordIdentity
    split_policy: CanonicalRecordIdentity
    partition: DatasetPartition
    sample_count: PositiveCount
    group_count: PositiveCount

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("partition membership version must be an exact integer")
        return value

    @model_validator(mode="after")
    def _validate_dataset_reference(self) -> PartitionMembershipHeaderV1:
        if self.dataset.manifest_kind is not ManifestKind.DATASET:
            raise ValueError("partition membership requires a dataset reference")
        return self


class PartitionMembershipRowV1(ContractModel):
    record_type: Literal["partition-membership"] = "partition-membership"
    partition: DatasetPartition
    connected_group_sha256: Sha256Digest
    sample_id: SplitToken


@dataclass(frozen=True, slots=True)
class CanonicalArtifact:
    payload: bytes
    identity: CanonicalRecordIdentity

    def __post_init__(self) -> None:
        if type(self.payload) is not bytes:
            raise ValueError("canonical split artifact payload must be immutable bytes")
        try:
            validated_identity = CanonicalRecordIdentity.model_validate(
                self.identity.model_dump(mode="python")
            )
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("canonical split artifact identity is invalid") from error
        object.__setattr__(self, "identity", validated_identity)
        if not self.payload or len(self.payload) > MAX_SPLIT_ARTIFACT_BYTES:
            raise ValueError("canonical split artifact has an invalid byte size")
        digest = hashlib.sha256(self.payload).hexdigest()
        if self.identity.byte_size != len(self.payload) or not hmac.compare_digest(
            self.identity.sha256, digest
        ):
            raise ValueError("canonical split artifact identity does not match its bytes")


@dataclass(frozen=True, slots=True)
class ConnectedGroup:
    group_sha256: str
    sample_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class QuarantinedSample:
    sample_id: str
    reasons: tuple[QuarantineReason, ...]


@dataclass(frozen=True, slots=True)
class GroupingResult:
    request: GroupingRequestV1
    policy_artifact: CanonicalArtifact
    grouping_record: CanonicalArtifact
    duplicate_report: CanonicalArtifact
    eligible_groups: tuple[ConnectedGroup, ...]
    quarantined_samples: tuple[QuarantinedSample, ...]

    @property
    def eligible_sample_count(self) -> int:
        return sum(len(group.sample_ids) for group in self.eligible_groups)

    @property
    def eligible_source_assets(self) -> frozenset[ManifestReference]:
        eligible = {sample_id for group in self.eligible_groups for sample_id in group.sample_ids}
        return frozenset(
            sample.source_asset for sample in self.request.samples if sample.sample_id in eligible
        )


@dataclass(frozen=True, slots=True)
class PartitionMembershipArtifact:
    partition: DatasetPartition
    artifact: CanonicalArtifact

    def __post_init__(self) -> None:
        if not isinstance(self.partition, DatasetPartition):
            raise TypeError("partition membership requires a partition enum")
        if not isinstance(self.artifact, CanonicalArtifact):
            raise TypeError("partition membership requires a canonical artifact")


class BlindFinalCustodian(Protocol):
    """Separate sink that retains blind-final member identifiers outside developer output."""

    def seal_blind_final(
        self, membership: PartitionMembershipArtifact
    ) -> CanonicalRecordIdentity: ...


@dataclass(frozen=True, slots=True)
class SplitGenerationResult:
    manifest: ManifestDocumentV1
    policy_artifact: CanonicalArtifact
    visible_memberships: tuple[PartitionMembershipArtifact, ...]

    def membership_for(self, partition: DatasetPartition) -> PartitionMembershipArtifact:
        if partition is DatasetPartition.BLIND_FINAL_TEST:
            raise BlindFinalAccessError(
                "blind-final membership is available only through its custodian interface"
            )
        for membership in self.visible_memberships:
            if membership.partition is partition:
                return membership
        raise SplitGenerationError("the requested partition is absent from this split")


class _UnionFind:
    def __init__(self, identities: Iterable[str]) -> None:
        self._parent = {identity: identity for identity in identities}

    def find(self, identity: str) -> str:
        root = identity
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[identity] != identity:
            parent = self._parent[identity]
            self._parent[identity] = root
            identity = parent
        return root

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        low, high = sorted((left_root, right_root))
        self._parent[high] = low


def _artifact_from_records(records: Iterable[ContractModel]) -> CanonicalArtifact:
    payload = bytearray()
    for record in records:
        validated = type(record).model_validate(record.model_dump(mode="python"))
        line = canonical_bytes(cast(JsonValue, validated.model_dump(mode="json"))) + b"\n"
        if len(payload) + len(line) > MAX_SPLIT_ARTIFACT_BYTES:
            raise ValueError("canonical split artifact exceeds its byte limit")
        payload.extend(line)
    immutable = bytes(payload)
    identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(immutable).hexdigest(),
        byte_size=len(immutable),
    )
    return CanonicalArtifact(payload=immutable, identity=identity)


def _member_digest(prefix: str, identities: Iterable[str]) -> str:
    digest = hashlib.sha256()
    digest.update(prefix.encode("ascii"))
    digest.update(b"\x00")
    for identity in sorted(identities):
        encoded = identity.encode("ascii")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def _seeded_digest(seed: int, *identities: str) -> str:
    digest = hashlib.sha256()
    digest.update(str(seed).encode("ascii"))
    for identity in identities:
        digest.update(b"\x00")
        digest.update(identity.encode("ascii"))
    return digest.hexdigest()


def _source_key(reference: ManifestReference) -> tuple[ManifestKind, str]:
    return reference.manifest_kind, reference.manifest_digest


def _derivative_cycle_dependents(
    samples: dict[str, DatasetGroupingSample],
) -> frozenset[str]:
    indegree = {sample_id: 0 for sample_id in samples}
    children: dict[str, set[str]] = defaultdict(set)
    for sample in samples.values():
        if sample.lineage_authority is not LineageAuthority.DERIVATIVE:
            continue
        for parent_id in sample.derivative_parent_ids:
            if parent_id not in samples:
                continue
            indegree[sample.sample_id] += 1
            children[parent_id].add(sample.sample_id)
    ready = deque(sorted(sample_id for sample_id, degree in indegree.items() if degree == 0))
    processed: set[str] = set()
    while ready:
        sample_id = ready.popleft()
        processed.add(sample_id)
        for child_id in sorted(children[sample_id]):
            indegree[child_id] -= 1
            if indegree[child_id] == 0:
                ready.append(child_id)
    return frozenset(sample_id for sample_id in samples if sample_id not in processed)


def build_grouping(request: GroupingRequestV1) -> GroupingResult:
    """Build transitive leakage groups and quarantine incomplete authority."""

    try:
        safe_request = GroupingRequestV1.model_validate(request.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise GroupingError("grouping request is invalid") from error
    policy_artifact = _artifact_from_records((safe_request.policy,))
    samples = {sample.sample_id: sample for sample in safe_request.samples}
    union = _UnionFind(samples)
    reasons: dict[str, set[QuarantineReason]] = {sample_id: set() for sample_id in samples}
    requirements = {
        _source_key(requirement.source_asset): requirement
        for requirement in safe_request.policy.source_requirements
    }

    shared_keys: dict[tuple[GroupKeyKind, str], str] = {}
    media_digests: dict[str, list[str]] = defaultdict(list)
    for sample in safe_request.samples:
        requirement = requirements.get(_source_key(sample.source_asset))
        if requirement is None:
            reasons[sample.sample_id].add(QuarantineReason.UNKNOWN_SOURCE_REQUIREMENT)
        else:
            present_kinds = {key.kind for key in sample.grouping_keys}
            if not set(requirement.required_key_kinds).issubset(present_kinds):
                reasons[sample.sample_id].add(QuarantineReason.MISSING_REQUIRED_GROUP_KEY)
        if sample.lineage_authority is LineageAuthority.UNKNOWN:
            reasons[sample.sample_id].add(QuarantineReason.UNPROVEN_LINEAGE)
        for key in sample.grouping_keys:
            if (
                key.kind in _SENSITIVE_GROUP_KEY_KINDS
                and key.kind not in safe_request.policy.permitted_sensitive_key_kinds
            ):
                reasons[sample.sample_id].add(QuarantineReason.SENSITIVE_GROUP_KEY_NOT_PERMITTED)
            key_identity = (key.kind, key.value_sha256)
            prior = shared_keys.setdefault(key_identity, sample.sample_id)
            union.union(prior, sample.sample_id)
        media_digests[sample.source_media_sha256].append(sample.sample_id)

    for members in media_digests.values():
        for member in members[1:]:
            union.union(members[0], member)

    for sample in safe_request.samples:
        for parent_id in sample.derivative_parent_ids:
            if parent_id not in samples:
                reasons[sample.sample_id].add(QuarantineReason.MISSING_DERIVATIVE_PARENT)
                continue
            union.union(sample.sample_id, parent_id)

    threshold = safe_request.policy.near_duplicate_similarity_threshold
    near_rows: list[NearDuplicateReportRowV1] = []
    for observation in safe_request.near_duplicate_observations:
        left, right = observation.sample_ids
        missing = [sample_id for sample_id in observation.sample_ids if sample_id not in samples]
        if len(missing) == 2:
            raise GroupingError("near-duplicate observation has no dataset endpoint")
        if missing:
            present = right if left in missing else left
            reasons[present].add(QuarantineReason.MISSING_NEAR_DUPLICATE_ENDPOINT)
        connected = not missing and observation.similarity >= threshold
        if connected:
            union.union(left, right)
        near_rows.append(
            NearDuplicateReportRowV1(
                sample_ids=observation.sample_ids,
                similarity=observation.similarity,
                connected=connected,
            )
        )

    for sample_id in _derivative_cycle_dependents(samples):
        reasons[sample_id].add(QuarantineReason.CYCLIC_DERIVATIVE_LINEAGE)

    components: dict[str, list[str]] = defaultdict(list)
    for sample_id in samples:
        components[union.find(sample_id)].append(sample_id)

    membership_rows: list[GroupingMembershipRowV1] = []
    eligible_groups: list[ConnectedGroup] = []
    quarantined_samples: list[QuarantinedSample] = []
    for component_members in sorted(tuple(sorted(value)) for value in components.values()):
        group_sha256 = _member_digest("connected-group-v1", component_members)
        component_has_quarantine = any(reasons[sample_id] for sample_id in component_members)
        if not component_has_quarantine:
            eligible_groups.append(
                ConnectedGroup(group_sha256=group_sha256, sample_ids=component_members)
            )
        for sample_id in component_members:
            sample_reasons = set(reasons[sample_id])
            if component_has_quarantine and not sample_reasons:
                sample_reasons.add(QuarantineReason.CONNECTED_TO_QUARANTINED_SAMPLE)
            ordered_reasons = tuple(sorted(sample_reasons, key=lambda item: item.value))
            if ordered_reasons:
                quarantined_samples.append(
                    QuarantinedSample(sample_id=sample_id, reasons=ordered_reasons)
                )
            sample = samples[sample_id]
            membership_rows.append(
                GroupingMembershipRowV1(
                    sample_id=sample.sample_id,
                    source_asset=sample.source_asset,
                    source_media_sha256=sample.source_media_sha256,
                    grouping_keys=sample.grouping_keys,
                    lineage_authority=sample.lineage_authority,
                    derivative_parent_ids=sample.derivative_parent_ids,
                    connected_group_sha256=group_sha256,
                    quarantine_reasons=ordered_reasons,
                )
            )

    eligible_groups.sort(key=lambda item: item.group_sha256)
    quarantined_samples.sort(key=lambda item: item.sample_id)
    membership_rows.sort(key=lambda item: item.sample_id)
    grouping_header = GroupingRecordHeaderV1(
        policy=policy_artifact.identity,
        canonical_annotations=safe_request.canonical_annotations,
        sample_count=len(samples),
        connected_group_count=len(components),
        eligible_sample_count=sum(len(group.sample_ids) for group in eligible_groups),
        eligible_group_count=len(eligible_groups),
        quarantined_sample_count=len(quarantined_samples),
    )
    grouping_record = _artifact_from_records((grouping_header, *membership_rows))

    exact_rows: list[ExactDuplicateMembershipRowV1] = []
    exact_group_count = 0
    for media_sha256, member_list in sorted(media_digests.items()):
        if len(member_list) < 2:
            continue
        exact_group_count += 1
        group_sha256 = _member_digest("exact-duplicate-v1", member_list)
        exact_rows.extend(
            ExactDuplicateMembershipRowV1(
                source_media_sha256=media_sha256,
                exact_duplicate_group_sha256=group_sha256,
                sample_id=sample_id,
            )
            for sample_id in sorted(member_list)
        )
    duplicate_header = DuplicateReportHeaderV1(
        policy=policy_artifact.identity,
        grouping_record=grouping_record.identity,
        canonical_annotations=safe_request.canonical_annotations,
        sample_count=len(samples),
        exact_duplicate_group_count=exact_group_count,
        exact_duplicate_sample_count=len(exact_rows),
        near_duplicate_observation_count=len(near_rows),
        near_duplicate_match_count=sum(row.connected for row in near_rows),
    )
    duplicate_report = _artifact_from_records((duplicate_header, *exact_rows, *near_rows))
    return GroupingResult(
        request=safe_request,
        policy_artifact=policy_artifact,
        grouping_record=grouping_record,
        duplicate_report=duplicate_report,
        eligible_groups=tuple(eligible_groups),
        quarantined_samples=tuple(quarantined_samples),
    )


def _assign_groups(
    groups: tuple[ConnectedGroup, ...],
    policy: SplitPolicyV1,
) -> dict[DatasetPartition, list[ConnectedGroup]]:
    targets = tuple(policy.partition_targets)
    if len(groups) < len(targets):
        raise SplitGenerationError(
            "each requested partition requires at least one independent connected group"
        )
    ordered_groups = sorted(
        groups,
        key=lambda item: (
            -len(item.sample_ids),
            _seeded_digest(policy.assignment_seed, item.group_sha256),
        ),
    )
    assignments: dict[DatasetPartition, list[ConnectedGroup]] = {
        target.partition: [] for target in targets
    }
    sample_counts = {target.partition: 0 for target in targets}
    initial_targets = sorted(
        targets,
        key=lambda item: (-item.target_basis_points, item.partition.value),
    )
    for group, target in zip(ordered_groups[: len(targets)], initial_targets, strict=True):
        assignments[target.partition].append(group)
        sample_counts[target.partition] += len(group.sample_ids)
    for group in ordered_groups[len(targets) :]:
        selected = min(
            targets,
            key=lambda target: (
                Fraction(sample_counts[target.partition], target.target_basis_points),
                _seeded_digest(
                    policy.assignment_seed,
                    group.group_sha256,
                    target.partition.value,
                ),
            ),
        )
        assignments[selected.partition].append(group)
        sample_counts[selected.partition] += len(group.sample_ids)
    return assignments


def _membership_artifact(
    *,
    dataset: ManifestReference,
    grouping_record: CanonicalRecordIdentity,
    split_policy: CanonicalRecordIdentity,
    partition: DatasetPartition,
    groups: list[ConnectedGroup],
) -> PartitionMembershipArtifact:
    rows = tuple(
        sorted(
            (
                PartitionMembershipRowV1(
                    partition=partition,
                    connected_group_sha256=group.group_sha256,
                    sample_id=sample_id,
                )
                for group in groups
                for sample_id in group.sample_ids
            ),
            key=lambda item: (item.connected_group_sha256, item.sample_id),
        )
    )
    header = PartitionMembershipHeaderV1(
        dataset=dataset,
        grouping_record=grouping_record,
        split_policy=split_policy,
        partition=partition,
        sample_count=len(rows),
        group_count=len(groups),
    )
    return PartitionMembershipArtifact(
        partition=partition,
        artifact=_artifact_from_records((header, *rows)),
    )


def generate_split(
    *,
    grouping: GroupingResult,
    dataset: ManifestDocumentV1,
    policy: SplitPolicyV1,
    split_id: str,
    split_version: int,
    access_role: SplitAccessRole = SplitAccessRole.DEVELOPER,
    blind_final_custodian: BlindFinalCustodian | None = None,
) -> SplitGenerationResult:
    """Assign whole connected groups and keep blind-final IDs out of developer output."""

    try:
        safe_grouping = build_grouping(grouping.request)
        safe_dataset = ManifestDocumentV1.model_validate(dataset.model_dump(mode="python"))
        safe_policy = SplitPolicyV1.model_validate(policy.model_dump(mode="python"))
        safe_identity = _SplitIdentity(
            split_id=split_id,
            split_version=split_version,
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise SplitGenerationError("split input is invalid") from error
    if (
        safe_grouping.grouping_record.identity != grouping.grouping_record.identity
        or safe_grouping.duplicate_report.identity != grouping.duplicate_report.identity
        or safe_grouping.policy_artifact.identity != grouping.policy_artifact.identity
    ):
        raise SplitGenerationError("grouping result does not match its deterministic request")
    if safe_policy.grouping_policy != safe_grouping.policy_artifact.identity:
        raise SplitGenerationError("split policy does not bind the exact grouping policy")
    body = safe_dataset.body
    if not isinstance(body, DatasetManifestBody):
        raise SplitGenerationError("split generation requires a dataset manifest")
    if body.grouping_record != safe_grouping.grouping_record.identity:
        raise SplitGenerationError("dataset does not bind the exact grouping record")
    if body.canonical_annotations != safe_grouping.request.canonical_annotations:
        raise SplitGenerationError(
            "dataset does not bind the grouped canonical-annotation artifact"
        )
    if body.sample_count != safe_grouping.eligible_sample_count:
        raise SplitGenerationError("dataset sample count does not match eligible grouping samples")
    if not safe_grouping.eligible_source_assets.issubset(body.source_assets):
        raise SplitGenerationError("dataset source assets omit an eligible grouping source")
    required_purposes = {
        PARTITION_PURPOSES[target.partition] for target in safe_policy.partition_targets
    }
    if not required_purposes.issubset(body.purposes):
        raise SplitGenerationError("split requests a partition outside dataset purposes")
    has_blind_final = any(
        target.partition is DatasetPartition.BLIND_FINAL_TEST
        for target in safe_policy.partition_targets
    )
    if has_blind_final and access_role is not SplitAccessRole.BLIND_FINAL_CUSTODIAN:
        raise BlindFinalAccessError(
            "only the blind-final custodian role may generate a blind partition"
        )
    policy_artifact = _artifact_from_records((safe_policy,))
    assignments = _assign_groups(safe_grouping.eligible_groups, safe_policy)

    memberships: list[PartitionMembershipArtifact] = []
    partition_records: list[SplitPartitionRecord] = []
    for target in safe_policy.partition_targets:
        groups = assignments[target.partition]
        membership = _membership_artifact(
            dataset=safe_dataset.reference,
            grouping_record=safe_grouping.grouping_record.identity,
            split_policy=policy_artifact.identity,
            partition=target.partition,
            groups=groups,
        )
        memberships.append(membership)
        partition_records.append(
            SplitPartitionRecord(
                partition=target.partition,
                membership=membership.artifact.identity,
                sample_count=sum(len(group.sample_ids) for group in groups),
                group_count=len(groups),
            )
        )
    split_body = SplitManifestBody(
        split_id=safe_identity.split_id,
        split_version=safe_identity.split_version,
        dataset=safe_dataset.reference,
        policy=policy_artifact.identity,
        duplicate_report=safe_grouping.duplicate_report.identity,
        assignment_seed=safe_policy.assignment_seed,
        partitions=tuple(partition_records),
    )
    split_manifest = ManifestDocumentV1.create(split_body)
    blind_membership = next(
        (item for item in memberships if item.partition is DatasetPartition.BLIND_FINAL_TEST),
        None,
    )
    if blind_membership is not None:
        if blind_final_custodian is None:
            raise SplitGenerationError("a blind-final partition requires a separate custodian sink")
        try:
            sealed_identity = blind_final_custodian.seal_blind_final(blind_membership)
            safe_sealed_identity = CanonicalRecordIdentity.model_validate(
                sealed_identity.model_dump(mode="python")
            )
        except Exception as error:
            raise SplitGenerationError(
                "blind-final custodian could not seal the membership"
            ) from error
        if safe_sealed_identity != blind_membership.artifact.identity:
            raise SplitGenerationError(
                "blind-final custodian did not confirm the exact sealed membership"
            )
    visible = tuple(
        item for item in memberships if item.partition is not DatasetPartition.BLIND_FINAL_TEST
    )
    return SplitGenerationResult(
        manifest=split_manifest,
        policy_artifact=policy_artifact,
        visible_memberships=tuple(sorted(visible, key=lambda item: item.partition.value)),
    )


def read_partition_sample_ids(
    membership: PartitionMembershipArtifact,
) -> tuple[str, ...]:
    """Validate and read one membership artifact already available to the caller."""

    payload = membership.artifact.payload
    if not payload.endswith(b"\n"):
        raise SplitGenerationError("partition membership must be newline terminated")
    encoded_lines = payload[:-1].split(b"\n")
    if len(encoded_lines) < 2:
        raise SplitGenerationError("partition membership requires a header and members")
    try:
        header_value = parse_json_strict(encoded_lines[0])
        header = PartitionMembershipHeaderV1.model_validate(header_value)
        rows = tuple(
            PartitionMembershipRowV1.model_validate(parse_json_strict(line))
            for line in encoded_lines[1:]
        )
    except (TypeError, ValueError) as error:
        raise SplitGenerationError("partition membership record is invalid") from error
    records: tuple[ContractModel, ...] = (header, *rows)
    for raw_line, record in zip(encoded_lines, records, strict=True):
        expected = canonical_bytes(cast(JsonValue, record.model_dump(mode="json")))
        if not hmac.compare_digest(raw_line, expected):
            raise SplitGenerationError("partition membership line is not canonical")
    if header.partition is not membership.partition or any(
        row.partition is not membership.partition for row in rows
    ):
        raise SplitGenerationError("partition membership has inconsistent partition identity")
    ordered = tuple(sorted(rows, key=lambda item: (item.connected_group_sha256, item.sample_id)))
    if rows != ordered:
        raise SplitGenerationError("partition membership rows are not canonically ordered")
    if len({row.sample_id for row in rows}) != len(rows):
        raise SplitGenerationError("partition membership contains duplicate sample identities")
    if header.sample_count != len(rows) or header.group_count != len(
        {row.connected_group_sha256 for row in rows}
    ):
        raise SplitGenerationError("partition membership counts do not match its rows")
    return tuple(row.sample_id for row in rows)


__all__ = [
    "GROUPING_SCHEMA_VERSION",
    "MAX_GROUPING_SAMPLES",
    "MAX_NEAR_DUPLICATE_OBSERVATIONS",
    "MAX_SPLIT_ARTIFACT_BYTES",
    "SPLIT_POLICY_SCHEMA_VERSION",
    "BlindFinalAccessError",
    "BlindFinalCustodian",
    "CanonicalArtifact",
    "ConnectedGroup",
    "DatasetGroupingSample",
    "GroupKeyKind",
    "GroupingError",
    "GroupingKey",
    "GroupingPolicyV1",
    "GroupingRequestV1",
    "GroupingResult",
    "LineageAuthority",
    "NearDuplicateObservation",
    "PartitionMembershipArtifact",
    "PartitionTarget",
    "QuarantineReason",
    "QuarantinedSample",
    "SourceGroupingRequirement",
    "SplitAccessRole",
    "SplitGenerationError",
    "SplitGenerationResult",
    "SplitPolicyV1",
    "build_grouping",
    "generate_split",
    "read_partition_sample_ids",
]
