"""Non-mutating AWS boundary for the bounded P4-016 CUDA experiment."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, cast

from pydantic import Field, Strict, StringConstraints, field_validator, model_validator

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.contracts.timestamps import UtcDateTime, require_utc_datetime
from warehouse_vpc.modeling.cuda_execution import P4016CudaEntrypointContractV1
from warehouse_vpc.modeling.cuda_training import (
    P4_016_CUDA_TRAINING_SEEDS,
    CudaPackageRole,
    CudaPackageShardV1,
    P4016CudaActionV1,
    P4016CudaContainerBuildV1,
    P4016CudaPackageManifestV1,
    VerifiedCudaDataPackage,
    validate_cuda_package_inventory,
)
from warehouse_vpc.modeling.curation import current_source_aware_curation_policy_sha256
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import build_development_v1_supervision_policy

P4_016_AWS_SCHEMA_VERSION = 1
P4_016_AWS_REGION = "us-east-1"
P4_016_AWS_INSTANCE_TYPE = "ml.g5.2xlarge"
P4_016_AWS_VOLUME_GIB = 50
P4_016_AWS_BUDGET_CENTS = 6_000
P4_016_AWS_OUTPUT_MAX_BYTES = 50 * 1024 * 1024 * 1024
P4_016_AWS_MANIFEST_MAX_BYTES = 1024 * 1024
P4_016_AWS_SHARD_MAX_BYTES = 1024 * 1024
P4_016_AWS_SHARD_MAX_ENTRIES = 1024
type AwsAccountId = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9]{12}$")]
type GitCommitSha = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{40}$")]
type PositiveInt = Annotated[int, Strict(), Field(ge=1, le=(2**53) - 1)]
type NonNegativeInt = Annotated[int, Strict(), Field(ge=0, le=(2**53) - 1)]
type AwsName = Annotated[
    str,
    StringConstraints(
        strict=True, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"
    ),
]
type S3Key = Annotated[
    str,
    StringConstraints(
        strict=True, min_length=1, max_length=1024, pattern=r"^[a-z0-9][a-z0-9._/-]*$"
    ),
]
type RelativeSourcePath = Annotated[
    str,
    StringConstraints(
        strict=True, min_length=1, max_length=512, pattern=r"^[a-z0-9][a-z0-9._/-]*$"
    ),
]
type EcrDigest = Annotated[str, StringConstraints(strict=True, pattern=r"^sha256:[0-9a-f]{64}$")]
type S3VersionId = Annotated[
    str,
    StringConstraints(strict=True, min_length=1, max_length=1024, pattern=r"^[A-Za-z0-9._~+/=-]+$"),
]


class AwsTrainingBoundaryError(ValueError):
    """A P4-016 AWS plan, packet, receipt, or request is unsafe."""


class GateDecision(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class PaymentMode(StrEnum):
    ON_DEMAND = "ON_DEMAND"
    MANAGED_SPOT = "MANAGED_SPOT"


class TrainingJobPurpose(StrEnum):
    CUDA_SMOKE = "CUDA_SMOKE"
    RESUME_QUALIFICATION = "RESUME_QUALIFICATION"
    CANDIDATE_ATTEMPT = "CANDIDATE_ATTEMPT"


class UploadSourceKind(StrEnum):
    PACKAGE = "PACKAGE"
    CUDA_ACTION = "CUDA_ACTION"
    PACKAGE_MANIFEST = "PACKAGE_MANIFEST"


class ApprovalDecisionV1(ContractModel):
    gate: Literal["G4-COMPUTE", "G4-TRAIN"]
    decision: GateDecision = GateDecision.PENDING
    decided_at: UtcDateTime | None = None
    expires_at: UtcDateTime | None = None
    approval_reference: Annotated[
        str | None,
        StringConstraints(
            strict=True, min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._-]*$"
        ),
    ] = None

    @model_validator(mode="after")
    def _validate_decision(self) -> ApprovalDecisionV1:
        decided = self.decision is not GateDecision.PENDING
        if decided != (self.decided_at is not None):
            raise ValueError("a terminal gate decision requires its decision time")
        if self.decision is GateDecision.APPROVED:
            if self.expires_at is None or self.approval_reference is None:
                raise ValueError("an approved gate requires expiry and an approval reference")
            assert self.decided_at is not None
            if self.expires_at <= self.decided_at:
                raise ValueError("gate approval must expire after it is decided")
        elif self.expires_at is not None or self.approval_reference is not None:
            raise ValueError("only an approved gate can carry expiry or approval authority")
        return self


class AwsCurrentFactsV1(ContractModel):
    account_id: AwsAccountId
    region: Literal["us-east-1"] = "us-east-1"
    observed_at: UtcDateTime
    quota_name: Literal["ml.g5.2xlarge for training job usage"] = (
        "ml.g5.2xlarge for training job usage"
    )
    quota_code: Literal["L-2D6DEB3C"] = "L-2D6DEB3C"
    quota_value: Literal[1] = 1
    managed_spot_quota_name: Literal["ml.g5.2xlarge for spot training job usage"] = (
        "ml.g5.2xlarge for spot training job usage"
    )
    managed_spot_quota_code: Literal["L-CAEE7DB7"] = "L-CAEE7DB7"
    managed_spot_quota_value: Literal[1] = 1
    quota_source: Literal["aws-service-quotas-api"] = "aws-service-quotas-api"
    on_demand_price_micro_usd_per_hour: PositiveInt
    price_source: Literal["aws-price-list-api"] = "aws-price-list-api"
    price_sku: Literal["MV73EBT6QNMYSTDF"] = "MV73EBT6QNMYSTDF"
    applicable_credit_remaining_cents: NonNegativeInt
    credit_source: Literal["aws-billing-console-manual"] = "aws-billing-console-manual"
    observed_attributable_spend_cents: NonNegativeInt
    spend_source: Literal["aws-cost-explorer-api"] = "aws-cost-explorer-api"
    spend_estimated: Literal[True] = True

    @field_validator(
        "quota_value",
        "managed_spot_quota_value",
        "on_demand_price_micro_usd_per_hour",
        "applicable_credit_remaining_cents",
        "observed_attributable_spend_cents",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("AWS numeric facts must be exact integers")
        return value


class AwsTrainingResourcePlanV1(ContractModel):
    schema_version: Literal[1] = 1
    plan_id: Literal["p4-016-aws-training-resources-v1"] = "p4-016-aws-training-resources-v1"
    account_id: AwsAccountId
    region: Literal["us-east-1"] = "us-east-1"
    stack_name: Literal["WarehouseVpcP4016Training"] = "WarehouseVpcP4016Training"
    cloudformation_template: CanonicalRecordIdentity
    bucket_name: AwsName
    ecr_repository_name: Literal["warehouse-vpc/p4-016-training"] = "warehouse-vpc/p4-016-training"
    execution_role_name: Literal["warehouse-vpc-p4-016-sagemaker-training"] = (
        "warehouse-vpc-p4-016-sagemaker-training"
    )
    log_group_name: Literal["/aws/sagemaker/TrainingJobs"] = "/aws/sagemaker/TrainingJobs"
    input_prefix: Literal["p4-016/input/"] = "p4-016/input/"
    control_prefix: Literal["p4-016/control/"] = "p4-016/control/"
    checkpoint_prefix: Literal["p4-016/checkpoints/"] = "p4-016/checkpoints/"
    output_prefix: Literal["p4-016/output/"] = "p4-016/output/"
    bucket_public_access_blocked: Literal[True] = True
    bucket_owner_enforced: Literal[True] = True
    bucket_versioned: Literal[True] = True
    bucket_sse_s3: Literal[True] = True
    bucket_tls_only: Literal[True] = True
    ecr_private: Literal[True] = True
    ecr_tags_immutable: Literal[True] = True
    ecr_scan_on_push: Literal[True] = True
    ecr_untagged_lifecycle_days: Literal[7] = 7
    log_retention_days: Literal[30] = 30
    retained_until_approved_teardown: Literal[True] = True
    training_job_resource_in_stack: Literal[False] = False
    vpc_resources_in_stack: Literal[False] = False
    persistent_compute_in_stack: Literal[False] = False

    @model_validator(mode="after")
    def _bind_names(self) -> AwsTrainingResourcePlanV1:
        expected_bucket = f"warehouse-vpc-p4-016-{self.account_id}-{self.region}"
        if self.bucket_name != expected_bucket:
            raise ValueError("AWS resource plan bucket identity changed")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")))

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class UploadObjectV1(ContractModel):
    source_kind: UploadSourceKind
    source_relative_path: RelativeSourcePath
    s3_key: S3Key
    blob: BlobIdentity

    @model_validator(mode="after")
    def _validate_source(self) -> UploadObjectV1:
        if self.source_relative_path.startswith("/") or ".." in self.source_relative_path.split(
            "/"
        ):
            raise ValueError("upload source must remain relative")
        forbidden = {"blind-final", "credentials", "source-archives", "review-exports", "retired"}
        if forbidden & set(self.source_relative_path.split("/")):
            raise ValueError("upload manifest includes a protected source scope")
        return self


class UploadManifestShardV1(ContractModel):
    schema_version: Literal[1] = 1
    shard_id: Annotated[str, StringConstraints(strict=True, pattern=r"^shard-[0-9]{5}$")]
    entries: tuple[UploadObjectV1, ...] = Field(
        min_length=1, max_length=P4_016_AWS_SHARD_MAX_ENTRIES
    )

    @field_validator("entries")
    @classmethod
    def _canonicalize_entries(
        cls, values: tuple[UploadObjectV1, ...]
    ) -> tuple[UploadObjectV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.s3_key))
        if len({item.s3_key for item in ordered}) != len(ordered):
            raise ValueError("upload manifest shard keys must be unique")
        return ordered

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_AWS_SHARD_MAX_BYTES,
        )


class UploadManifestShardReferenceV1(ContractModel):
    shard_id: Annotated[str, StringConstraints(strict=True, pattern=r"^shard-[0-9]{5}$")]
    artifact: CanonicalRecordIdentity


class P4016UploadManifestV1(ContractModel):
    schema_version: Literal[1] = 1
    manifest_id: Literal["p4-016-aws-upload-v1"] = "p4-016-aws-upload-v1"
    package_manifest: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    package_prefix: S3Key
    control_prefix: S3Key
    total_objects: PositiveInt
    total_bytes: PositiveInt
    shards: tuple[UploadManifestShardReferenceV1, ...] = Field(min_length=1, max_length=128)
    blind_final_objects: Literal[0] = 0
    credentials_objects: Literal[0] = 0
    source_archive_objects: Literal[0] = 0
    local_absolute_paths: Literal[0] = 0

    @field_validator("shards")
    @classmethod
    def _canonicalize_shards(
        cls, values: tuple[UploadManifestShardReferenceV1, ...]
    ) -> tuple[UploadManifestShardReferenceV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.shard_id))
        if len({item.shard_id for item in ordered}) != len(ordered):
            raise ValueError("upload manifest shard identities must be unique")
        expected = tuple(f"shard-{index:05d}" for index in range(len(ordered)))
        if tuple(item.shard_id for item in ordered) != expected:
            raise ValueError("upload manifest shard identities must be contiguous")
        return ordered

    @model_validator(mode="after")
    def _bind_prefixes(self) -> P4016UploadManifestV1:
        if self.package_prefix != (f"p4-016/input/{self.package_manifest.sha256}/training/"):
            raise ValueError("upload package prefix is not content addressed")
        if self.control_prefix != f"p4-016/control/{self.cuda_action.sha256}/":
            raise ValueError("upload control prefix is not content addressed")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_AWS_MANIFEST_MAX_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016ComputeStagingPacketV1(ContractModel):
    schema_version: Literal[1] = 1
    packet_id: Literal["p4-016-compute-staging-v1"] = "p4-016-compute-staging-v1"
    ticket_id: Literal["p4-016"] = "p4-016"
    decision_reference: Literal["d4-023"] = "d4-023"
    approval: ApprovalDecisionV1
    prepared_at: UtcDateTime
    facts_max_age_seconds: Literal[3_600] = 3_600
    repository_commit: GitCommitSha
    repository_clean: Literal[True] = True
    account_id: AwsAccountId
    region: Literal["us-east-1"] = "us-east-1"
    resource_plan: CanonicalRecordIdentity
    upload_manifest: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    container_build: CanonicalRecordIdentity
    local_image_id: EcrDigest
    current_facts: AwsCurrentFactsV1
    upload_object_count: PositiveInt
    staged_input_bytes: PositiveInt
    maximum_output_bytes: Literal[53_687_091_200] = 53_687_091_200
    maximum_retained_bytes: PositiveInt
    cumulative_budget_ceiling_cents: Literal[6_000] = 6_000
    protected_credit_reserve_cents: NonNegativeInt
    retain_through_ticket: Literal["p4-017"] = "p4-017"
    teardown_requires_separate_approval: Literal[True] = True
    infrastructure_create_authorized: bool = False
    image_push_authorized: bool = False
    data_upload_authorized: bool = False
    paid_compute_authorized: bool = False
    training_authorized: Literal[False] = False

    @field_validator(
        "infrastructure_create_authorized",
        "image_push_authorized",
        "data_upload_authorized",
        "paid_compute_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_booleans(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("compute packet authority fields must be booleans")
        return value

    @model_validator(mode="after")
    def _bind_authority_and_cost(self) -> P4016ComputeStagingPacketV1:
        if self.approval.gate != "G4-COMPUTE":
            raise ValueError("compute packet requires G4-COMPUTE")
        authorized = self.approval.decision is GateDecision.APPROVED
        if any(
            value is not authorized
            for value in (
                self.infrastructure_create_authorized,
                self.image_push_authorized,
                self.data_upload_authorized,
                self.paid_compute_authorized,
            )
        ):
            raise ValueError("compute packet authority disagrees with its gate decision")
        if self.account_id != self.current_facts.account_id:
            raise ValueError("compute packet account disagrees with observed facts")
        fact_age = (self.prepared_at - self.current_facts.observed_at).total_seconds()
        if fact_age < 0 or fact_age > self.facts_max_age_seconds:
            raise ValueError("compute packet AWS facts are stale")
        if self.approval.decision is GateDecision.APPROVED:
            assert self.approval.decided_at is not None
            assert self.approval.expires_at is not None
            if not (self.approval.decided_at <= self.prepared_at < self.approval.expires_at):
                raise ValueError("compute packet approval is not current at preparation")
        if self.maximum_retained_bytes != self.staged_input_bytes + self.maximum_output_bytes:
            raise ValueError("compute packet retained-byte ceiling is not exact")
        if (
            self.current_facts.observed_attributable_spend_cents
            > self.cumulative_budget_ceiling_cents
        ):
            raise ValueError("observed attributable spend already exceeds the proposal")
        if (
            self.protected_credit_reserve_cents
            > self.current_facts.applicable_credit_remaining_cents
        ):
            raise ValueError("protected credit reserve exceeds applicable credit")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class StagedObjectV1(ContractModel):
    bucket: AwsName
    key: S3Key
    version_id: S3VersionId
    blob: BlobIdentity


class StagingReceiptShardV1(ContractModel):
    schema_version: Literal[1] = 1
    shard_id: Annotated[str, StringConstraints(strict=True, pattern=r"^shard-[0-9]{5}$")]
    entries: tuple[StagedObjectV1, ...] = Field(
        min_length=1, max_length=P4_016_AWS_SHARD_MAX_ENTRIES
    )

    @field_validator("entries")
    @classmethod
    def _canonicalize_entries(
        cls, values: tuple[StagedObjectV1, ...]
    ) -> tuple[StagedObjectV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: (item.bucket, item.key)))
        if len({(item.bucket, item.key) for item in ordered}) != len(ordered):
            raise ValueError("staging receipt object identities must be unique")
        return ordered

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(
            cast(JsonValue, self.model_dump(mode="json")),
            max_bytes=P4_016_AWS_SHARD_MAX_BYTES,
        )


class P4016StagingReceiptV1(ContractModel):
    schema_version: Literal[1] = 1
    receipt_id: Literal["p4-016-staging-v1"] = "p4-016-staging-v1"
    compute_packet: CanonicalRecordIdentity
    upload_manifest: CanonicalRecordIdentity
    resource_plan: CanonicalRecordIdentity
    bucket_name: AwsName
    ecr_image_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^[0-9]{12}\.dkr\.ecr\.us-east-1\.amazonaws\.com/warehouse-vpc/p4-016-training@sha256:[0-9a-f]{64}$",
        ),
    ]
    ecr_image_digest: EcrDigest
    staged_at: UtcDateTime
    staged_object_count: PositiveInt
    staged_bytes: PositiveInt
    object_receipt_shards: tuple[UploadManifestShardReferenceV1, ...] = Field(
        min_length=1, max_length=128
    )
    observed_staging_cost_cents: NonNegativeInt
    retained_resources: tuple[
        Literal["S3_BUCKET", "ECR_REPOSITORY", "IAM_ROLE", "CLOUDWATCH_LOG_GROUP"], ...
    ] = ("S3_BUCKET", "ECR_REPOSITORY", "IAM_ROLE", "CLOUDWATCH_LOG_GROUP")
    teardown_complete: Literal[False] = False

    @model_validator(mode="after")
    def _bind_image(self) -> P4016StagingReceiptV1:
        if not self.ecr_image_uri.endswith(f"@{self.ecr_image_digest}"):
            raise ValueError("staging receipt image URI and digest disagree")
        if self.retained_resources != (
            "S3_BUCKET",
            "ECR_REPOSITORY",
            "IAM_ROLE",
            "CLOUDWATCH_LOG_GROUP",
        ):
            raise ValueError("staging receipt teardown resources changed")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016TrainingJobPacketV1(ContractModel):
    schema_version: Literal[1] = 1
    packet_id: Literal["p4-016-training-job-v1"] = "p4-016-training-job-v1"
    compute_packet: CanonicalRecordIdentity
    staging_receipt: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    candidate_manifest: Literal[
        "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154"
    ] = "78f3f61149c26863a69792ec4a1b419db1925eef6e13cf04e7d928b9c07e9154"
    candidate_manifest_bytes: Literal[29_824_220] = 29_824_220
    membership: CanonicalRecordIdentity
    supervision: CanonicalRecordIdentity
    partial_label_policy_sha256: Sha256Digest
    curation_policy_sha256: Sha256Digest
    compute_approval: ApprovalDecisionV1
    training_approval: ApprovalDecisionV1
    current_facts: AwsCurrentFactsV1
    purpose: TrainingJobPurpose
    payment_mode: PaymentMode
    training_job_name: Annotated[
        str,
        StringConstraints(strict=True, pattern=r"^warehouse-vpc-p4-016-[a-z0-9-]{1,35}$"),
    ]
    role_arn: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^arn:aws:iam::[0-9]{12}:role/warehouse-vpc-p4-016-sagemaker-training$",
        ),
    ]
    image_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^[0-9]{12}\.dkr\.ecr\.us-east-1\.amazonaws\.com/warehouse-vpc/p4-016-training@sha256:[0-9a-f]{64}$",
        ),
    ]
    input_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True, pattern=r"^s3://[a-z0-9.-]+/p4-016/input/[0-9a-f]{64}/training/$"
        ),
    ]
    control_s3_uri: Annotated[
        str,
        StringConstraints(strict=True, pattern=r"^s3://[a-z0-9.-]+/p4-016/control/[0-9a-f]{64}/$"),
    ]
    checkpoint_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^s3://[a-z0-9.-]+/p4-016/checkpoints/[0-9a-f]{64}/warehouse-vpc-p4-016-[a-z0-9-]{1,35}/$",
        ),
    ]
    output_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^s3://[a-z0-9.-]+/p4-016/output/[0-9a-f]{64}/warehouse-vpc-p4-016-[a-z0-9-]{1,35}/$",
        ),
    ]
    instance_type: Literal["ml.g5.2xlarge"] = "ml.g5.2xlarge"
    instance_count: Literal[1] = 1
    volume_size_gib: Literal[50] = 50
    maximum_runtime_seconds: Annotated[int, Strict(), Field(ge=1, le=43_200)]
    maximum_wait_seconds: Annotated[int, Strict(), Field(ge=1, le=86_400)]
    seed: Annotated[int, Strict(), Field(ge=4_016_001, le=4_016_003)]
    attempt: Annotated[int, Strict(), Field(ge=1, le=12)]
    split_seed: Literal[4_016_000] = 4_016_000
    maximum_epochs_per_seed: Literal[80] = 80
    early_stopping_patience_epochs: Literal[15] = 15
    maximum_attempts_per_seed: Literal[12] = 12
    checkpoint_every_epochs: Literal[1] = 1
    image_size: Literal[640] = 640
    batch_size: Literal[4] = 4
    maximum_workers: Literal[2] = 2
    effective_workers: Literal[2] = 2
    device: Literal["cuda:0"] = "cuda:0"
    cuda_device_count: Literal[1] = 1
    accelerator_model: Literal["NVIDIA A10G"] = "NVIDIA A10G"
    platform_os: Literal["linux"] = "linux"
    platform_architecture: Literal["x86_64"] = "x86_64"
    python_version: Literal["3.12.3"] = "3.12.3"
    torch_version: Literal["2.13.0"] = "2.13.0"
    torch_cuda_version: Literal["13.0"] = "13.0"
    ultralytics_version: Literal["8.4.114"] = "8.4.114"
    cache: Literal[False] = False
    mosaic: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    mixup: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    cutmix: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    copy_paste: Annotated[float, Field(ge=0.0, le=0.0)] = 0.0
    next_attempt_on_demand_reservation_cents: PositiveInt
    remaining_authorized_cents: NonNegativeInt
    cumulative_budget_ceiling_cents: Literal[6_000] = 6_000
    protected_credit_reserve_cents: NonNegativeInt
    facts_max_age_seconds: Literal[3_600] = 3_600
    network_isolation: Literal[True] = True
    input_mode: Literal["File"] = "File"
    data_distribution: Literal["FullyReplicated"] = "FullyReplicated"
    remote_debug_enabled: Literal[False] = False
    debugger_enabled: Literal[False] = False
    profiler_enabled: Literal[False] = False
    tensorboard_enabled: Literal[False] = False
    retry_strategy_present: Literal[False] = False
    vpc_config_present: Literal[False] = False
    blind_final_accesses: Literal[0] = 0
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False
    container_entrypoint_ready: Literal[True] = True
    submission_authorized: Literal[False] = False

    @field_validator(
        "candidate_manifest_bytes",
        "instance_count",
        "volume_size_gib",
        "split_seed",
        "maximum_epochs_per_seed",
        "early_stopping_patience_epochs",
        "maximum_attempts_per_seed",
        "checkpoint_every_epochs",
        "image_size",
        "batch_size",
        "maximum_workers",
        "effective_workers",
        "cuda_device_count",
        "cumulative_budget_ceiling_cents",
        "facts_max_age_seconds",
        "blind_final_accesses",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("training packet integer fields must be exact")
        return value

    @field_validator("mosaic", "mixup", "cutmix", "copy_paste", mode="before")
    @classmethod
    def _require_zero_augmentation(cls, value: object) -> object:
        if type(value) not in {int, float} or value != 0:
            raise ValueError("training packet augmentation must be exact numeric zero")
        return value

    @model_validator(mode="after")
    def _validate_job(self) -> P4016TrainingJobPacketV1:
        if self.compute_approval.gate != "G4-COMPUTE" or self.training_approval.gate != "G4-TRAIN":
            raise ValueError("training packet requires both exact approval gates")
        if self.current_facts.account_id not in self.role_arn or not self.image_uri.startswith(
            f"{self.current_facts.account_id}."
        ):
            raise ValueError("training packet provider identities disagree with current facts")
        bucket = f"warehouse-vpc-p4-016-{self.current_facts.account_id}-{self.current_facts.region}"
        expected_uris = (
            (
                self.input_s3_uri,
                f"s3://{bucket}/p4-016/input/{self.package_manifest.sha256}/training/",
            ),
            (
                self.control_s3_uri,
                f"s3://{bucket}/p4-016/control/{self.cuda_action.sha256}/",
            ),
            (
                self.checkpoint_s3_uri,
                (
                    f"s3://{bucket}/p4-016/checkpoints/{self.compute_packet.sha256}/"
                    f"{self.training_job_name}/"
                ),
            ),
            (
                self.output_s3_uri,
                (
                    f"s3://{bucket}/p4-016/output/{self.compute_packet.sha256}/"
                    f"{self.training_job_name}/"
                ),
            ),
        )
        if any(actual != expected for actual, expected in expected_uris):
            raise ValueError("training packet S3 identities changed")
        if self.seed not in P4_016_CUDA_TRAINING_SEEDS:
            raise ValueError("training packet seed is outside the frozen matrix")
        expected_policy = build_development_v1_supervision_policy().content_digest
        if not hmac.compare_digest(self.partial_label_policy_sha256, expected_policy):
            raise ValueError("training packet partial-label policy is stale")
        if not hmac.compare_digest(
            self.curation_policy_sha256, current_source_aware_curation_policy_sha256()
        ):
            raise ValueError("training packet curation policy is stale")
        if self.purpose in {
            TrainingJobPurpose.CUDA_SMOKE,
            TrainingJobPurpose.RESUME_QUALIFICATION,
        }:
            if (
                self.payment_mode is not PaymentMode.ON_DEMAND
                or self.maximum_runtime_seconds != 1_200
                or self.maximum_wait_seconds != 1_200
                or self.attempt != 1
            ):
                raise ValueError("CUDA qualification must use the exact on-demand bounds")
        elif self.maximum_runtime_seconds != 43_200:
            raise ValueError("candidate attempts require the authorized runtime bound")
        if self.payment_mode is PaymentMode.MANAGED_SPOT:
            if self.maximum_wait_seconds != 86_400:
                raise ValueError("Managed Spot requires the exact bounded wait")
        elif self.maximum_wait_seconds != self.maximum_runtime_seconds:
            raise ValueError("on-demand wait and runtime bounds must match")
        if self.next_attempt_on_demand_reservation_cents > self.remaining_authorized_cents:
            raise ValueError("the next attempt exceeds remaining authorized spend")
        expected_reservation = (
            self.current_facts.on_demand_price_micro_usd_per_hour * self.maximum_runtime_seconds
            + 36_000_000
            - 1
        ) // 36_000_000
        if self.next_attempt_on_demand_reservation_cents != expected_reservation:
            raise ValueError("the next attempt reservation is not the full on-demand bound")
        expected_remaining = (
            self.cumulative_budget_ceiling_cents
            - self.current_facts.observed_attributable_spend_cents
        )
        if self.remaining_authorized_cents != expected_remaining:
            raise ValueError("remaining authorized spend is not exact")
        credit_after_reserve = (
            self.current_facts.applicable_credit_remaining_cents
            - self.protected_credit_reserve_cents
        )
        if credit_after_reserve < self.next_attempt_on_demand_reservation_cents:
            raise ValueError("the next attempt would consume protected credit")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016SageMakerPreflightPacketV1(ContractModel):
    """Bounded paid-compute authority that cannot authorize model training."""

    schema_version: Literal[1] = 1
    packet_id: Literal["p4-016-sagemaker-preflight-v1"] = "p4-016-sagemaker-preflight-v1"
    compute_packet: CanonicalRecordIdentity
    staging_receipt: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    compute_approval: ApprovalDecisionV1
    current_facts: AwsCurrentFactsV1
    training_job_name: Annotated[
        str,
        StringConstraints(strict=True, pattern=r"^warehouse-vpc-p4-016-preflight-[0-9]{3}$"),
    ]
    role_arn: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^arn:aws:iam::[0-9]{12}:role/warehouse-vpc-p4-016-sagemaker-training$",
        ),
    ]
    image_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^[0-9]{12}\.dkr\.ecr\.us-east-1\.amazonaws\.com/warehouse-vpc/p4-016-training@sha256:[0-9a-f]{64}$",
        ),
    ]
    input_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^s3://[a-z0-9.-]+/p4-016/input/[0-9a-f]{64}/training/$",
        ),
    ]
    control_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^s3://[a-z0-9.-]+/p4-016/control/[0-9a-f]{64}/$",
        ),
    ]
    checkpoint_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^s3://[a-z0-9.-]+/p4-016/checkpoints/[0-9a-f]{64}/warehouse-vpc-p4-016-preflight-[0-9]{3}/$",
        ),
    ]
    output_s3_uri: Annotated[
        str,
        StringConstraints(
            strict=True,
            pattern=r"^s3://[a-z0-9.-]+/p4-016/output/[0-9a-f]{64}/warehouse-vpc-p4-016-preflight-[0-9]{3}/$",
        ),
    ]
    instance_type: Literal["ml.g5.2xlarge"] = "ml.g5.2xlarge"
    instance_count: Literal[1] = 1
    volume_size_gib: Literal[50] = 50
    maximum_runtime_seconds: Literal[600] = 600
    next_job_on_demand_reservation_cents: PositiveInt
    remaining_authorized_cents: NonNegativeInt
    cumulative_budget_ceiling_cents: Literal[6_000] = 6_000
    protected_credit_reserve_cents: NonNegativeInt
    facts_max_age_seconds: Literal[3_600] = 3_600
    network_isolation: Literal[True] = True
    input_mode: Literal["File"] = "File"
    data_distribution: Literal["FullyReplicated"] = "FullyReplicated"
    no_training: Literal[True] = True
    training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @field_validator(
        "instance_count",
        "volume_size_gib",
        "maximum_runtime_seconds",
        "cumulative_budget_ceiling_cents",
        "facts_max_age_seconds",
        mode="before",
    )
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("preflight packet integer fields must be exact")
        return value

    @model_validator(mode="after")
    def _validate_preflight(self) -> P4016SageMakerPreflightPacketV1:
        if self.compute_approval.gate != "G4-COMPUTE":
            raise ValueError("preflight packet requires exact compute approval")
        account = self.current_facts.account_id
        if account not in self.role_arn or not self.image_uri.startswith(f"{account}."):
            raise ValueError("preflight provider identities disagree with current facts")
        bucket = f"warehouse-vpc-p4-016-{account}-{self.current_facts.region}"
        expected_uris = (
            (
                self.input_s3_uri,
                f"s3://{bucket}/p4-016/input/{self.package_manifest.sha256}/training/",
            ),
            (
                self.control_s3_uri,
                f"s3://{bucket}/p4-016/control/{self.cuda_action.sha256}/",
            ),
            (
                self.checkpoint_s3_uri,
                f"s3://{bucket}/p4-016/checkpoints/{self.compute_packet.sha256}/{self.training_job_name}/",
            ),
            (
                self.output_s3_uri,
                f"s3://{bucket}/p4-016/output/{self.compute_packet.sha256}/{self.training_job_name}/",
            ),
        )
        if any(actual != expected for actual, expected in expected_uris):
            raise ValueError("preflight packet S3 identities changed")
        expected_reservation = (
            self.current_facts.on_demand_price_micro_usd_per_hour * self.maximum_runtime_seconds
            + 36_000_000
            - 1
        ) // 36_000_000
        if self.next_job_on_demand_reservation_cents != expected_reservation:
            raise ValueError("preflight reservation is not the full on-demand bound")
        expected_remaining = (
            self.cumulative_budget_ceiling_cents
            - self.current_facts.observed_attributable_spend_cents
        )
        if self.remaining_authorized_cents != expected_remaining:
            raise ValueError("preflight remaining authorized spend is not exact")
        if (
            self.current_facts.applicable_credit_remaining_cents
            - self.protected_credit_reserve_cents
            < self.next_job_on_demand_reservation_cents
        ):
            raise ValueError("preflight would consume protected credit")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016SageMakerRequestTemplateV1(ContractModel):
    """Reviewed CreateTrainingJob shape that cannot authorize submission."""

    schema_version: Literal[1] = 1
    template_id: Literal["p4-016-sagemaker-request-template-v1"] = (
        "p4-016-sagemaker-request-template-v1"
    )
    training_packet: CanonicalRecordIdentity
    create_training_job: dict[str, JsonValue]
    unresolved_prerequisites: tuple[Literal["resolved"], ...] = ()
    submission_authorized: Literal[False] = False

    @field_validator("unresolved_prerequisites")
    @classmethod
    def _require_resolved_prerequisites(
        cls, value: tuple[Literal["resolved"], ...]
    ) -> tuple[Literal["resolved"], ...]:
        if value:
            raise ValueError("review template prerequisites must remain resolved")
        return value

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016SageMakerSubmissionV1(ContractModel):
    """Exact one-job request authorized only after every local and staged check."""

    schema_version: Literal[1] = 1
    submission_id: Literal["p4-016-sagemaker-smoke-submission-v1"] = (
        "p4-016-sagemaker-smoke-submission-v1"
    )
    training_packet: CanonicalRecordIdentity
    compute_packet: CanonicalRecordIdentity
    staging_receipt: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    purpose: Literal["CUDA_SMOKE"] = "CUDA_SMOKE"
    create_training_job: dict[str, JsonValue]
    one_training_job_only: Literal[True] = True
    submission_authorized: Literal[True] = True
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016SageMakerResumeQualificationSubmissionV1(ContractModel):
    """Exact one-job request authorized only for CUDA resume qualification."""

    schema_version: Literal[1] = 1
    submission_id: Literal["p4-016-sagemaker-resume-qualification-submission-v1"] = (
        "p4-016-sagemaker-resume-qualification-submission-v1"
    )
    training_packet: CanonicalRecordIdentity
    compute_packet: CanonicalRecordIdentity
    staging_receipt: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    purpose: Literal["RESUME_QUALIFICATION"] = "RESUME_QUALIFICATION"
    create_training_job: dict[str, JsonValue]
    one_training_job_only: Literal[True] = True
    submission_authorized: Literal[True] = True
    candidate_training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016SageMakerCandidateSubmissionV1(ContractModel):
    """Exact one-job request for one bounded candidate-training attempt."""

    schema_version: Literal[1] = 1
    submission_id: Literal["p4-016-sagemaker-candidate-submission-v1"] = (
        "p4-016-sagemaker-candidate-submission-v1"
    )
    training_packet: CanonicalRecordIdentity
    compute_packet: CanonicalRecordIdentity
    staging_receipt: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    entrypoint: CanonicalRecordIdentity
    purpose: Literal["CANDIDATE_ATTEMPT"] = "CANDIDATE_ATTEMPT"
    create_training_job: dict[str, JsonValue]
    one_training_job_only: Literal[True] = True
    submission_authorized: Literal[True] = True
    candidate_training_authorized: Literal[True] = True
    candidate_selection_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


class P4016SageMakerPreflightSubmissionV1(ContractModel):
    """Exact one-job SageMaker request that is structurally unable to train."""

    schema_version: Literal[1] = 1
    submission_id: Literal["p4-016-sagemaker-preflight-submission-v1"] = (
        "p4-016-sagemaker-preflight-submission-v1"
    )
    preflight_packet: CanonicalRecordIdentity
    compute_packet: CanonicalRecordIdentity
    staging_receipt: CanonicalRecordIdentity
    package_manifest: CanonicalRecordIdentity
    cuda_action: CanonicalRecordIdentity
    preflight_packet_record: P4016SageMakerPreflightPacketV1
    staging_receipt_record: P4016StagingReceiptV1
    purpose: Literal["SAGEMAKER_PREFLIGHT"] = "SAGEMAKER_PREFLIGHT"
    one_training_job_only: Literal[True] = True
    no_training: Literal[True] = True
    submission_authorized: Literal[True] = True
    training_authorized: Literal[False] = False
    promotion_authorized: Literal[False] = False
    deployment_authorized: Literal[False] = False

    @model_validator(mode="after")
    def _bind_request_authority(self) -> P4016SageMakerPreflightSubmissionV1:
        if self.preflight_packet_record.image_uri != self.staging_receipt_record.ecr_image_uri:
            raise ValueError("preflight request staged image identity changed")
        if _identity(self.preflight_packet_record.canonical_bytes()) != self.preflight_packet:
            raise ValueError("preflight request packet identity changed")
        if _identity(self.staging_receipt_record.canonical_bytes()) != self.staging_receipt:
            raise ValueError("preflight request staging receipt identity changed")
        if self.preflight_packet_record.compute_packet != self.compute_packet:
            raise ValueError("preflight request compute identity changed")
        if self.staging_receipt_record.compute_packet != self.compute_packet:
            raise ValueError("preflight staging receipt compute identity changed")
        if self.preflight_packet_record.staging_receipt != self.staging_receipt:
            raise ValueError("preflight packet staging receipt identity changed")
        if self.preflight_packet_record.package_manifest != self.package_manifest:
            raise ValueError("preflight request package identity changed")
        if self.preflight_packet_record.cuda_action != self.cuda_action:
            raise ValueError("preflight request action identity changed")
        return self

    def to_aws_request(self) -> dict[str, JsonValue]:
        admitted = type(self).model_validate(self.model_dump(mode="python"))
        return _materialize_preflight_request(
            packet=admitted.preflight_packet_record,
            compute_packet_sha256=admitted.compute_packet.sha256,
            preflight_packet_sha256=admitted.preflight_packet.sha256,
        )

    def canonical_bytes(self) -> bytes:
        return canonical_bytes(cast(JsonValue, self.model_dump(mode="json")), max_bytes=256 * 1024)

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


def _identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload)
    )


def _materialize_preflight_request(
    *,
    packet: P4016SageMakerPreflightPacketV1,
    compute_packet_sha256: Sha256Digest,
    preflight_packet_sha256: Sha256Digest,
) -> dict[str, JsonValue]:
    """Build the only AWS request shape allowed by compute-only authority."""

    request: dict[str, Any] = {
        "TrainingJobName": packet.training_job_name,
        "AlgorithmSpecification": {
            "TrainingImage": packet.image_uri,
            "TrainingInputMode": packet.input_mode,
            "ContainerArguments": [
                "sagemaker-preflight",
                "--action",
                "/opt/ml/input/data/control/cuda-action.json",
                "--package-manifest",
                "/opt/ml/input/data/control/package-manifest.json",
                "--package-root",
                "/opt/ml/input/data/training",
            ],
        },
        "RoleArn": packet.role_arn,
        "InputDataConfig": [
            {
                "ChannelName": "training",
                "DataSource": {
                    "S3DataSource": {
                        "S3DataType": "S3Prefix",
                        "S3Uri": packet.input_s3_uri,
                        "S3DataDistributionType": packet.data_distribution,
                    }
                },
                "InputMode": packet.input_mode,
            },
            {
                "ChannelName": "control",
                "DataSource": {
                    "S3DataSource": {
                        "S3DataType": "S3Prefix",
                        "S3Uri": packet.control_s3_uri,
                        "S3DataDistributionType": packet.data_distribution,
                    }
                },
                "InputMode": packet.input_mode,
            },
        ],
        "OutputDataConfig": {"S3OutputPath": packet.output_s3_uri},
        "ResourceConfig": {
            "InstanceType": packet.instance_type,
            "InstanceCount": packet.instance_count,
            "VolumeSizeInGB": packet.volume_size_gib,
        },
        "StoppingCondition": {"MaxRuntimeInSeconds": packet.maximum_runtime_seconds},
        "EnableNetworkIsolation": packet.network_isolation,
        "EnableInterContainerTrafficEncryption": True,
        "EnableManagedSpotTraining": False,
        "CheckpointConfig": {
            "S3Uri": packet.checkpoint_s3_uri,
            "LocalPath": "/opt/ml/checkpoints",
        },
        "Tags": [
            {"Key": "warehouse-vpc:phase", "Value": "phase-4"},
            {"Key": "warehouse-vpc:ticket", "Value": "p4-016"},
            {"Key": "warehouse-vpc:operation", "Value": "sagemaker-preflight"},
            {"Key": "warehouse-vpc:compute-packet", "Value": compute_packet_sha256},
            {"Key": "warehouse-vpc:preflight-packet", "Value": preflight_packet_sha256},
        ],
    }
    return cast(dict[str, JsonValue], request)


def admit_cloudformation_template(*, account_id: str, template: bytes) -> bytes:
    """Admit only the reviewed six-resource, non-compute CloudFormation shape."""

    try:
        value = parse_json_strict(template, max_bytes=2 * 1024 * 1024)
    except (TypeError, ValueError) as error:
        raise AwsTrainingBoundaryError("CloudFormation template is invalid") from error
    if not isinstance(value, dict):
        raise AwsTrainingBoundaryError("CloudFormation template must be an object")
    resources = value.get("Resources")
    parameters = value.get("Parameters")
    if not isinstance(resources, dict) or not isinstance(parameters, dict):
        raise AwsTrainingBoundaryError("CloudFormation template boundary is incomplete")
    expected_types = {
        "AWS::S3::Bucket": 1,
        "AWS::S3::BucketPolicy": 1,
        "AWS::ECR::Repository": 1,
        "AWS::Logs::LogGroup": 1,
        "AWS::IAM::Role": 1,
        "AWS::IAM::Policy": 1,
    }
    observed_types: dict[str, int] = {}
    typed_resources: list[tuple[str, dict[str, JsonValue]]] = []
    for logical_id, resource in resources.items():
        if not isinstance(resource, dict) or not isinstance(resource.get("Type"), str):
            raise AwsTrainingBoundaryError("CloudFormation resource is malformed")
        typed = resource
        resource_type = cast(str, typed["Type"])
        observed_types[resource_type] = observed_types.get(resource_type, 0) + 1
        typed_resources.append((logical_id, typed))
    if observed_types != expected_types:
        raise AwsTrainingBoundaryError("CloudFormation resource set escaped the approved plan")
    digest_parameters = {
        "ComputePacketSha256",
        "CudaActionSha256",
        "PackageManifestSha256",
    }
    if set(parameters) != digest_parameters:
        raise AwsTrainingBoundaryError("CloudFormation parameters escaped the approved plan")
    for parameter_name in digest_parameters:
        parameter = parameters[parameter_name]
        if (
            not isinstance(parameter, dict)
            or parameter.get("Type") != "String"
            or parameter.get("AllowedPattern") != "^[0-9a-f]{64}$"
        ):
            raise AwsTrainingBoundaryError("CloudFormation digest parameter is unsafe")
    rendered = canonical_bytes(cast(JsonValue, value), max_bytes=2 * 1024 * 1024)
    if template != rendered:
        raise AwsTrainingBoundaryError("CloudFormation template is not canonical")
    bucket_id, bucket = next(
        item for item in typed_resources if item[1]["Type"] == "AWS::S3::Bucket"
    )
    bucket_properties = bucket.get("Properties")
    expected_bucket = f"warehouse-vpc-p4-016-{account_id}-{P4_016_AWS_REGION}"
    exact_tags: list[dict[str, Any]] = [
        {
            "Key": "warehouse-vpc:compute-packet",
            "Value": {"Ref": "ComputePacketSha256"},
        },
        {"Key": "warehouse-vpc:environment", "Value": "development"},
        {"Key": "warehouse-vpc:owner", "Value": "warehouse-vpc"},
        {"Key": "warehouse-vpc:phase", "Value": "phase-4"},
        {"Key": "warehouse-vpc:ticket", "Value": "p4-016"},
    ]
    expected_bucket_properties: dict[str, Any] = {
        "BucketEncryption": {
            "ServerSideEncryptionConfiguration": [
                {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
            ]
        },
        "BucketName": expected_bucket,
        "OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]},
        "PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True,
            "BlockPublicPolicy": True,
            "IgnorePublicAcls": True,
            "RestrictPublicBuckets": True,
        },
        "Tags": exact_tags,
        "VersioningConfiguration": {"Status": "Enabled"},
    }
    if (
        bucket_properties != expected_bucket_properties
        or bucket.get("DeletionPolicy") != "Retain"
        or bucket.get("UpdateReplacePolicy") != "Retain"
    ):
        raise AwsTrainingBoundaryError("CloudFormation bucket identity changed")
    policy_id, bucket_policy = next(
        item for item in typed_resources if item[1]["Type"] == "AWS::S3::BucketPolicy"
    )
    del policy_id
    expected_bucket_policy: dict[str, Any] = {
        "Bucket": {"Ref": bucket_id},
        "PolicyDocument": {
            "Statement": [
                {
                    "Action": "s3:*",
                    "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                    "Effect": "Deny",
                    "Principal": {"AWS": "*"},
                    "Resource": [
                        {"Fn::GetAtt": [bucket_id, "Arn"]},
                        {
                            "Fn::Join": [
                                "",
                                [{"Fn::GetAtt": [bucket_id, "Arn"]}, "/*"],
                            ]
                        },
                    ],
                }
            ],
            "Version": "2012-10-17",
        },
    }
    if bucket_policy.get("Properties") != expected_bucket_policy:
        raise AwsTrainingBoundaryError("CloudFormation TLS-only bucket policy changed")
    ecr_id, repository = next(
        item for item in typed_resources if item[1]["Type"] == "AWS::ECR::Repository"
    )
    expected_repository_properties: dict[str, Any] = {
        "EmptyOnDelete": False,
        "ImageScanningConfiguration": {"ScanOnPush": True},
        "ImageTagMutability": "IMMUTABLE",
        "LifecyclePolicy": {
            "LifecyclePolicyText": (
                '{"rules":[{"rulePriority":1,"description":"Remove only untagged, '
                'unreferenced build remnants after seven days","selection":{"tagStatus":'
                '"untagged","countType":"sinceImagePushed","countNumber":7,"countUnit":'
                '"days"},"action":{"type":"expire"}}]}'
            )
        },
        "RepositoryName": "warehouse-vpc/p4-016-training",
        "Tags": exact_tags,
    }
    if (
        repository.get("Properties") != expected_repository_properties
        or repository.get("DeletionPolicy") != "Retain"
        or repository.get("UpdateReplacePolicy") != "Retain"
    ):
        raise AwsTrainingBoundaryError("CloudFormation ECR repository changed")
    _, log_group = next(
        item for item in typed_resources if item[1]["Type"] == "AWS::Logs::LogGroup"
    )
    if (
        log_group.get("Properties")
        != {
            "LogGroupName": "/aws/sagemaker/TrainingJobs",
            "RetentionInDays": 30,
            "Tags": exact_tags,
        }
        or log_group.get("DeletionPolicy") != "Retain"
        or log_group.get("UpdateReplacePolicy") != "Retain"
    ):
        raise AwsTrainingBoundaryError("CloudFormation log retention changed")
    _, role = next(item for item in typed_resources if item[1]["Type"] == "AWS::IAM::Role")
    if role.get("Properties") != {
        "AssumeRolePolicyDocument": {
            "Statement": [
                {
                    "Action": "sts:AssumeRole",
                    "Effect": "Allow",
                    "Principal": {"Service": "sagemaker.amazonaws.com"},
                }
            ],
            "Version": "2012-10-17",
        },
        "Description": "Least-privilege execution role for bounded P4-016 SageMaker training",
        "MaxSessionDuration": 3600,
        "RoleName": "warehouse-vpc-p4-016-sagemaker-training",
        "Tags": exact_tags,
    }:
        raise AwsTrainingBoundaryError("CloudFormation execution-role trust changed")
    _, iam_policy = next(item for item in typed_resources if item[1]["Type"] == "AWS::IAM::Policy")
    policy_properties = iam_policy.get("Properties")
    document = (
        policy_properties.get("PolicyDocument") if isinstance(policy_properties, dict) else None
    )
    statements = document.get("Statement") if isinstance(document, dict) else None
    if not isinstance(statements, list):
        raise AwsTrainingBoundaryError("CloudFormation IAM policy is malformed")
    bucket_arn: dict[str, JsonValue] = {"Fn::GetAtt": [bucket_id, "Arn"]}
    repository_arn: dict[str, JsonValue] = {"Fn::GetAtt": [ecr_id, "Arn"]}
    log_arn: dict[str, JsonValue] = {
        "Fn::Join": [
            "",
            [
                "arn:",
                {"Ref": "AWS::Partition"},
                (f":logs:us-east-1:{account_id}:log-group:/aws/sagemaker/TrainingJobs"),
            ],
        ]
    }
    log_stream_arn: dict[str, JsonValue] = {
        "Fn::Join": [
            "",
            [
                "arn:",
                {"Ref": "AWS::Partition"},
                (f":logs:us-east-1:{account_id}:log-group:/aws/sagemaker/TrainingJobs:*"),
            ],
        ]
    }

    def digest_path(prefix: str, parameter: str, suffix: str) -> dict[str, JsonValue]:
        return {"Fn::Join": ["", [prefix, {"Ref": parameter}, suffix]]}

    def bucket_object(prefix: str, parameter: str, suffix: str) -> dict[str, JsonValue]:
        return {
            "Fn::Join": [
                "",
                [bucket_arn, prefix, {"Ref": parameter}, suffix],
            ]
        }

    expected_statements: list[dict[str, Any]] = [
        {
            "Action": ["s3:GetBucketLocation", "s3:ListBucket"],
            "Condition": {
                "StringLike": {
                    "s3:prefix": [
                        digest_path("p4-016/input/", "PackageManifestSha256", "/training/*"),
                        digest_path("p4-016/control/", "CudaActionSha256", "/*"),
                        digest_path("p4-016/checkpoints/", "ComputePacketSha256", "/*"),
                        digest_path("p4-016/output/", "ComputePacketSha256", "/*"),
                    ]
                }
            },
            "Effect": "Allow",
            "Resource": bucket_arn,
            "Sid": "ListOnlyP4016Prefixes",
        },
        {
            "Action": ["s3:GetObject", "s3:GetObjectVersion"],
            "Effect": "Allow",
            "Resource": [
                bucket_object("/p4-016/input/", "PackageManifestSha256", "/training/*"),
                bucket_object("/p4-016/control/", "CudaActionSha256", "/*"),
                bucket_object("/p4-016/checkpoints/", "ComputePacketSha256", "/*"),
            ],
            "Sid": "ReadOnlyExactP4016Inputs",
        },
        {
            "Action": ["s3:AbortMultipartUpload", "s3:PutObject"],
            "Effect": "Allow",
            "Resource": [
                bucket_object("/p4-016/checkpoints/", "ComputePacketSha256", "/*"),
                bucket_object("/p4-016/output/", "ComputePacketSha256", "/*"),
            ],
            "Sid": "WriteOnlyP4016Results",
        },
        {
            "Action": [
                "ecr:BatchCheckLayerAvailability",
                "ecr:BatchGetImage",
                "ecr:GetDownloadUrlForLayer",
            ],
            "Effect": "Allow",
            "Resource": repository_arn,
            "Sid": "PullOnlyExactTrainingRepository",
        },
        {
            "Action": "ecr:GetAuthorizationToken",
            "Effect": "Allow",
            "Resource": "*",
            "Sid": "GetEcrAuthorizationToken",
        },
        {
            "Action": "logs:CreateLogGroup",
            "Effect": "Allow",
            "Resource": log_arn,
            "Sid": "EnsureTrainingLogGroup",
        },
        {
            "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
            "Effect": "Allow",
            "Resource": log_stream_arn,
            "Sid": "WriteOnlyTrainingLogs",
        },
        {
            "Action": "logs:DescribeLogStreams",
            "Effect": "Allow",
            "Resource": log_arn,
            "Sid": "DescribeTrainingLogStreams",
        },
        {
            "Action": "cloudwatch:PutMetricData",
            "Effect": "Allow",
            "Resource": "*",
            "Sid": "PublishSageMakerMetrics",
        },
    ]
    if statements != expected_statements:
        raise AwsTrainingBoundaryError("CloudFormation execution policy changed")
    return rendered


def build_aws_resource_plan(
    *, account_id: str, cloudformation_template: bytes
) -> AwsTrainingResourcePlanV1:
    """Bind an exact locally synthesized template without contacting AWS."""

    admitted_template = admit_cloudformation_template(
        account_id=account_id, template=cloudformation_template
    )
    return AwsTrainingResourcePlanV1(
        account_id=account_id,
        cloudformation_template=_identity(admitted_template),
        bucket_name=f"warehouse-vpc-p4-016-{account_id}-{P4_016_AWS_REGION}",
    )


def build_upload_manifest(
    *, verified_package: VerifiedCudaDataPackage, action: P4016CudaActionV1
) -> tuple[P4016UploadManifestV1, tuple[UploadManifestShardV1, ...]]:
    """Build the exact sharded staging inventory from an already verified package."""

    manifest = verified_package.manifest
    manifest_bytes = manifest.canonical_bytes()
    manifest_identity = _identity(manifest_bytes)
    if action.package_manifest != manifest_identity:
        raise AwsTrainingBoundaryError("CUDA action and verified package manifest disagree")
    entries = validate_cuda_package_inventory(manifest, verified_package.shards)
    package_prefix = f"p4-016/input/{manifest.content_digest}/training/"
    control_prefix = f"p4-016/control/{action.content_digest}/"
    objects: list[UploadObjectV1] = []
    for reference in manifest.shards:
        objects.append(
            UploadObjectV1(
                source_kind=UploadSourceKind.PACKAGE,
                source_relative_path=reference.relative_path,
                s3_key=f"{package_prefix}{reference.relative_path}",
                blob=BlobIdentity(
                    sha256=reference.artifact.sha256,
                    byte_size=reference.artifact.byte_size,
                    media_type="application/json",
                ),
            )
        )
    for entry in entries:
        objects.append(
            UploadObjectV1(
                source_kind=UploadSourceKind.PACKAGE,
                source_relative_path=entry.relative_path,
                s3_key=f"{package_prefix}{entry.relative_path}",
                blob=entry.blob,
            )
        )
    action_bytes = action.canonical_bytes()
    objects.extend(
        (
            UploadObjectV1(
                source_kind=UploadSourceKind.PACKAGE_MANIFEST,
                source_relative_path="control/package-manifest.json",
                s3_key=f"{control_prefix}package-manifest.json",
                blob=BlobIdentity(
                    sha256=manifest_identity.sha256,
                    byte_size=manifest_identity.byte_size,
                    media_type="application/json",
                ),
            ),
            UploadObjectV1(
                source_kind=UploadSourceKind.CUDA_ACTION,
                source_relative_path="control/cuda-action.json",
                s3_key=f"{control_prefix}cuda-action.json",
                blob=BlobIdentity(
                    sha256=action.content_digest,
                    byte_size=len(action_bytes),
                    media_type="application/json",
                ),
            ),
        )
    )
    objects.sort(key=lambda item: item.s3_key)
    if len({item.s3_key for item in objects}) != len(objects):
        raise AwsTrainingBoundaryError("upload manifest contains duplicate object keys")
    shards = tuple(
        UploadManifestShardV1(
            shard_id=f"shard-{offset // P4_016_AWS_SHARD_MAX_ENTRIES:05d}",
            entries=tuple(objects[offset : offset + P4_016_AWS_SHARD_MAX_ENTRIES]),
        )
        for offset in range(0, len(objects), P4_016_AWS_SHARD_MAX_ENTRIES)
    )
    root = P4016UploadManifestV1(
        package_manifest=manifest_identity,
        cuda_action=_identity(action_bytes),
        package_prefix=package_prefix,
        control_prefix=control_prefix,
        total_objects=len(objects),
        total_bytes=sum(item.blob.byte_size for item in objects),
        shards=tuple(
            UploadManifestShardReferenceV1(
                shard_id=shard.shard_id,
                artifact=_identity(shard.canonical_bytes()),
            )
            for shard in shards
        ),
    )
    return root, shards


def build_compute_staging_packet(
    *,
    repository_commit: str,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    action: P4016CudaActionV1,
    container_build: P4016CudaContainerBuildV1,
    local_image_id: str,
    current_facts: AwsCurrentFactsV1,
    protected_credit_reserve_cents: int,
    prepared_at: datetime,
    approval: ApprovalDecisionV1 | None = None,
) -> P4016ComputeStagingPacketV1:
    """Build one exact pending or approved compute/staging packet."""

    action_bytes = action.canonical_bytes()
    build_bytes = container_build.canonical_bytes()
    if action.repository_commit != repository_commit:
        raise AwsTrainingBoundaryError("CUDA action repository commit changed")
    if action.package_manifest != upload_manifest.package_manifest:
        raise AwsTrainingBoundaryError("CUDA action and upload package disagree")
    if action.container_build != _identity(build_bytes):
        raise AwsTrainingBoundaryError("CUDA action and container build disagree")
    if upload_manifest.cuda_action != _identity(action_bytes):
        raise AwsTrainingBoundaryError("upload manifest and CUDA action disagree")
    if resource_plan.account_id != current_facts.account_id:
        raise AwsTrainingBoundaryError("resource plan and AWS observations disagree")
    gate = approval or ApprovalDecisionV1(gate="G4-COMPUTE")
    authorized = gate.decision is GateDecision.APPROVED
    return P4016ComputeStagingPacketV1(
        approval=gate,
        prepared_at=_admission_time(prepared_at),
        repository_commit=repository_commit,
        account_id=resource_plan.account_id,
        resource_plan=_identity(resource_plan.canonical_bytes()),
        upload_manifest=_identity(upload_manifest.canonical_bytes()),
        cuda_action=_identity(action_bytes),
        container_build=_identity(build_bytes),
        local_image_id=local_image_id,
        current_facts=current_facts,
        upload_object_count=upload_manifest.total_objects,
        staged_input_bytes=upload_manifest.total_bytes,
        maximum_retained_bytes=upload_manifest.total_bytes + P4_016_AWS_OUTPUT_MAX_BYTES,
        protected_credit_reserve_cents=protected_credit_reserve_cents,
        infrastructure_create_authorized=authorized,
        image_push_authorized=authorized,
        data_upload_authorized=authorized,
        paid_compute_authorized=authorized,
    )


def validate_upload_manifest(
    manifest: P4016UploadManifestV1, shards: tuple[UploadManifestShardV1, ...]
) -> tuple[UploadObjectV1, ...]:
    if tuple(item.shard_id for item in shards) != tuple(item.shard_id for item in manifest.shards):
        raise AwsTrainingBoundaryError("upload manifest shard ordering changed")
    for shard, reference in zip(shards, manifest.shards, strict=True):
        payload = shard.canonical_bytes()
        if reference.artifact != _identity(payload):
            raise AwsTrainingBoundaryError("upload manifest shard identity changed")
    entries = tuple(item for shard in shards for item in shard.entries)
    if (
        len(entries) != manifest.total_objects
        or sum(item.blob.byte_size for item in entries) != manifest.total_bytes
        or len({item.s3_key for item in entries}) != len(entries)
    ):
        raise AwsTrainingBoundaryError("upload manifest aggregate changed")
    package_manifests = tuple(
        item for item in entries if item.source_kind is UploadSourceKind.PACKAGE_MANIFEST
    )
    actions = tuple(item for item in entries if item.source_kind is UploadSourceKind.CUDA_ACTION)
    if len(package_manifests) != 1 or len(actions) != 1:
        raise AwsTrainingBoundaryError("upload manifest control artifacts are incomplete")
    if package_manifests[0] != UploadObjectV1(
        source_kind=UploadSourceKind.PACKAGE_MANIFEST,
        source_relative_path="control/package-manifest.json",
        s3_key=f"{manifest.control_prefix}package-manifest.json",
        blob=BlobIdentity(
            sha256=manifest.package_manifest.sha256,
            byte_size=manifest.package_manifest.byte_size,
            media_type="application/json",
        ),
    ):
        raise AwsTrainingBoundaryError("upload package-manifest object changed")
    if actions[0] != UploadObjectV1(
        source_kind=UploadSourceKind.CUDA_ACTION,
        source_relative_path="control/cuda-action.json",
        s3_key=f"{manifest.control_prefix}cuda-action.json",
        blob=BlobIdentity(
            sha256=manifest.cuda_action.sha256,
            byte_size=manifest.cuda_action.byte_size,
            media_type="application/json",
        ),
    ):
        raise AwsTrainingBoundaryError("upload CUDA-action object changed")
    package_entries = tuple(
        item for item in entries if item.source_kind is UploadSourceKind.PACKAGE
    )
    if any(
        item.s3_key != f"{manifest.package_prefix}{item.source_relative_path}"
        for item in package_entries
    ):
        raise AwsTrainingBoundaryError("upload package object escaped its exact prefix")
    return entries


def admit_staging_receipt(
    *,
    compute_packet: P4016ComputeStagingPacketV1,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    upload_shards: tuple[UploadManifestShardV1, ...],
    receipt: P4016StagingReceiptV1,
    receipt_shards: tuple[StagingReceiptShardV1, ...],
) -> None:
    """Admit exact versioned staged objects without contacting S3 or ECR."""

    expected = validate_upload_manifest(upload_manifest, upload_shards)
    admit_gate(
        compute_packet.approval,
        expected_gate="G4-COMPUTE",
        now=receipt.staged_at,
    )
    if not all(
        (
            compute_packet.infrastructure_create_authorized,
            compute_packet.image_push_authorized,
            compute_packet.data_upload_authorized,
            compute_packet.paid_compute_authorized,
        )
    ):
        raise AwsTrainingBoundaryError("staging occurred without complete compute authority")
    if compute_packet.resource_plan != _identity(resource_plan.canonical_bytes()):
        raise AwsTrainingBoundaryError("compute packet resource plan identity changed")
    if compute_packet.upload_manifest != _identity(upload_manifest.canonical_bytes()):
        raise AwsTrainingBoundaryError("compute packet upload manifest identity changed")
    if receipt.compute_packet != _identity(compute_packet.canonical_bytes()):
        raise AwsTrainingBoundaryError("staging receipt compute packet identity changed")
    if receipt.resource_plan != compute_packet.resource_plan:
        raise AwsTrainingBoundaryError("staging receipt resource plan identity changed")
    if receipt.upload_manifest != compute_packet.upload_manifest:
        raise AwsTrainingBoundaryError("staging receipt upload manifest identity changed")
    if receipt.bucket_name != resource_plan.bucket_name:
        raise AwsTrainingBoundaryError("staging receipt bucket identity changed")
    expected_repository = (
        f"{compute_packet.account_id}.dkr.ecr.us-east-1.amazonaws.com/"
        "warehouse-vpc/p4-016-training@"
    )
    if not receipt.ecr_image_uri.startswith(expected_repository):
        raise AwsTrainingBoundaryError("staging receipt ECR account changed")
    if (
        compute_packet.current_facts.observed_attributable_spend_cents
        + receipt.observed_staging_cost_cents
        > compute_packet.cumulative_budget_ceiling_cents
    ):
        raise AwsTrainingBoundaryError("staging receipt exceeds the compute budget")
    if (
        compute_packet.current_facts.applicable_credit_remaining_cents
        - compute_packet.protected_credit_reserve_cents
        < receipt.observed_staging_cost_cents
    ):
        raise AwsTrainingBoundaryError("staging receipt consumes protected credit")
    if receipt.staged_object_count != upload_manifest.total_objects:
        raise AwsTrainingBoundaryError("staging receipt object count changed")
    if receipt.staged_bytes != upload_manifest.total_bytes:
        raise AwsTrainingBoundaryError("staging receipt staged-byte count changed")
    if tuple(item.shard_id for item in receipt_shards) != tuple(
        item.shard_id for item in receipt.object_receipt_shards
    ):
        raise AwsTrainingBoundaryError("staging receipt shard ordering changed")
    for shard, reference in zip(receipt_shards, receipt.object_receipt_shards, strict=True):
        if _identity(shard.canonical_bytes()) != reference.artifact:
            raise AwsTrainingBoundaryError("staging receipt shard identity changed")
    actual = tuple(item for shard in receipt_shards for item in shard.entries)
    expected_by_key = {item.s3_key: item.blob for item in expected}
    actual_by_key = {item.key: item for item in actual}
    if set(expected_by_key) != set(actual_by_key) or len(actual) != len(actual_by_key):
        raise AwsTrainingBoundaryError("staging receipt keys do not match the upload manifest")
    if any(
        actual_by_key[key].bucket != resource_plan.bucket_name or actual_by_key[key].blob != blob
        for key, blob in expected_by_key.items()
    ):
        raise AwsTrainingBoundaryError("staging receipt object version changed")


def _admission_time(now: datetime) -> datetime:
    try:
        return require_utc_datetime(now)
    except (TypeError, ValueError) as error:
        raise AwsTrainingBoundaryError("AWS admission time must be timezone-aware") from error


def admit_gate(approval: ApprovalDecisionV1, *, expected_gate: str, now: datetime) -> None:
    admitted_at = _admission_time(now)
    if approval.gate != expected_gate or approval.decision is not GateDecision.APPROVED:
        raise AwsTrainingBoundaryError(f"{expected_gate} is not approved")
    if (
        approval.decided_at is None
        or approval.expires_at is None
        or admitted_at < approval.decided_at
        or admitted_at >= approval.expires_at
    ):
        raise AwsTrainingBoundaryError(f"{expected_gate} approval expired")


def build_sagemaker_training_request_template(
    packet: P4016TrainingJobPacketV1, *, action: P4016CudaActionV1, now: datetime
) -> P4016SageMakerRequestTemplateV1:
    """Render the reviewed request shape without independently authorizing it.

    The container entrypoint exists, but this template alone has not admitted
    the immutable staging receipt.  Only a purpose-specific submission builder
    can turn the same shape into a one-job authorized request.
    """

    admitted_at = _admission_time(now)
    admit_gate(packet.compute_approval, expected_gate="G4-COMPUTE", now=now)
    admit_gate(packet.training_approval, expected_gate="G4-TRAIN", now=now)
    if (
        admitted_at < packet.current_facts.observed_at
        or (admitted_at - packet.current_facts.observed_at).total_seconds()
        > packet.facts_max_age_seconds
    ):
        raise AwsTrainingBoundaryError("AWS price, quota, credit, or spend facts are stale")
    action_bytes = action.canonical_bytes()
    if _identity(action_bytes) != packet.cuda_action:
        raise AwsTrainingBoundaryError("training packet CUDA action identity changed")
    if action.package_manifest != packet.package_manifest:
        raise AwsTrainingBoundaryError("training packet package identity changed")
    if not hmac.compare_digest(
        action.partial_label_policy_sha256, packet.partial_label_policy_sha256
    ):
        raise AwsTrainingBoundaryError("training packet and CUDA policy disagree")
    container_purpose = (
        "CUDA_RESUME_QUALIFICATION"
        if packet.purpose is TrainingJobPurpose.RESUME_QUALIFICATION
        else packet.purpose.value
    )
    request: dict[str, Any] = {
        "TrainingJobName": packet.training_job_name,
        "AlgorithmSpecification": {
            "TrainingImage": packet.image_uri,
            "TrainingInputMode": packet.input_mode,
            "ContainerArguments": [
                "run-training",
                "--action",
                "/opt/ml/input/data/control/cuda-action.json",
                "--package-manifest",
                "/opt/ml/input/data/control/package-manifest.json",
                "--package-root",
                "/opt/ml/input/data/training",
                "--purpose",
                container_purpose,
                "--seed",
                str(packet.seed),
                "--attempt",
                str(packet.attempt),
            ],
        },
        "RoleArn": packet.role_arn,
        "InputDataConfig": [
            {
                "ChannelName": "training",
                "DataSource": {
                    "S3DataSource": {
                        "S3DataType": "S3Prefix",
                        "S3Uri": packet.input_s3_uri,
                        "S3DataDistributionType": packet.data_distribution,
                    }
                },
                "InputMode": packet.input_mode,
            },
            {
                "ChannelName": "control",
                "DataSource": {
                    "S3DataSource": {
                        "S3DataType": "S3Prefix",
                        "S3Uri": packet.control_s3_uri,
                        "S3DataDistributionType": packet.data_distribution,
                    }
                },
                "InputMode": packet.input_mode,
            },
        ],
        "OutputDataConfig": {"S3OutputPath": packet.output_s3_uri},
        "ResourceConfig": {
            "InstanceType": packet.instance_type,
            "InstanceCount": packet.instance_count,
            "VolumeSizeInGB": packet.volume_size_gib,
        },
        "StoppingCondition": {"MaxRuntimeInSeconds": packet.maximum_runtime_seconds},
        "EnableNetworkIsolation": packet.network_isolation,
        "EnableInterContainerTrafficEncryption": True,
        "EnableManagedSpotTraining": packet.payment_mode is PaymentMode.MANAGED_SPOT,
        "CheckpointConfig": {"S3Uri": packet.checkpoint_s3_uri, "LocalPath": "/opt/ml/checkpoints"},
        "Tags": [
            {"Key": "warehouse-vpc:phase", "Value": "phase-4"},
            {"Key": "warehouse-vpc:ticket", "Value": "p4-016"},
            {"Key": "warehouse-vpc:compute-packet", "Value": packet.compute_packet.sha256},
            {"Key": "warehouse-vpc:training-packet", "Value": packet.content_digest},
        ],
    }
    if packet.payment_mode is PaymentMode.MANAGED_SPOT:
        request["StoppingCondition"]["MaxWaitTimeInSeconds"] = packet.maximum_wait_seconds
    return P4016SageMakerRequestTemplateV1(
        training_packet=_identity(packet.canonical_bytes()),
        create_training_job=cast(dict[str, JsonValue], request),
    )


def _admit_sagemaker_training_submission(
    *,
    packet: P4016TrainingJobPacketV1,
    action: P4016CudaActionV1,
    entrypoint: P4016CudaEntrypointContractV1,
    compute_packet: P4016ComputeStagingPacketV1,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    upload_shards: tuple[UploadManifestShardV1, ...],
    staging_receipt: P4016StagingReceiptV1,
    staging_receipt_shards: tuple[StagingReceiptShardV1, ...],
    package_manifest: P4016CudaPackageManifestV1,
    package_shards: tuple[CudaPackageShardV1, ...],
    now: datetime,
    expected_purpose: TrainingJobPurpose,
    expected_payment_mode: PaymentMode,
    allowed_attempts: frozenset[int],
) -> tuple[
    P4016SageMakerRequestTemplateV1,
    CanonicalRecordIdentity,
    CanonicalRecordIdentity,
    CanonicalRecordIdentity,
    CanonicalRecordIdentity,
]:
    """Repeat the shared checks required by an exact training submission."""

    admitted_at = _admission_time(now)
    if (
        packet.purpose is not expected_purpose
        or packet.payment_mode is not expected_payment_mode
        or packet.attempt not in allowed_attempts
    ):
        raise AwsTrainingBoundaryError(
            f"only the bounded on-demand {expected_purpose.value} request is submittable"
        )
    try:
        packet = P4016TrainingJobPacketV1.model_validate(packet.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise AwsTrainingBoundaryError("training job packet is invalid") from error
    admit_staging_receipt(
        compute_packet=compute_packet,
        resource_plan=resource_plan,
        upload_manifest=upload_manifest,
        upload_shards=upload_shards,
        receipt=staging_receipt,
        receipt_shards=staging_receipt_shards,
    )
    if admitted_at < staging_receipt.staged_at:
        raise AwsTrainingBoundaryError("staging receipt is from the future")
    expected_entrypoint = P4016CudaEntrypointContractV1()
    expected_container_purpose = (
        "CUDA_RESUME_QUALIFICATION"
        if expected_purpose is TrainingJobPurpose.RESUME_QUALIFICATION
        else expected_purpose.value
    )
    if (
        entrypoint != expected_entrypoint
        or expected_container_purpose not in entrypoint.supported_purposes
        or (
            expected_purpose is TrainingJobPurpose.CANDIDATE_ATTEMPT
            and not entrypoint.candidate_training_supported
        )
    ):
        raise AwsTrainingBoundaryError("container training entrypoint is not current")
    compute_identity = _identity(compute_packet.canonical_bytes())
    receipt_identity = _identity(staging_receipt.canonical_bytes())
    action_identity = _identity(action.canonical_bytes())
    package_identity = _identity(package_manifest.canonical_bytes())
    if (
        packet.compute_packet != compute_identity
        or staging_receipt.compute_packet != compute_identity
    ):
        raise AwsTrainingBoundaryError("training request compute packet identity changed")
    if packet.staging_receipt != receipt_identity:
        raise AwsTrainingBoundaryError("training request staging receipt identity changed")
    if (
        packet.cuda_action != action_identity
        or upload_manifest.cuda_action != action_identity
        or compute_packet.cuda_action != action_identity
    ):
        raise AwsTrainingBoundaryError("training request CUDA action identity changed")
    if (
        action.repository_commit != compute_packet.repository_commit
        or action.container_build != compute_packet.container_build
    ):
        raise AwsTrainingBoundaryError("training request container provenance changed")
    if (
        packet.package_manifest != package_identity
        or action.package_manifest != package_identity
        or upload_manifest.package_manifest != package_identity
    ):
        raise AwsTrainingBoundaryError("training request package identity changed")
    if packet.image_uri != staging_receipt.ecr_image_uri:
        raise AwsTrainingBoundaryError("training request image is not the staged image")
    if packet.compute_approval != compute_packet.approval:
        raise AwsTrainingBoundaryError("training request compute approval changed")
    if packet.protected_credit_reserve_cents != compute_packet.protected_credit_reserve_cents:
        raise AwsTrainingBoundaryError("training request protected credit reserve changed")
    if packet.current_facts.account_id != compute_packet.account_id:
        raise AwsTrainingBoundaryError("training request account changed")
    total_authorized_cost = (
        packet.current_facts.observed_attributable_spend_cents
        + staging_receipt.observed_staging_cost_cents
        + packet.next_attempt_on_demand_reservation_cents
    )
    if total_authorized_cost > packet.cumulative_budget_ceiling_cents:
        raise AwsTrainingBoundaryError("training request exceeds the cumulative budget")
    credit_after_reserve = (
        packet.current_facts.applicable_credit_remaining_cents
        - packet.protected_credit_reserve_cents
    )
    if (
        staging_receipt.observed_staging_cost_cents
        + packet.next_attempt_on_demand_reservation_cents
        > credit_after_reserve
    ):
        raise AwsTrainingBoundaryError("training request would consume protected credit")

    entries = validate_cuda_package_inventory(package_manifest, package_shards)
    entry_by_role = {item.role: item for item in entries}
    membership = entry_by_role.get(CudaPackageRole.MEMBERSHIP)
    supervision = entry_by_role.get(CudaPackageRole.SUPERVISION)
    if membership is None or supervision is None:
        raise AwsTrainingBoundaryError("training package control identities are incomplete")
    expected_membership = CanonicalRecordIdentity(
        sha256=membership.blob.sha256, byte_size=membership.blob.byte_size
    )
    expected_supervision = CanonicalRecordIdentity(
        sha256=supervision.blob.sha256, byte_size=supervision.blob.byte_size
    )
    if packet.membership != expected_membership or packet.supervision != expected_supervision:
        raise AwsTrainingBoundaryError("training package supervision identities changed")

    template = build_sagemaker_training_request_template(packet, action=action, now=now)
    if template.unresolved_prerequisites or template.submission_authorized:
        raise AwsTrainingBoundaryError("review request template escaped its authority boundary")
    return template, compute_identity, receipt_identity, package_identity, action_identity


def build_sagemaker_training_submission(
    *,
    packet: P4016TrainingJobPacketV1,
    action: P4016CudaActionV1,
    entrypoint: P4016CudaEntrypointContractV1,
    compute_packet: P4016ComputeStagingPacketV1,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    upload_shards: tuple[UploadManifestShardV1, ...],
    staging_receipt: P4016StagingReceiptV1,
    staging_receipt_shards: tuple[StagingReceiptShardV1, ...],
    package_manifest: P4016CudaPackageManifestV1,
    package_shards: tuple[CudaPackageShardV1, ...],
    now: datetime,
) -> P4016SageMakerSubmissionV1:
    """Authorize one exact smoke request without calling AWS."""

    template, compute_identity, receipt_identity, package_identity, action_identity = (
        _admit_sagemaker_training_submission(
            packet=packet,
            action=action,
            entrypoint=entrypoint,
            compute_packet=compute_packet,
            resource_plan=resource_plan,
            upload_manifest=upload_manifest,
            upload_shards=upload_shards,
            staging_receipt=staging_receipt,
            staging_receipt_shards=staging_receipt_shards,
            package_manifest=package_manifest,
            package_shards=package_shards,
            now=now,
            expected_purpose=TrainingJobPurpose.CUDA_SMOKE,
            expected_payment_mode=PaymentMode.ON_DEMAND,
            allowed_attempts=frozenset({1, 2}),
        )
    )
    return P4016SageMakerSubmissionV1(
        training_packet=_identity(packet.canonical_bytes()),
        compute_packet=compute_identity,
        staging_receipt=receipt_identity,
        package_manifest=package_identity,
        cuda_action=action_identity,
        entrypoint=_identity(entrypoint.canonical_bytes()),
        create_training_job=template.create_training_job,
    )


def build_sagemaker_resume_qualification_submission(
    *,
    packet: P4016TrainingJobPacketV1,
    action: P4016CudaActionV1,
    entrypoint: P4016CudaEntrypointContractV1,
    compute_packet: P4016ComputeStagingPacketV1,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    upload_shards: tuple[UploadManifestShardV1, ...],
    staging_receipt: P4016StagingReceiptV1,
    staging_receipt_shards: tuple[StagingReceiptShardV1, ...],
    package_manifest: P4016CudaPackageManifestV1,
    package_shards: tuple[CudaPackageShardV1, ...],
    now: datetime,
) -> P4016SageMakerResumeQualificationSubmissionV1:
    """Authorize one exact resume-qualification request without calling AWS."""

    template, compute_identity, receipt_identity, package_identity, action_identity = (
        _admit_sagemaker_training_submission(
            packet=packet,
            action=action,
            entrypoint=entrypoint,
            compute_packet=compute_packet,
            resource_plan=resource_plan,
            upload_manifest=upload_manifest,
            upload_shards=upload_shards,
            staging_receipt=staging_receipt,
            staging_receipt_shards=staging_receipt_shards,
            package_manifest=package_manifest,
            package_shards=package_shards,
            now=now,
            expected_purpose=TrainingJobPurpose.RESUME_QUALIFICATION,
            expected_payment_mode=PaymentMode.ON_DEMAND,
            allowed_attempts=frozenset({1}),
        )
    )
    return P4016SageMakerResumeQualificationSubmissionV1(
        training_packet=_identity(packet.canonical_bytes()),
        compute_packet=compute_identity,
        staging_receipt=receipt_identity,
        package_manifest=package_identity,
        cuda_action=action_identity,
        entrypoint=_identity(entrypoint.canonical_bytes()),
        create_training_job=template.create_training_job,
    )


def build_sagemaker_candidate_submission(
    *,
    packet: P4016TrainingJobPacketV1,
    action: P4016CudaActionV1,
    entrypoint: P4016CudaEntrypointContractV1,
    compute_packet: P4016ComputeStagingPacketV1,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    upload_shards: tuple[UploadManifestShardV1, ...],
    staging_receipt: P4016StagingReceiptV1,
    staging_receipt_shards: tuple[StagingReceiptShardV1, ...],
    package_manifest: P4016CudaPackageManifestV1,
    package_shards: tuple[CudaPackageShardV1, ...],
    now: datetime,
) -> P4016SageMakerCandidateSubmissionV1:
    """Authorize one exact Managed Spot candidate attempt without calling AWS."""

    template, compute_identity, receipt_identity, package_identity, action_identity = (
        _admit_sagemaker_training_submission(
            packet=packet,
            action=action,
            entrypoint=entrypoint,
            compute_packet=compute_packet,
            resource_plan=resource_plan,
            upload_manifest=upload_manifest,
            upload_shards=upload_shards,
            staging_receipt=staging_receipt,
            staging_receipt_shards=staging_receipt_shards,
            package_manifest=package_manifest,
            package_shards=package_shards,
            now=now,
            expected_purpose=TrainingJobPurpose.CANDIDATE_ATTEMPT,
            expected_payment_mode=PaymentMode.MANAGED_SPOT,
            allowed_attempts=frozenset(range(1, 13)),
        )
    )
    return P4016SageMakerCandidateSubmissionV1(
        training_packet=_identity(packet.canonical_bytes()),
        compute_packet=compute_identity,
        staging_receipt=receipt_identity,
        package_manifest=package_identity,
        cuda_action=action_identity,
        entrypoint=_identity(entrypoint.canonical_bytes()),
        create_training_job=template.create_training_job,
    )


def build_sagemaker_preflight_submission(
    *,
    packet: P4016SageMakerPreflightPacketV1,
    action: P4016CudaActionV1,
    compute_packet: P4016ComputeStagingPacketV1,
    resource_plan: AwsTrainingResourcePlanV1,
    upload_manifest: P4016UploadManifestV1,
    upload_shards: tuple[UploadManifestShardV1, ...],
    staging_receipt: P4016StagingReceiptV1,
    staging_receipt_shards: tuple[StagingReceiptShardV1, ...],
    package_manifest: P4016CudaPackageManifestV1,
    package_shards: tuple[CudaPackageShardV1, ...],
    now: datetime,
) -> P4016SageMakerPreflightSubmissionV1:
    """Authorize one exact no-training managed-runtime compatibility job."""

    admitted_at = _admission_time(now)
    try:
        packet = P4016SageMakerPreflightPacketV1.model_validate(packet.model_dump(mode="python"))
    except (AttributeError, TypeError, ValueError) as error:
        raise AwsTrainingBoundaryError("SageMaker preflight packet is invalid") from error
    admit_gate(packet.compute_approval, expected_gate="G4-COMPUTE", now=now)
    if (
        admitted_at < packet.current_facts.observed_at
        or (admitted_at - packet.current_facts.observed_at).total_seconds()
        > packet.facts_max_age_seconds
    ):
        raise AwsTrainingBoundaryError("AWS price, quota, credit, or spend facts are stale")
    admit_staging_receipt(
        compute_packet=compute_packet,
        resource_plan=resource_plan,
        upload_manifest=upload_manifest,
        upload_shards=upload_shards,
        receipt=staging_receipt,
        receipt_shards=staging_receipt_shards,
    )
    if admitted_at < staging_receipt.staged_at:
        raise AwsTrainingBoundaryError("staging receipt is from the future")

    compute_identity = _identity(compute_packet.canonical_bytes())
    receipt_identity = _identity(staging_receipt.canonical_bytes())
    action_identity = _identity(action.canonical_bytes())
    package_identity = _identity(package_manifest.canonical_bytes())
    if (
        packet.compute_packet != compute_identity
        or staging_receipt.compute_packet != compute_identity
    ):
        raise AwsTrainingBoundaryError("preflight compute packet identity changed")
    if packet.staging_receipt != receipt_identity:
        raise AwsTrainingBoundaryError("preflight staging receipt identity changed")
    if (
        packet.cuda_action != action_identity
        or upload_manifest.cuda_action != action_identity
        or compute_packet.cuda_action != action_identity
    ):
        raise AwsTrainingBoundaryError("preflight CUDA action identity changed")
    if (
        action.repository_commit != compute_packet.repository_commit
        or action.container_build != compute_packet.container_build
    ):
        raise AwsTrainingBoundaryError("preflight container provenance changed")
    if (
        packet.package_manifest != package_identity
        or action.package_manifest != package_identity
        or upload_manifest.package_manifest != package_identity
    ):
        raise AwsTrainingBoundaryError("preflight package identity changed")
    if packet.image_uri != staging_receipt.ecr_image_uri:
        raise AwsTrainingBoundaryError("preflight image is not the staged image")
    if packet.compute_approval != compute_packet.approval:
        raise AwsTrainingBoundaryError("preflight compute approval changed")
    if packet.protected_credit_reserve_cents != compute_packet.protected_credit_reserve_cents:
        raise AwsTrainingBoundaryError("preflight protected credit reserve changed")
    if packet.current_facts.account_id != compute_packet.account_id:
        raise AwsTrainingBoundaryError("preflight account changed")
    if (
        packet.current_facts.observed_attributable_spend_cents
        + staging_receipt.observed_staging_cost_cents
        + packet.next_job_on_demand_reservation_cents
        > packet.cumulative_budget_ceiling_cents
    ):
        raise AwsTrainingBoundaryError("preflight exceeds the cumulative budget")
    if (
        staging_receipt.observed_staging_cost_cents + packet.next_job_on_demand_reservation_cents
        > packet.current_facts.applicable_credit_remaining_cents
        - packet.protected_credit_reserve_cents
    ):
        raise AwsTrainingBoundaryError("preflight would consume protected credit")
    validate_cuda_package_inventory(package_manifest, package_shards)

    preflight_identity = _identity(packet.canonical_bytes())
    return P4016SageMakerPreflightSubmissionV1(
        preflight_packet=preflight_identity,
        compute_packet=compute_identity,
        staging_receipt=receipt_identity,
        package_manifest=package_identity,
        cuda_action=action_identity,
        preflight_packet_record=packet,
        staging_receipt_record=staging_receipt,
    )


def parse_canonical_compute_packet(raw: bytes | str) -> P4016ComputeStagingPacketV1:
    value = parse_json_strict(raw, max_bytes=256 * 1024)
    try:
        packet = P4016ComputeStagingPacketV1.model_validate(value)
    except (TypeError, ValueError) as error:
        raise AwsTrainingBoundaryError("compute/staging packet is invalid") from error
    supplied = raw.encode("utf-8") if isinstance(raw, str) else raw
    if not hmac.compare_digest(supplied, packet.canonical_bytes()):
        raise AwsTrainingBoundaryError("compute/staging packet is not canonical")
    return packet


__all__ = [
    "ApprovalDecisionV1",
    "AwsCurrentFactsV1",
    "AwsTrainingBoundaryError",
    "AwsTrainingResourcePlanV1",
    "GateDecision",
    "P4016ComputeStagingPacketV1",
    "P4016SageMakerCandidateSubmissionV1",
    "P4016SageMakerPreflightPacketV1",
    "P4016SageMakerPreflightSubmissionV1",
    "P4016SageMakerRequestTemplateV1",
    "P4016SageMakerResumeQualificationSubmissionV1",
    "P4016SageMakerSubmissionV1",
    "P4016StagingReceiptV1",
    "P4016TrainingJobPacketV1",
    "P4016UploadManifestV1",
    "PaymentMode",
    "StagedObjectV1",
    "StagingReceiptShardV1",
    "TrainingJobPurpose",
    "UploadManifestShardV1",
    "UploadObjectV1",
    "UploadSourceKind",
    "admit_cloudformation_template",
    "admit_gate",
    "admit_staging_receipt",
    "build_aws_resource_plan",
    "build_compute_staging_packet",
    "build_sagemaker_candidate_submission",
    "build_sagemaker_preflight_submission",
    "build_sagemaker_resume_qualification_submission",
    "build_sagemaker_training_request_template",
    "build_sagemaker_training_submission",
    "build_upload_manifest",
    "parse_canonical_compute_packet",
    "validate_upload_manifest",
]
