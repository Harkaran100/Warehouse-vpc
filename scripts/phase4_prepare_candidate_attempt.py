#!/usr/bin/env python3
"""Prepare one exact P4-016 Managed Spot candidate attempt without calling AWS."""

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.phase4_prepare_aws_training import _persist_once, _read_canonical
from warehouse_vpc.modeling.aws_training import (
    ApprovalDecisionV1,
    AwsTrainingResourcePlanV1,
    GateDecision,
    P4016ComputeStagingPacketV1,
    P4016SageMakerCandidateSubmissionV1,
    P4016StagingReceiptV1,
    P4016TrainingJobPacketV1,
    P4016UploadManifestV1,
    PaymentMode,
    StagingReceiptShardV1,
    TrainingJobPurpose,
    UploadManifestShardV1,
    build_sagemaker_candidate_submission,
)
from warehouse_vpc.modeling.cuda_execution import P4016CudaEntrypointContractV1
from warehouse_vpc.modeling.cuda_training import (
    CudaPackageRole,
    CudaPackageShardV1,
    P4016CudaActionV1,
    P4016CudaPackageManifestV1,
    validate_cuda_package_inventory,
)
from warehouse_vpc.modeling.curation import current_source_aware_curation_policy_sha256
from warehouse_vpc.modeling.manifests import CanonicalRecordIdentity


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Non-submitting P4-016 Managed Spot candidate-attempt preparation"
    )
    parser.add_argument("--preparation-root", type=Path, required=True)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--seed", type=int, choices=(4_016_001, 4_016_002, 4_016_003), required=True)
    parser.add_argument("--attempt", type=int, choices=range(1, 13), required=True)
    parser.add_argument("--training-approval-reference", required=True)
    return parser.parse_args()


def _identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload)
    )


def _prepare(
    *,
    preparation_root: Path,
    package_root: Path,
    seed: int,
    attempt: int,
    training_approval_reference: str,
    now: datetime,
) -> tuple[P4016TrainingJobPacketV1, P4016SageMakerCandidateSubmissionV1]:
    action = _read_canonical(
        preparation_root / "cuda-action.json", P4016CudaActionV1, max_bytes=128 * 1024
    )
    package = _read_canonical(
        preparation_root / "package-manifest.json",
        P4016CudaPackageManifestV1,
        max_bytes=1024 * 1024,
    )
    package_shards = tuple(
        _read_canonical(
            package_root / reference.relative_path,
            CudaPackageShardV1,
            max_bytes=1024 * 1024,
        )
        for reference in package.shards
    )
    entries = validate_cuda_package_inventory(package, package_shards)
    entries_by_role = {entry.role: entry for entry in entries}
    membership = entries_by_role[CudaPackageRole.MEMBERSHIP].blob
    supervision = entries_by_role[CudaPackageRole.SUPERVISION].blob
    compute = _read_canonical(
        preparation_root / "compute-staging-approved.json",
        P4016ComputeStagingPacketV1,
        max_bytes=256 * 1024,
    )
    resource_plan = _read_canonical(
        preparation_root / "resource-plan.json",
        AwsTrainingResourcePlanV1,
        max_bytes=256 * 1024,
    )
    upload = _read_canonical(
        preparation_root / "upload-manifest.json",
        P4016UploadManifestV1,
        max_bytes=1024 * 1024,
    )
    upload_shards = tuple(
        _read_canonical(
            preparation_root / "upload-inventory" / f"{reference.shard_id}.json",
            UploadManifestShardV1,
            max_bytes=1024 * 1024,
        )
        for reference in upload.shards
    )
    receipt = _read_canonical(
        preparation_root / "staging-receipt.json",
        P4016StagingReceiptV1,
        max_bytes=256 * 1024,
    )
    receipt_shards = tuple(
        _read_canonical(
            preparation_root
            / "staging-receipt-inventory"
            / f"{reference.shard_id}.json",
            StagingReceiptShardV1,
            max_bytes=1024 * 1024,
        )
        for reference in receipt.object_receipt_shards
    )
    compute_identity = _identity(compute.canonical_bytes())
    receipt_identity = _identity(receipt.canonical_bytes())
    action_identity = _identity(action.canonical_bytes())
    package_identity = _identity(package.canonical_bytes())
    job_name = f"warehouse-vpc-p4-016-candidate-s{seed}-a{attempt:02d}"
    bucket = resource_plan.bucket_name
    maximum_runtime_seconds = 43_200
    reservation_cents = (
        compute.current_facts.on_demand_price_micro_usd_per_hour * maximum_runtime_seconds
        + 36_000_000
        - 1
    ) // 36_000_000
    training_approval = ApprovalDecisionV1(
        gate="G4-TRAIN",
        decision=GateDecision.APPROVED,
        decided_at=now,
        expires_at=now + timedelta(hours=2),
        approval_reference=training_approval_reference,
    )
    packet = P4016TrainingJobPacketV1(
        compute_packet=compute_identity,
        staging_receipt=receipt_identity,
        cuda_action=action_identity,
        package_manifest=package_identity,
        membership=CanonicalRecordIdentity(
            sha256=membership.sha256, byte_size=membership.byte_size
        ),
        supervision=CanonicalRecordIdentity(
            sha256=supervision.sha256, byte_size=supervision.byte_size
        ),
        partial_label_policy_sha256=action.partial_label_policy_sha256,
        curation_policy_sha256=current_source_aware_curation_policy_sha256(),
        compute_approval=compute.approval,
        training_approval=training_approval,
        current_facts=compute.current_facts,
        purpose=TrainingJobPurpose.CANDIDATE_ATTEMPT,
        payment_mode=PaymentMode.MANAGED_SPOT,
        training_job_name=job_name,
        role_arn=(
            f"arn:aws:iam::{compute.account_id}:role/"
            "warehouse-vpc-p4-016-sagemaker-training"
        ),
        image_uri=receipt.ecr_image_uri,
        input_s3_uri=f"s3://{bucket}/p4-016/input/{package_identity.sha256}/training/",
        control_s3_uri=f"s3://{bucket}/p4-016/control/{action_identity.sha256}/",
        checkpoint_s3_uri=(
            f"s3://{bucket}/p4-016/checkpoints/{compute_identity.sha256}/{job_name}/"
        ),
        output_s3_uri=(
            f"s3://{bucket}/p4-016/output/{compute_identity.sha256}/{job_name}/"
        ),
        maximum_runtime_seconds=maximum_runtime_seconds,
        maximum_wait_seconds=86_400,
        seed=seed,
        attempt=attempt,
        next_attempt_on_demand_reservation_cents=reservation_cents,
        remaining_authorized_cents=(
            compute.cumulative_budget_ceiling_cents
            - compute.current_facts.observed_attributable_spend_cents
        ),
        protected_credit_reserve_cents=compute.protected_credit_reserve_cents,
    )
    submission = build_sagemaker_candidate_submission(
        packet=packet,
        action=action,
        entrypoint=P4016CudaEntrypointContractV1(),
        compute_packet=compute,
        resource_plan=resource_plan,
        upload_manifest=upload,
        upload_shards=upload_shards,
        staging_receipt=receipt,
        staging_receipt_shards=receipt_shards,
        package_manifest=package,
        package_shards=package_shards,
        now=now,
    )
    return packet, submission


def main() -> int:
    arguments = _arguments()
    preparation_root = arguments.preparation_root.resolve(strict=True)
    package_root = arguments.package_root.resolve(strict=True)
    packet, submission = _prepare(
        preparation_root=preparation_root,
        package_root=package_root,
        seed=arguments.seed,
        attempt=arguments.attempt,
        training_approval_reference=arguments.training_approval_reference,
        now=datetime.now(UTC),
    )
    suffix = f"s{arguments.seed}-a{arguments.attempt:02d}"
    _persist_once(
        preparation_root,
        f"candidate-training-packet-{suffix}.json",
        packet.canonical_bytes(),
    )
    _persist_once(
        preparation_root,
        f"candidate-submission-{suffix}.json",
        submission.canonical_bytes(),
    )
    print(
        "P4-016 candidate attempt prepared without AWS submission: "
        f"{submission.content_digest}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
