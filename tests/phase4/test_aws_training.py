from __future__ import annotations

import hashlib
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest
from botocore.session import Session  # type: ignore[import-untyped]
from botocore.validate import ParamValidator  # type: ignore[import-untyped]
from pydantic import ValidationError

from scripts.phase4_prepare_aws_training import _synthesized_template
from warehouse_vpc.contracts.canonical import canonical_bytes, parse_json_strict
from warehouse_vpc.modeling import aws_training
from warehouse_vpc.modeling.aws_training import (
    ApprovalDecisionV1,
    AwsCurrentFactsV1,
    AwsTrainingBoundaryError,
    AwsTrainingResourcePlanV1,
    GateDecision,
    P4016ComputeStagingPacketV1,
    P4016SageMakerPreflightPacketV1,
    P4016StagingReceiptV1,
    P4016TrainingJobPacketV1,
    P4016UploadManifestV1,
    PaymentMode,
    StagedObjectV1,
    StagingReceiptShardV1,
    TrainingJobPurpose,
    UploadManifestShardReferenceV1,
    UploadManifestShardV1,
    UploadObjectV1,
    UploadSourceKind,
    admit_gate,
    admit_staging_receipt,
    build_aws_resource_plan,
    build_compute_staging_packet,
    build_sagemaker_candidate_submission,
    build_sagemaker_preflight_submission,
    build_sagemaker_resume_qualification_submission,
    build_sagemaker_training_request_template,
    build_sagemaker_training_submission,
    parse_canonical_compute_packet,
    validate_upload_manifest,
)
from warehouse_vpc.modeling.cuda_execution import P4016CudaEntrypointContractV1
from warehouse_vpc.modeling.cuda_training import (
    CudaPackageEntryV1,
    CudaPackageRole,
    P4016CudaActionV1,
    P4016CudaContainerBuildV1,
    P4016CudaPackageManifestV1,
)
from warehouse_vpc.modeling.curation import current_source_aware_curation_policy_sha256
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import build_development_v1_supervision_policy

ACCOUNT = "123456789012"
NOW = datetime(2026, 9, 23, 17, 0, tzinfo=UTC)


@cache
def _cloudformation_template() -> bytes:
    return _synthesized_template(Path(__file__).resolve().parents[2], account_id=ACCOUNT)


def test_prepare_aws_training_supports_direct_cli_execution() -> None:
    repository = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        (
            sys.executable,
            repository / "scripts" / "phase4_prepare_aws_training.py",
            "--help",
        ),
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0
    assert "Non-mutating P4-016 AWS training preparation" in result.stdout


def test_prepare_aws_training_exposes_explicit_resume_predecessor_bridge() -> None:
    repository = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        (
            sys.executable,
            repository / "scripts" / "phase4_prepare_aws_training.py",
            "--repository-root",
            repository,
            "--storage-volume",
            repository,
            "package",
            "--help",
        ),
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0
    assert "--resume-predecessor-root" in result.stdout
    assert "--resume-predecessor-attempt" in result.stdout
    assert "--resume-predecessor-target-attempts" in result.stdout
    assert "--resume-predecessor-completed-epochs" in result.stdout


def test_prepare_candidate_attempt_supports_direct_cli_execution() -> None:
    repository = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        (
            sys.executable,
            repository / "scripts" / "phase4_prepare_candidate_attempt.py",
            "--help",
        ),
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0
    assert "Managed Spot candidate-attempt preparation" in result.stdout


def test_prepare_resume_qualification_supports_direct_cli_execution() -> None:
    repository = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        (
            sys.executable,
            repository / "scripts" / "phase4_prepare_resume_qualification.py",
            "--help",
        ),
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0
    assert "Non-mutating P4-016 CUDA resume-qualification preparation" in result.stdout


def _identity(marker: str = "a", byte_size: int = 1) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(sha256=marker * 64, byte_size=byte_size)


def _facts() -> AwsCurrentFactsV1:
    return AwsCurrentFactsV1(
        account_id=ACCOUNT,
        observed_at=NOW,
        on_demand_price_micro_usd_per_hour=1_515_000,
        applicable_credit_remaining_cents=15_597,
        observed_attributable_spend_cents=403,
    )


def _approval(gate: str, *, approved: bool) -> ApprovalDecisionV1:
    if not approved:
        return ApprovalDecisionV1(gate=gate, decision=GateDecision.PENDING)  # type: ignore[arg-type]
    return ApprovalDecisionV1(
        gate=gate,  # type: ignore[arg-type]
        decision=GateDecision.APPROVED,
        decided_at=NOW,
        expires_at=NOW + timedelta(hours=2),
        approval_reference=f"founder-{gate.casefold().replace('-', '')}-approval",
    )


def _compute_packet(*, approved: bool = False) -> P4016ComputeStagingPacketV1:
    staged_bytes = 100
    return P4016ComputeStagingPacketV1(
        approval=_approval("G4-COMPUTE", approved=approved),
        prepared_at=NOW + timedelta(minutes=1),
        repository_commit="a" * 40,
        account_id=ACCOUNT,
        resource_plan=_identity("b"),
        upload_manifest=_identity("c"),
        cuda_action=_identity("d"),
        container_build=_identity("e"),
        local_image_id=f"sha256:{'f' * 64}",
        current_facts=_facts(),
        upload_object_count=10,
        staged_input_bytes=staged_bytes,
        maximum_retained_bytes=(50 * 1024 * 1024 * 1024) + staged_bytes,
        protected_credit_reserve_cents=10_000,
        infrastructure_create_authorized=approved,
        image_push_authorized=approved,
        data_upload_authorized=approved,
        paid_compute_authorized=approved,
    )


def _training_packet(
    *, approved: bool = True, payment_mode: PaymentMode = PaymentMode.ON_DEMAND
) -> P4016TrainingJobPacketV1:
    maximum_runtime = 1_200
    maximum_wait = 1_200
    if payment_mode is PaymentMode.MANAGED_SPOT:
        maximum_runtime = 43_200
        maximum_wait = 86_400
    action = _cuda_action()
    action_bytes = action.canonical_bytes()
    action_identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(action_bytes).hexdigest(), byte_size=len(action_bytes)
    )
    compute_identity = _identity("a")
    job_name = (
        "warehouse-vpc-p4-016-candidate-s4016001-a01"
        if payment_mode is PaymentMode.MANAGED_SPOT
        else "warehouse-vpc-p4-016-smoke-001"
    )
    facts = _facts()
    reservation = (
        facts.on_demand_price_micro_usd_per_hour * maximum_runtime + 36_000_000 - 1
    ) // 36_000_000
    return P4016TrainingJobPacketV1(
        compute_packet=compute_identity,
        staging_receipt=_identity("b"),
        cuda_action=action_identity,
        package_manifest=action.package_manifest,
        membership=_identity("6"),
        supervision=_identity("7"),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
        curation_policy_sha256=current_source_aware_curation_policy_sha256(),
        compute_approval=_approval("G4-COMPUTE", approved=approved),
        training_approval=_approval("G4-TRAIN", approved=approved),
        current_facts=facts,
        purpose=(
            TrainingJobPurpose.CANDIDATE_ATTEMPT
            if payment_mode is PaymentMode.MANAGED_SPOT
            else TrainingJobPurpose.CUDA_SMOKE
        ),
        payment_mode=payment_mode,
        training_job_name=job_name,
        role_arn=f"arn:aws:iam::{ACCOUNT}:role/warehouse-vpc-p4-016-sagemaker-training",
        image_uri=(
            f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/"
            f"warehouse-vpc/p4-016-training@sha256:{'d' * 64}"
        ),
        input_s3_uri=f"s3://warehouse-vpc-p4-016-{ACCOUNT}-us-east-1/p4-016/input/{'e' * 64}/training/",
        control_s3_uri=f"s3://warehouse-vpc-p4-016-{ACCOUNT}-us-east-1/p4-016/control/{action_identity.sha256}/",
        checkpoint_s3_uri=f"s3://warehouse-vpc-p4-016-{ACCOUNT}-us-east-1/p4-016/checkpoints/{compute_identity.sha256}/{job_name}/",
        output_s3_uri=f"s3://warehouse-vpc-p4-016-{ACCOUNT}-us-east-1/p4-016/output/{compute_identity.sha256}/{job_name}/",
        maximum_runtime_seconds=maximum_runtime,
        maximum_wait_seconds=maximum_wait,
        seed=4_016_001,
        attempt=1,
        next_attempt_on_demand_reservation_cents=reservation,
        remaining_authorized_cents=5_597,
        protected_credit_reserve_cents=10_000,
    )


def _cuda_action() -> P4016CudaActionV1:
    return P4016CudaActionV1(
        repository_commit="a" * 40,
        package_manifest=_identity("e"),
        container_build=_identity("f"),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
    )


def test_resource_plan_binds_exact_template_account_and_private_names() -> None:
    template = _cloudformation_template()
    plan = build_aws_resource_plan(account_id=ACCOUNT, cloudformation_template=template)

    assert plan.account_id == ACCOUNT
    assert plan.region == "us-east-1"
    assert plan.bucket_name == f"warehouse-vpc-p4-016-{ACCOUNT}-us-east-1"
    assert plan.cloudformation_template == CanonicalRecordIdentity(
        sha256=hashlib.sha256(template).hexdigest(), byte_size=len(template)
    )
    assert plan.training_job_resource_in_stack is False
    assert plan.vpc_resources_in_stack is False
    assert plan.persistent_compute_in_stack is False

    with pytest.raises(ValidationError, match="bucket identity changed"):
        plan.model_copy(update={"bucket_name": "wrong"}).model_validate(
            plan.model_copy(update={"bucket_name": "wrong"}).model_dump()
        )
    with pytest.raises(AwsTrainingBoundaryError, match="resource set escaped"):
        build_aws_resource_plan(
            account_id=ACCOUNT, cloudformation_template=b'{"Parameters":{},"Resources":{}}'
        )

    changed = parse_json_strict(template, max_bytes=2 * 1024 * 1024)
    assert isinstance(changed, dict)
    resources = changed["Resources"]
    assert isinstance(resources, dict)
    policy = next(
        resource
        for resource in resources.values()
        if isinstance(resource, dict) and resource.get("Type") == "AWS::IAM::Policy"
    )
    properties = policy["Properties"]
    assert isinstance(properties, dict)
    document = properties["PolicyDocument"]
    assert isinstance(document, dict)
    statements = document["Statement"]
    assert isinstance(statements, list)
    cast(dict[str, Any], statements[0])["Resource"] = "*"
    with pytest.raises(AwsTrainingBoundaryError, match="execution policy changed"):
        build_aws_resource_plan(
            account_id=ACCOUNT,
            cloudformation_template=canonical_bytes(changed, max_bytes=2 * 1024 * 1024),
        )


def test_resource_plan_rejects_malformed_training_log_scope() -> None:
    changed = parse_json_strict(_cloudformation_template(), max_bytes=2 * 1024 * 1024)
    assert isinstance(changed, dict)
    resources = changed["Resources"]
    assert isinstance(resources, dict)
    policy = next(
        resource
        for resource in resources.values()
        if isinstance(resource, dict) and resource.get("Type") == "AWS::IAM::Policy"
    )
    properties = policy["Properties"]
    assert isinstance(properties, dict)
    document = properties["PolicyDocument"]
    assert isinstance(document, dict)
    statements = document["Statement"]
    assert isinstance(statements, list)
    log_write = next(
        statement
        for statement in statements
        if isinstance(statement, dict) and statement.get("Sid") == "WriteOnlyTrainingLogs"
    )
    log_write["Resource"] = {
        "Fn::Join": [
            "",
            [
                "arn:",
                {"Ref": "AWS::Partition"},
                (f":logs:us-east-1:{ACCOUNT}:log-group:/aws/sagemaker/TrainingJobs:*:log-stream:*"),
            ],
        ]
    }
    with pytest.raises(AwsTrainingBoundaryError, match="execution policy changed"):
        build_aws_resource_plan(
            account_id=ACCOUNT,
            cloudformation_template=canonical_bytes(changed, max_bytes=2 * 1024 * 1024),
        )


def test_resource_plan_rejects_missing_training_log_group_create_permission() -> None:
    changed = parse_json_strict(_cloudformation_template(), max_bytes=2 * 1024 * 1024)
    assert isinstance(changed, dict)
    resources = changed["Resources"]
    assert isinstance(resources, dict)
    policy = next(
        resource
        for resource in resources.values()
        if isinstance(resource, dict) and resource.get("Type") == "AWS::IAM::Policy"
    )
    properties = policy["Properties"]
    assert isinstance(properties, dict)
    document = properties["PolicyDocument"]
    assert isinstance(document, dict)
    statements = document["Statement"]
    assert isinstance(statements, list)
    document["Statement"] = [
        statement
        for statement in statements
        if not (isinstance(statement, dict) and statement.get("Sid") == "EnsureTrainingLogGroup")
    ]
    with pytest.raises(AwsTrainingBoundaryError, match="execution policy changed"):
        build_aws_resource_plan(
            account_id=ACCOUNT,
            cloudformation_template=canonical_bytes(changed, max_bytes=2 * 1024 * 1024),
        )


def test_compute_packet_is_canonical_non_authorizing_until_exact_gate() -> None:
    packet = _compute_packet()

    assert parse_canonical_compute_packet(packet.canonical_bytes()) == packet
    assert packet.infrastructure_create_authorized is False
    assert packet.image_push_authorized is False
    assert packet.data_upload_authorized is False
    assert packet.paid_compute_authorized is False
    assert packet.training_authorized is False
    with pytest.raises(AwsTrainingBoundaryError, match="not canonical"):
        parse_canonical_compute_packet(b" " + packet.canonical_bytes())

    changed = packet.model_dump(mode="python")
    changed["data_upload_authorized"] = True
    with pytest.raises(ValidationError, match="authority disagrees"):
        P4016ComputeStagingPacketV1.model_validate(changed)

    approved = _compute_packet(approved=True)
    assert approved.infrastructure_create_authorized is True
    assert approved.training_authorized is False


def test_compute_packet_builder_binds_plan_upload_action_image_and_credit_reserve() -> None:
    container = P4016CudaContainerBuildV1(
        dockerfile=BlobIdentity(sha256="8" * 64, byte_size=10, media_type="text/x-dockerfile"),
        dependency_lock=BlobIdentity(sha256="9" * 64, byte_size=11, media_type="application/toml"),
    )
    container_bytes = container.canonical_bytes()
    package = _identity("e")
    action = P4016CudaActionV1(
        repository_commit="a" * 40,
        package_manifest=package,
        container_build=CanonicalRecordIdentity(
            sha256=hashlib.sha256(container_bytes).hexdigest(),
            byte_size=len(container_bytes),
        ),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
    )
    action_bytes = action.canonical_bytes()
    upload = P4016UploadManifestV1(
        package_manifest=package,
        cuda_action=CanonicalRecordIdentity(
            sha256=hashlib.sha256(action_bytes).hexdigest(), byte_size=len(action_bytes)
        ),
        package_prefix=f"p4-016/input/{'e' * 64}/training/",
        control_prefix=f"p4-016/control/{action.content_digest}/",
        total_objects=2,
        total_bytes=24,
        shards=(UploadManifestShardReferenceV1(shard_id="shard-00000", artifact=_identity("1")),),
    )
    plan = build_aws_resource_plan(
        account_id=ACCOUNT, cloudformation_template=_cloudformation_template()
    )

    packet = build_compute_staging_packet(
        repository_commit="a" * 40,
        resource_plan=plan,
        upload_manifest=upload,
        action=action,
        container_build=container,
        local_image_id=f"sha256:{'2' * 64}",
        current_facts=_facts(),
        protected_credit_reserve_cents=10_000,
        prepared_at=NOW + timedelta(minutes=1),
    )

    assert packet.approval.decision is GateDecision.PENDING
    assert packet.upload_object_count == 2
    assert packet.staged_input_bytes == 24
    assert packet.maximum_retained_bytes == (50 * 1024 * 1024 * 1024) + 24
    assert packet.protected_credit_reserve_cents == 10_000
    assert packet.data_upload_authorized is False

    with pytest.raises(ValidationError, match="AWS facts are stale"):
        build_compute_staging_packet(
            repository_commit="a" * 40,
            resource_plan=plan,
            upload_manifest=upload,
            action=action,
            container_build=container,
            local_image_id=f"sha256:{'2' * 64}",
            current_facts=_facts(),
            protected_credit_reserve_cents=10_000,
            prepared_at=NOW + timedelta(hours=2),
        )


def test_gate_admission_rejects_pending_and_expired_authority() -> None:
    with pytest.raises(AwsTrainingBoundaryError, match="not approved"):
        admit_gate(_approval("G4-COMPUTE", approved=False), expected_gate="G4-COMPUTE", now=NOW)
    with pytest.raises(AwsTrainingBoundaryError, match="expired"):
        admit_gate(
            _approval("G4-COMPUTE", approved=True),
            expected_gate="G4-COMPUTE",
            now=NOW + timedelta(hours=3),
        )
    with pytest.raises(AwsTrainingBoundaryError, match="timezone-aware"):
        admit_gate(
            _approval("G4-COMPUTE", approved=True),
            expected_gate="G4-COMPUTE",
            now=NOW.replace(tzinfo=None),
        )


def test_upload_inventory_is_sharded_exact_and_excludes_protected_paths() -> None:
    entries = (
        UploadObjectV1(
            source_kind=UploadSourceKind.PACKAGE_MANIFEST,
            source_relative_path="control/package-manifest.json",
            s3_key=f"p4-016/control/{'c' * 64}/package-manifest.json",
            blob=BlobIdentity(sha256="b" * 64, byte_size=11, media_type="application/json"),
        ),
        UploadObjectV1(
            source_kind=UploadSourceKind.CUDA_ACTION,
            source_relative_path="control/cuda-action.json",
            s3_key=f"p4-016/control/{'c' * 64}/cuda-action.json",
            blob=BlobIdentity(sha256="c" * 64, byte_size=13, media_type="application/json"),
        ),
    )
    shard = UploadManifestShardV1(shard_id="shard-00000", entries=entries)
    shard_bytes = shard.canonical_bytes()
    root = P4016UploadManifestV1(
        package_manifest=_identity("b", 11),
        cuda_action=_identity("c", 13),
        package_prefix=f"p4-016/input/{'b' * 64}/training/",
        control_prefix=f"p4-016/control/{'c' * 64}/",
        total_objects=2,
        total_bytes=24,
        shards=(
            UploadManifestShardReferenceV1(
                shard_id=shard.shard_id,
                artifact=CanonicalRecordIdentity(
                    sha256=hashlib.sha256(shard_bytes).hexdigest(),
                    byte_size=len(shard_bytes),
                ),
            ),
        ),
    )
    assert validate_upload_manifest(root, (shard,)) == tuple(
        sorted(entries, key=lambda item: item.s3_key)
    )
    assert root.blind_final_objects == 0
    assert root.local_absolute_paths == 0

    with pytest.raises(ValidationError, match="protected source scope"):
        UploadObjectV1(
            source_kind=UploadSourceKind.PACKAGE,
            source_relative_path="blind-final/example.jpg",
            s3_key=f"p4-016/input/{'d' * 64}/training/blind-final/example.jpg",
            blob=entries[0].blob,
        )


def test_staging_receipt_requires_versioned_objects_and_digest_image() -> None:
    receipt = P4016StagingReceiptV1(
        compute_packet=_identity("a"),
        upload_manifest=_identity("b"),
        resource_plan=_identity("c"),
        bucket_name=f"warehouse-vpc-p4-016-{ACCOUNT}-us-east-1",
        ecr_image_uri=(
            f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/warehouse-vpc/"
            f"p4-016-training@sha256:{'d' * 64}"
        ),
        ecr_image_digest=f"sha256:{'d' * 64}",
        staged_at=NOW + timedelta(minutes=2),
        staged_object_count=2,
        staged_bytes=24,
        object_receipt_shards=(
            UploadManifestShardReferenceV1(shard_id="shard-00000", artifact=_identity("e")),
        ),
        observed_staging_cost_cents=1,
    )
    assert receipt.teardown_complete is False
    assert receipt.content_digest == hashlib.sha256(receipt.canonical_bytes()).hexdigest()

    changed = receipt.model_dump(mode="python")
    changed["ecr_image_digest"] = f"sha256:{'f' * 64}"
    with pytest.raises(ValidationError, match="URI and digest disagree"):
        P4016StagingReceiptV1.model_validate(changed)


def test_staging_receipt_admission_matches_every_expected_versioned_object() -> None:
    objects = (
        UploadObjectV1(
            source_kind=UploadSourceKind.PACKAGE_MANIFEST,
            source_relative_path="control/package-manifest.json",
            s3_key=f"p4-016/control/{'c' * 64}/package-manifest.json",
            blob=BlobIdentity(sha256="b" * 64, byte_size=11, media_type="application/json"),
        ),
        UploadObjectV1(
            source_kind=UploadSourceKind.CUDA_ACTION,
            source_relative_path="control/cuda-action.json",
            s3_key=f"p4-016/control/{'c' * 64}/cuda-action.json",
            blob=BlobIdentity(sha256="c" * 64, byte_size=13, media_type="application/json"),
        ),
    )
    upload_shard = UploadManifestShardV1(shard_id="shard-00000", entries=objects)
    upload_bytes = upload_shard.canonical_bytes()
    upload = P4016UploadManifestV1(
        package_manifest=_identity("b", 11),
        cuda_action=_identity("c", 13),
        package_prefix=f"p4-016/input/{'b' * 64}/training/",
        control_prefix=f"p4-016/control/{'c' * 64}/",
        total_objects=2,
        total_bytes=24,
        shards=(
            UploadManifestShardReferenceV1(
                shard_id="shard-00000",
                artifact=CanonicalRecordIdentity(
                    sha256=hashlib.sha256(upload_bytes).hexdigest(),
                    byte_size=len(upload_bytes),
                ),
            ),
        ),
    )
    plan = build_aws_resource_plan(
        account_id=ACCOUNT, cloudformation_template=_cloudformation_template()
    )
    values = _compute_packet(approved=True).model_dump(mode="python")
    values.update(
        {
            "resource_plan": CanonicalRecordIdentity(
                sha256=plan.content_digest, byte_size=len(plan.canonical_bytes())
            ),
            "upload_manifest": CanonicalRecordIdentity(
                sha256=upload.content_digest, byte_size=len(upload.canonical_bytes())
            ),
            "upload_object_count": 2,
            "staged_input_bytes": 24,
            "maximum_retained_bytes": (50 * 1024 * 1024 * 1024) + 24,
        }
    )
    compute = P4016ComputeStagingPacketV1.model_validate(values)
    receipt_shard = StagingReceiptShardV1(
        shard_id="shard-00000",
        entries=tuple(
            StagedObjectV1(
                bucket=plan.bucket_name,
                key=item.s3_key,
                version_id=f"version-{index}",
                blob=item.blob,
            )
            for index, item in enumerate(objects, start=1)
        ),
    )
    receipt_shard_bytes = receipt_shard.canonical_bytes()
    receipt = P4016StagingReceiptV1(
        compute_packet=CanonicalRecordIdentity(
            sha256=compute.content_digest, byte_size=len(compute.canonical_bytes())
        ),
        upload_manifest=compute.upload_manifest,
        resource_plan=compute.resource_plan,
        bucket_name=plan.bucket_name,
        ecr_image_uri=(
            f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/warehouse-vpc/"
            f"p4-016-training@sha256:{'d' * 64}"
        ),
        ecr_image_digest=f"sha256:{'d' * 64}",
        staged_at=NOW + timedelta(minutes=2),
        staged_object_count=2,
        staged_bytes=24,
        object_receipt_shards=(
            UploadManifestShardReferenceV1(
                shard_id="shard-00000",
                artifact=CanonicalRecordIdentity(
                    sha256=hashlib.sha256(receipt_shard_bytes).hexdigest(),
                    byte_size=len(receipt_shard_bytes),
                ),
            ),
        ),
        observed_staging_cost_cents=1,
    )

    admit_staging_receipt(
        compute_packet=compute,
        resource_plan=plan,
        upload_manifest=upload,
        upload_shards=(upload_shard,),
        receipt=receipt,
        receipt_shards=(receipt_shard,),
    )

    with pytest.raises(AwsTrainingBoundaryError, match="not approved"):
        admit_staging_receipt(
            compute_packet=_compute_packet(),
            resource_plan=plan,
            upload_manifest=upload,
            upload_shards=(upload_shard,),
            receipt=receipt,
            receipt_shards=(receipt_shard,),
        )

    changed = receipt_shard.model_dump(mode="python")
    changed["entries"][0]["blob"]["sha256"] = "0" * 64
    with pytest.raises(AwsTrainingBoundaryError, match="object version changed"):
        admit_staging_receipt(
            compute_packet=compute,
            resource_plan=plan,
            upload_manifest=upload,
            upload_shards=(upload_shard,),
            receipt=receipt.model_copy(
                update={
                    "object_receipt_shards": (
                        UploadManifestShardReferenceV1(
                            shard_id="shard-00000",
                            artifact=CanonicalRecordIdentity(
                                sha256=hashlib.sha256(
                                    StagingReceiptShardV1.model_validate(changed).canonical_bytes()
                                ).hexdigest(),
                                byte_size=len(
                                    StagingReceiptShardV1.model_validate(changed).canonical_bytes()
                                ),
                            ),
                        ),
                    )
                }
            ),
            receipt_shards=(StagingReceiptShardV1.model_validate(changed),),
        )


def test_request_template_requires_both_current_gates_and_omits_side_services() -> None:
    packet = _training_packet()
    template = build_sagemaker_training_request_template(
        packet, action=_cuda_action(), now=NOW + timedelta(minutes=1)
    )
    request = cast(dict[str, Any], template.create_training_job)

    input_shape = (
        Session().get_service_model("sagemaker").operation_model("CreateTrainingJob").input_shape
    )
    assert input_shape is not None
    validation = ParamValidator().validate(request, input_shape)
    assert not validation.has_errors(), validation.generate_report()
    assert request["EnableNetworkIsolation"] is True
    assert request["EnableManagedSpotTraining"] is False
    assert request["ResourceConfig"] == {
        "InstanceType": "ml.g5.2xlarge",
        "InstanceCount": 1,
        "VolumeSizeInGB": 50,
    }
    assert request["AlgorithmSpecification"]["TrainingImage"].endswith(f"@sha256:{'d' * 64}")
    assert request["AlgorithmSpecification"]["ContainerArguments"][0] == "run-training"
    assert packet.container_entrypoint_ready is True
    assert packet.submission_authorized is False
    assert template.submission_authorized is False
    assert template.unresolved_prerequisites == ()
    for forbidden in (
        "VpcConfig",
        "RetryStrategy",
        "DebugHookConfig",
        "DebugRuleConfigurations",
        "ProfilerConfig",
        "ProfilerRuleConfigurations",
        "TensorBoardOutputConfig",
        "EnableRemoteDebug",
    ):
        assert forbidden not in request

    with pytest.raises(AwsTrainingBoundaryError, match="not approved"):
        build_sagemaker_training_request_template(
            _training_packet(approved=False), action=_cuda_action(), now=NOW
        )
    with pytest.raises(AwsTrainingBoundaryError, match="facts are stale"):
        build_sagemaker_training_request_template(
            packet, action=_cuda_action(), now=NOW + timedelta(minutes=61)
        )
    wrong_action = _cuda_action().model_copy(update={"repository_commit": "b" * 40})
    with pytest.raises(AwsTrainingBoundaryError, match="action identity changed"):
        build_sagemaker_training_request_template(
            packet, action=wrong_action, now=NOW + timedelta(minutes=1)
        )


def test_spot_request_uses_exact_wait_and_invalid_profiles_fail_closed() -> None:
    packet = _training_packet(payment_mode=PaymentMode.MANAGED_SPOT)
    template = build_sagemaker_training_request_template(
        packet, action=_cuda_action(), now=NOW + timedelta(minutes=1)
    )
    request = cast(dict[str, Any], template.create_training_job)
    assert request["EnableManagedSpotTraining"] is True
    assert request["StoppingCondition"] == {
        "MaxRuntimeInSeconds": 43_200,
        "MaxWaitTimeInSeconds": 86_400,
    }

    changed = packet.model_dump(mode="python")
    changed["maximum_wait_seconds"] = 7_201
    with pytest.raises(ValidationError, match="exact bounded wait"):
        P4016TrainingJobPacketV1.model_validate(changed)
    changed = packet.model_dump(mode="python")
    changed["partial_label_policy_sha256"] = "0" * 64
    with pytest.raises(ValidationError, match="policy is stale"):
        P4016TrainingJobPacketV1.model_validate(changed)
    changed = packet.model_dump(mode="python")
    changed["next_attempt_on_demand_reservation_cents"] += 1
    with pytest.raises(ValidationError, match="full on-demand bound"):
        P4016TrainingJobPacketV1.model_validate(changed)


def test_submittable_boundaries_authorize_only_exact_staged_cuda_qualifications(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compute = _compute_packet(approved=True)
    package = P4016CudaPackageManifestV1.model_construct(
        candidate_manifest=_identity("1"),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
        training_samples=1,
        validation_samples=1,
        total_entries=10,
        shards=(),
    )
    package_identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(package.canonical_bytes()).hexdigest(),
        byte_size=len(package.canonical_bytes()),
    )
    action = _cuda_action().model_copy(update={"package_manifest": package_identity})
    action_identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(action.canonical_bytes()).hexdigest(),
        byte_size=len(action.canonical_bytes()),
    )
    compute = compute.model_copy(
        update={
            "cuda_action": action_identity,
            "container_build": action.container_build,
            "repository_commit": action.repository_commit,
        }
    )
    compute_identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(compute.canonical_bytes()).hexdigest(),
        byte_size=len(compute.canonical_bytes()),
    )
    membership_identity = _identity("6", 11)
    supervision_identity = _identity("7", 13)
    entries = (
        CudaPackageEntryV1(
            relative_path="contracts/membership.jsonl",
            role=CudaPackageRole.MEMBERSHIP,
            blob=BlobIdentity(
                sha256=membership_identity.sha256,
                byte_size=membership_identity.byte_size,
                media_type="application/x-ndjson",
            ),
        ),
        CudaPackageEntryV1(
            relative_path="contracts/supervision.jsonl",
            role=CudaPackageRole.SUPERVISION,
            blob=BlobIdentity(
                sha256=supervision_identity.sha256,
                byte_size=supervision_identity.byte_size,
                media_type="application/x-ndjson",
            ),
        ),
    )
    upload = P4016UploadManifestV1.model_construct(
        package_manifest=package_identity,
        cuda_action=action_identity,
        package_prefix=f"p4-016/input/{package_identity.sha256}/training/",
        control_prefix=f"p4-016/control/{action_identity.sha256}/",
        total_objects=1,
        total_bytes=1,
        shards=(),
    )
    plan = AwsTrainingResourcePlanV1.model_construct(
        account_id=ACCOUNT,
        cloudformation_template=_identity("3"),
        bucket_name=f"warehouse-vpc-p4-016-{ACCOUNT}-us-east-1",
    )
    receipt = P4016StagingReceiptV1(
        compute_packet=compute_identity,
        upload_manifest=_identity("2"),
        resource_plan=_identity("3"),
        bucket_name=plan.bucket_name,
        ecr_image_uri=(
            f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/warehouse-vpc/"
            f"p4-016-training@sha256:{'d' * 64}"
        ),
        ecr_image_digest=f"sha256:{'d' * 64}",
        staged_at=NOW + timedelta(minutes=2),
        staged_object_count=1,
        staged_bytes=1,
        object_receipt_shards=(
            UploadManifestShardReferenceV1(shard_id="shard-00000", artifact=_identity("4")),
        ),
        observed_staging_cost_cents=0,
    )
    receipt_identity = CanonicalRecordIdentity(
        sha256=hashlib.sha256(receipt.canonical_bytes()).hexdigest(),
        byte_size=len(receipt.canonical_bytes()),
    )
    job_name = _training_packet().training_job_name
    bucket = f"warehouse-vpc-p4-016-{ACCOUNT}-us-east-1"
    packet = _training_packet().model_copy(
        update={
            "compute_packet": compute_identity,
            "staging_receipt": receipt_identity,
            "cuda_action": action_identity,
            "package_manifest": package_identity,
            "membership": membership_identity,
            "supervision": supervision_identity,
            "compute_approval": compute.approval,
            "current_facts": compute.current_facts,
            "protected_credit_reserve_cents": compute.protected_credit_reserve_cents,
            "image_uri": receipt.ecr_image_uri,
            "input_s3_uri": (f"s3://{bucket}/p4-016/input/{package_identity.sha256}/training/"),
            "control_s3_uri": (f"s3://{bucket}/p4-016/control/{action_identity.sha256}/"),
            "checkpoint_s3_uri": (
                f"s3://{bucket}/p4-016/checkpoints/{compute_identity.sha256}/{job_name}/"
            ),
            "output_s3_uri": (f"s3://{bucket}/p4-016/output/{compute_identity.sha256}/{job_name}/"),
        }
    )
    monkeypatch.setattr(aws_training, "admit_staging_receipt", lambda **_kwargs: None)
    monkeypatch.setattr(aws_training, "validate_cuda_package_inventory", lambda *_args: entries)

    submission = build_sagemaker_training_submission(
        packet=packet,
        action=action,
        entrypoint=P4016CudaEntrypointContractV1(),
        compute_packet=compute,
        resource_plan=plan,
        upload_manifest=upload,
        upload_shards=(),
        staging_receipt=receipt,
        staging_receipt_shards=(),
        package_manifest=package,
        package_shards=(),
        now=NOW + timedelta(minutes=3),
    )

    assert submission.submission_authorized is True
    assert submission.one_training_job_only is True
    assert submission.promotion_authorized is False
    assert submission.deployment_authorized is False

    resume_job_name = "warehouse-vpc-p4-016-resume-001"
    resume_packet = packet.model_copy(
        update={
            "purpose": TrainingJobPurpose.RESUME_QUALIFICATION,
            "training_job_name": resume_job_name,
            "checkpoint_s3_uri": (
                f"s3://{bucket}/p4-016/checkpoints/{compute_identity.sha256}/"
                f"{resume_job_name}/"
            ),
            "output_s3_uri": (
                f"s3://{bucket}/p4-016/output/{compute_identity.sha256}/{resume_job_name}/"
            ),
        }
    )
    resume_submission = build_sagemaker_resume_qualification_submission(
        packet=resume_packet,
        action=action,
        entrypoint=P4016CudaEntrypointContractV1(),
        compute_packet=compute,
        resource_plan=plan,
        upload_manifest=upload,
        upload_shards=(),
        staging_receipt=receipt,
        staging_receipt_shards=(),
        package_manifest=package,
        package_shards=(),
        now=NOW + timedelta(minutes=3),
    )
    resume_request = cast(dict[str, Any], resume_submission.create_training_job)
    input_shape = Session().get_service_model("sagemaker").operation_model(
        "CreateTrainingJob"
    ).input_shape
    assert input_shape is not None
    validation = ParamValidator().validate(resume_request, input_shape)
    assert not validation.has_errors(), validation.generate_report()
    assert resume_submission.purpose == "RESUME_QUALIFICATION"
    assert resume_submission.submission_authorized is True
    assert resume_submission.one_training_job_only is True
    assert resume_submission.candidate_training_authorized is False
    assert resume_submission.promotion_authorized is False
    assert resume_submission.deployment_authorized is False
    assert resume_request["TrainingJobName"] == resume_job_name
    assert resume_request["EnableManagedSpotTraining"] is False
    assert resume_request["StoppingCondition"] == {"MaxRuntimeInSeconds": 1_200}
    assert resume_request["AlgorithmSpecification"]["ContainerArguments"] == [
        "run-training",
        "--action",
        "/opt/ml/input/data/control/cuda-action.json",
        "--package-manifest",
        "/opt/ml/input/data/control/package-manifest.json",
        "--package-root",
        "/opt/ml/input/data/training",
        "--purpose",
        "CUDA_RESUME_QUALIFICATION",
        "--seed",
        "4016001",
        "--attempt",
        "1",
    ]

    with pytest.raises(AwsTrainingBoundaryError, match="CUDA_SMOKE request"):
        build_sagemaker_training_submission(
            packet=resume_packet,
            action=action,
            entrypoint=P4016CudaEntrypointContractV1(),
            compute_packet=compute,
            resource_plan=plan,
            upload_manifest=upload,
            upload_shards=(),
            staging_receipt=receipt,
            staging_receipt_shards=(),
            package_manifest=package,
            package_shards=(),
            now=NOW + timedelta(minutes=3),
        )
    with pytest.raises(AwsTrainingBoundaryError, match="RESUME_QUALIFICATION request"):
        build_sagemaker_resume_qualification_submission(
            packet=packet,
            action=action,
            entrypoint=P4016CudaEntrypointContractV1(),
            compute_packet=compute,
            resource_plan=plan,
            upload_manifest=upload,
            upload_shards=(),
            staging_receipt=receipt,
            staging_receipt_shards=(),
            package_manifest=package,
            package_shards=(),
            now=NOW + timedelta(minutes=3),
        )
    candidate_job_name = "warehouse-vpc-p4-016-candidate-s4016001-a01"
    candidate_packet = _training_packet(payment_mode=PaymentMode.MANAGED_SPOT).model_copy(
        update={
            "compute_packet": compute_identity,
            "staging_receipt": receipt_identity,
            "cuda_action": action_identity,
            "package_manifest": package_identity,
            "membership": membership_identity,
            "supervision": supervision_identity,
            "compute_approval": compute.approval,
            "current_facts": compute.current_facts,
            "protected_credit_reserve_cents": compute.protected_credit_reserve_cents,
            "image_uri": receipt.ecr_image_uri,
            "input_s3_uri": (
                f"s3://{bucket}/p4-016/input/{package_identity.sha256}/training/"
            ),
            "control_s3_uri": f"s3://{bucket}/p4-016/control/{action_identity.sha256}/",
            "checkpoint_s3_uri": (
                f"s3://{bucket}/p4-016/checkpoints/{compute_identity.sha256}/"
                f"{candidate_job_name}/"
            ),
            "output_s3_uri": (
                f"s3://{bucket}/p4-016/output/{compute_identity.sha256}/"
                f"{candidate_job_name}/"
            ),
        }
    )
    candidate_submission = build_sagemaker_candidate_submission(
        packet=candidate_packet,
        action=action,
        entrypoint=P4016CudaEntrypointContractV1(),
        compute_packet=compute,
        resource_plan=plan,
        upload_manifest=upload,
        upload_shards=(),
        staging_receipt=receipt,
        staging_receipt_shards=(),
        package_manifest=package,
        package_shards=(),
        now=NOW + timedelta(minutes=3),
    )
    candidate_request = cast(dict[str, Any], candidate_submission.create_training_job)
    validation = ParamValidator().validate(candidate_request, input_shape)
    assert not validation.has_errors(), validation.generate_report()
    assert candidate_submission.candidate_training_authorized is True
    assert candidate_submission.candidate_selection_authorized is False
    assert candidate_request["EnableManagedSpotTraining"] is True
    assert candidate_request["StoppingCondition"] == {
        "MaxRuntimeInSeconds": 43_200,
        "MaxWaitTimeInSeconds": 86_400,
    }
    assert candidate_request["AlgorithmSpecification"]["ContainerArguments"][-6:] == [
        "--purpose",
        "CANDIDATE_ATTEMPT",
        "--seed",
        "4016001",
        "--attempt",
        "1",
    ]
    altered_values = packet.model_dump(mode="python")
    altered_values["input_s3_uri"] = f"s3://{bucket}/p4-016/input/{'0' * 64}/training/"
    with pytest.raises(ValidationError, match="S3 identities changed"):
        P4016TrainingJobPacketV1.model_validate(altered_values)

    preflight_job_name = "warehouse-vpc-p4-016-preflight-001"
    reservation = (
        compute.current_facts.on_demand_price_micro_usd_per_hour * 600 + 36_000_000 - 1
    ) // 36_000_000
    preflight = P4016SageMakerPreflightPacketV1(
        compute_packet=compute_identity,
        staging_receipt=receipt_identity,
        cuda_action=action_identity,
        package_manifest=package_identity,
        compute_approval=compute.approval,
        current_facts=compute.current_facts,
        training_job_name=preflight_job_name,
        role_arn=f"arn:aws:iam::{ACCOUNT}:role/warehouse-vpc-p4-016-sagemaker-training",
        image_uri=receipt.ecr_image_uri,
        input_s3_uri=(f"s3://{bucket}/p4-016/input/{package_identity.sha256}/training/"),
        control_s3_uri=(f"s3://{bucket}/p4-016/control/{action_identity.sha256}/"),
        checkpoint_s3_uri=(
            f"s3://{bucket}/p4-016/checkpoints/{compute_identity.sha256}/{preflight_job_name}/"
        ),
        output_s3_uri=(
            f"s3://{bucket}/p4-016/output/{compute_identity.sha256}/{preflight_job_name}/"
        ),
        next_job_on_demand_reservation_cents=reservation,
        remaining_authorized_cents=(
            6_000 - compute.current_facts.observed_attributable_spend_cents
        ),
        protected_credit_reserve_cents=compute.protected_credit_reserve_cents,
    )
    preflight_submission = build_sagemaker_preflight_submission(
        packet=preflight,
        action=action,
        compute_packet=compute,
        resource_plan=plan,
        upload_manifest=upload,
        upload_shards=(),
        staging_receipt=receipt,
        staging_receipt_shards=(),
        package_manifest=package,
        package_shards=(),
        now=NOW + timedelta(minutes=3),
    )
    preflight_request = cast(dict[str, Any], preflight_submission.to_aws_request())
    input_shape = (
        Session().get_service_model("sagemaker").operation_model("CreateTrainingJob").input_shape
    )
    assert input_shape is not None
    validation = ParamValidator().validate(preflight_request, input_shape)
    assert not validation.has_errors(), validation.generate_report()
    assert preflight_submission.no_training is True
    assert preflight_submission.training_authorized is False
    assert preflight_request["AlgorithmSpecification"]["ContainerArguments"] == [
        "sagemaker-preflight",
        "--action",
        "/opt/ml/input/data/control/cuda-action.json",
        "--package-manifest",
        "/opt/ml/input/data/control/package-manifest.json",
        "--package-root",
        "/opt/ml/input/data/training",
    ]
    assert preflight_request["StoppingCondition"] == {"MaxRuntimeInSeconds": 600}
    assert preflight_request["EnableManagedSpotTraining"] is False

    forged_command = preflight_submission.model_copy(update={"container_command": "run-training"})
    forged_request = cast(dict[str, Any], forged_command.to_aws_request())
    assert forged_request["AlgorithmSpecification"]["ContainerArguments"][0] == (
        "sagemaker-preflight"
    )

    unsafe_packet = preflight_submission.preflight_packet_record.model_copy(
        update={"training_authorized": True}
    )
    unsafe_submission = preflight_submission.model_copy(
        update={"preflight_packet_record": unsafe_packet}
    )
    with pytest.raises(ValidationError, match="training_authorized"):
        unsafe_submission.to_aws_request()

    alternate_image_packet = preflight_submission.preflight_packet_record.model_copy(
        update={
            "image_uri": (
                f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/warehouse-vpc/"
                f"p4-016-training@sha256:{'e' * 64}"
            )
        }
    )
    alternate_image_submission = preflight_submission.model_copy(
        update={"preflight_packet_record": alternate_image_packet}
    )
    with pytest.raises(ValidationError, match="staged image identity changed"):
        alternate_image_submission.to_aws_request()

    preflight_request["AlgorithmSpecification"]["ContainerArguments"][0] = "run-training"
    fresh_preflight_request = cast(dict[str, Any], preflight_submission.to_aws_request())
    assert fresh_preflight_request["AlgorithmSpecification"]["ContainerArguments"][0] == (
        "sagemaker-preflight"
    )
