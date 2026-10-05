#!/usr/bin/env python3
"""Prepare P4-016 AWS artifacts without contacting or mutating AWS."""

from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

# Direct execution places only ``scripts/`` on ``sys.path``. Add the exact
# repository root before importing the sibling script namespace; module
# execution already has the correct import boundary and needs no adjustment.
if __package__ in {None, ""}:
    sys.path.insert(0, os.fspath(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from scripts.phase4_verify_cuda_container import (
    CudaContainerVerificationError,
    inspect_local_image,
)
from warehouse_vpc.contracts.canonical import canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.aws_training import (
    AwsCurrentFactsV1,
    AwsTrainingBoundaryError,
    AwsTrainingResourcePlanV1,
    P4016UploadManifestV1,
    UploadManifestShardV1,
    build_aws_resource_plan,
    build_compute_staging_packet,
    build_upload_manifest,
    validate_upload_manifest,
)
from warehouse_vpc.modeling.cuda_package import (
    CudaPackagePreparationError,
    prepare_cuda_data_package,
)
from warehouse_vpc.modeling.cuda_training import (
    CudaTrainingError,
    P4016CudaActionV1,
    P4016CudaContainerBuildV1,
    P4016CudaPackageManifestV1,
    build_cuda_action,
    build_cuda_container_contract,
    verify_cuda_data_package,
)
from warehouse_vpc.modeling.intake import ModelingWorkspace, open_modeling_workspace


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Non-mutating P4-016 AWS training preparation"
    )
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--storage-volume", type=Path, required=True)
    subcommands = parser.add_subparsers(dest="command", required=True)
    package = subcommands.add_parser(
        "package", help="materialize and inventory exact protected inputs"
    )
    package.add_argument("--resume-predecessor-root", type=Path)
    package.add_argument(
        "--resume-predecessor-attempt", type=int, choices=range(1, 12)
    )
    package.add_argument(
        "--resume-predecessor-target-attempts",
        type=int,
        choices=range(2, 13),
        nargs="+",
    )
    package.add_argument(
        "--resume-predecessor-completed-epochs", type=int, choices=range(1, 80)
    )
    synth = subcommands.add_parser("synthesize", help="synthesize the non-deploying AWS plan")
    synth.add_argument("--account-id", required=True)
    packet = subcommands.add_parser(
        "assemble-pending", help="assemble a non-authorizing G4-COMPUTE packet"
    )
    packet.add_argument("--account-id", required=True)
    packet.add_argument("--facts", type=Path, required=True)
    packet.add_argument("--local-image", required=True)
    packet.add_argument("--protected-credit-reserve-cents", type=int, required=True)
    return parser.parse_args()


def _git_output(repository_root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ("git", *arguments),
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return completed.stdout.strip()


def _clean_commit(repository_root: Path) -> str:
    if _git_output(repository_root, "status", "--porcelain=v1", "--untracked-files=all"):
        raise SystemExit("P4-016 AWS preparation requires a clean exact repository commit.")
    commit = _git_output(repository_root, "rev-parse", "HEAD")
    if len(commit) != 40 or any(character not in "0123456789abcdef" for character in commit):
        raise SystemExit("P4-016 repository identity is invalid.")
    return commit


def _require_private_directory(path: Path) -> None:
    try:
        state = path.stat(follow_symlinks=False)
    except OSError as error:
        raise SystemExit("P4-016 AWS preparation directory is unavailable.") from error
    if (
        path.is_symlink()
        or not stat.S_ISDIR(state.st_mode)
        or state.st_uid != os.geteuid()
        or stat.S_IMODE(state.st_mode) != 0o700
    ):
        raise SystemExit("P4-016 AWS preparation directory is unsafe.")


def _run_root(workspace: ModelingWorkspace, commit: str) -> Path:
    parent = workspace.runs / "p4-016-aws-preparation"
    parent.mkdir(mode=0o700, exist_ok=True)
    parent.chmod(0o700)
    _require_private_directory(parent)
    root = parent / commit
    root.mkdir(mode=0o700, exist_ok=True)
    root.chmod(0o700)
    _require_private_directory(root)
    return root


def _persist_once(directory: Path, name: str, payload: bytes) -> Path:
    _require_private_directory(directory)
    destination = directory / name
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{name}-", dir=directory)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, destination, follow_symlinks=False)
    except FileExistsError as error:
        raise SystemExit(f"P4-016 AWS artifact already exists: {name}") from error
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def _read_canonical[ModelT: ContractModel](
    path: Path, model: type[ModelT], *, max_bytes: int
) -> ModelT:
    try:
        raw = path.read_bytes()
        value = parse_json_strict(raw, max_bytes=max_bytes)
        result = model.model_validate(value)
    except (OSError, TypeError, ValueError, ValidationError) as error:
        raise SystemExit(f"P4-016 AWS artifact is invalid: {path.name}") from error
    rendered = canonical_bytes(result.model_dump(mode="json"), max_bytes=max_bytes)
    if raw != rendered:
        raise SystemExit(f"P4-016 AWS artifact is not canonical: {path.name}")
    return result


def _package(
    *,
    repository_root: Path,
    workspace: ModelingWorkspace,
    commit: str,
    root: Path,
    resume_predecessor_root: Path | None,
    resume_predecessor_attempt: int | None,
    resume_predecessor_target_attempts: list[int] | None,
    resume_predecessor_completed_epochs: int | None,
) -> None:
    output_root = workspace.derived / f"p4-016-cuda-package-{commit}"
    prepared = prepare_cuda_data_package(workspace=workspace, output_root=output_root)
    container_build = build_cuda_container_contract(repository_root=repository_root)
    predecessor_values = (
        resume_predecessor_root,
        resume_predecessor_attempt,
        resume_predecessor_target_attempts,
        resume_predecessor_completed_epochs,
    )
    if any(value is None for value in predecessor_values) and not all(
        value is None for value in predecessor_values
    ):
        raise SystemExit(
            "P4-016 resume predecessor root, source attempt, target attempt, and epoch "
            "are all required."
        )
    predecessor_action: P4016CudaActionV1 | None = None
    predecessor_container: P4016CudaContainerBuildV1 | None = None
    if resume_predecessor_root is not None:
        predecessor_root = resume_predecessor_root.resolve(strict=True)
        predecessor_action = _read_canonical(
            predecessor_root / "cuda-action.json",
            P4016CudaActionV1,
            max_bytes=1024 * 1024,
        )
        predecessor_container = _read_canonical(
            predecessor_root / "container-build.json",
            P4016CudaContainerBuildV1,
            max_bytes=1024 * 1024,
        )
    action = build_cuda_action(
        repository_commit=commit,
        package_manifest=prepared.manifest,
        container_build=container_build,
        resume_predecessor_action=predecessor_action,
        resume_predecessor_container_build=predecessor_container,
        resume_predecessor_attempt=resume_predecessor_attempt,
        resume_predecessor_target_attempts=(
            tuple(resume_predecessor_target_attempts)
            if resume_predecessor_target_attempts is not None
            else None
        ),
        resume_predecessor_completed_epochs=resume_predecessor_completed_epochs,
    )
    upload, upload_shards = build_upload_manifest(
        verified_package=prepared.verified, action=action
    )
    _persist_once(root, "package-manifest.json", prepared.manifest.canonical_bytes())
    _persist_once(root, "container-build.json", container_build.canonical_bytes())
    _persist_once(root, "cuda-action.json", action.canonical_bytes())
    _persist_once(root, "upload-manifest.json", upload.canonical_bytes())
    shard_root = root / "upload-inventory"
    shard_root.mkdir(mode=0o700, exist_ok=False)
    shard_root.chmod(0o700)
    for shard in upload_shards:
        _persist_once(shard_root, f"{shard.shard_id}.json", shard.canonical_bytes())
    print(
        f"P4-016 package prepared: {upload.total_objects} objects, "
        f"{upload.total_bytes} bytes, digest {upload.content_digest}"
    )


def _synthesized_template(repository_root: Path, *, account_id: str) -> bytes:
    if len(account_id) != 12 or not account_id.isdigit():
        raise SystemExit("P4-016 AWS account ID must be exactly 12 digits.")
    with tempfile.TemporaryDirectory(prefix="warehouse-vpc-p4-016-cdk-") as temporary_name:
        output = Path(temporary_name)
        environment = dict(os.environ)
        environment["WAREHOUSE_VPC_P4_AWS_ACCOUNT_ID"] = account_id
        subprocess.run(
            (
                str(repository_root / "node_modules" / ".bin" / "cdk"),
                "synth",
                "--quiet",
                "--app",
                "node --import tsx infra/bin/phase4-training.ts",
                "--output",
                str(output),
            ),
            cwd=repository_root,
            check=True,
            env=environment,
            timeout=120,
        )
        raw = (output / "WarehouseVpcP4016Training.template.json").read_bytes()
    value = parse_json_strict(raw, max_bytes=2 * 1024 * 1024)
    return canonical_bytes(value, max_bytes=2 * 1024 * 1024)


def _synthesize(*, repository_root: Path, account_id: str, root: Path) -> None:
    template = _synthesized_template(repository_root, account_id=account_id)
    plan = build_aws_resource_plan(
        account_id=account_id, cloudformation_template=template
    )
    _persist_once(root, "cloudformation-template.json", template)
    _persist_once(root, "resource-plan.json", plan.canonical_bytes())
    print(f"P4-016 AWS plan synthesized without apply: {plan.content_digest}")


def _assemble_pending(
    *,
    repository_root: Path,
    workspace: ModelingWorkspace,
    root: Path,
    account_id: str,
    facts_path: Path,
    local_image: str,
    protected_credit_reserve_cents: int,
    commit: str,
) -> None:
    facts = _read_canonical(facts_path, AwsCurrentFactsV1, max_bytes=64 * 1024)
    plan = _read_canonical(root / "resource-plan.json", AwsTrainingResourcePlanV1, max_bytes=256 * 1024)
    upload = _read_canonical(root / "upload-manifest.json", P4016UploadManifestV1, max_bytes=1024 * 1024)
    action = _read_canonical(root / "cuda-action.json", P4016CudaActionV1, max_bytes=128 * 1024)
    container = _read_canonical(
        root / "container-build.json", P4016CudaContainerBuildV1, max_bytes=128 * 1024
    )
    package_manifest = _read_canonical(
        root / "package-manifest.json",
        P4016CudaPackageManifestV1,
        max_bytes=1024 * 1024,
    )
    package_root = workspace.derived / f"p4-016-cuda-package-{commit}"
    verified_package = verify_cuda_data_package(
        root=package_root,
        manifest=package_manifest,
    )
    upload_shards = tuple(
        _read_canonical(
            root / "upload-inventory" / f"{reference.shard_id}.json",
            UploadManifestShardV1,
            max_bytes=1024 * 1024,
        )
        for reference in upload.shards
    )
    expected_upload, expected_shards = build_upload_manifest(
        verified_package=verified_package,
        action=action,
    )
    if upload != expected_upload or upload_shards != expected_shards:
        raise AwsTrainingBoundaryError("P4-016 upload inventory changed after package creation")
    validate_upload_manifest(upload, upload_shards)
    if facts.account_id != account_id or plan.account_id != account_id:
        raise SystemExit("P4-016 account identity changed between artifacts.")
    image_id = inspect_local_image(
        repository_root,
        repository_commit=commit,
        image=local_image,
    )
    packet = build_compute_staging_packet(
        repository_commit=commit,
        resource_plan=plan,
        upload_manifest=upload,
        action=action,
        container_build=container,
        local_image_id=image_id,
        current_facts=facts,
        protected_credit_reserve_cents=protected_credit_reserve_cents,
        prepared_at=datetime.now(UTC),
    )
    _persist_once(root, "compute-staging-pending.json", packet.canonical_bytes())
    print(f"P4-016 pending G4-COMPUTE packet prepared: {packet.content_digest}")


def main() -> int:
    arguments = _arguments()
    repository_root = arguments.repository_root.resolve(strict=True)
    storage_volume = arguments.storage_volume.resolve(strict=True)
    commit = _clean_commit(repository_root)
    workspace = open_modeling_workspace(repository_root, storage_volume=storage_volume)
    root = _run_root(workspace, commit)
    try:
        if arguments.command == "package":
            _package(
                repository_root=repository_root,
                workspace=workspace,
                commit=commit,
                root=root,
                resume_predecessor_root=arguments.resume_predecessor_root,
                resume_predecessor_attempt=arguments.resume_predecessor_attempt,
                resume_predecessor_target_attempts=(
                    arguments.resume_predecessor_target_attempts
                ),
                resume_predecessor_completed_epochs=(
                    arguments.resume_predecessor_completed_epochs
                ),
            )
        elif arguments.command == "synthesize":
            _synthesize(
                repository_root=repository_root,
                account_id=arguments.account_id,
                root=root,
            )
        else:
            _assemble_pending(
                repository_root=repository_root,
                workspace=workspace,
                root=root,
                account_id=arguments.account_id,
                facts_path=arguments.facts.resolve(strict=True),
                local_image=arguments.local_image,
                protected_credit_reserve_cents=arguments.protected_credit_reserve_cents,
                commit=commit,
            )
    except (
        AwsTrainingBoundaryError,
        CudaContainerVerificationError,
        CudaPackagePreparationError,
        CudaTrainingError,
        OSError,
        subprocess.SubprocessError,
        ValidationError,
        ValueError,
    ) as error:
        raise SystemExit("P4-016 AWS preparation stopped safely.") from error
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
