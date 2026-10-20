from __future__ import annotations

import ctypes
import hashlib
import inspect
import json
import os
import random
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
import torch
from pydantic import ValidationError
from ultralytics.engine.trainer import BaseTrainer
from ultralytics.models.yolo.detect import DetectionTrainer

from scripts.phase4_verify_cuda_container import (
    CudaContainerVerificationError,
    verify_dockerfile,
)
from warehouse_vpc import cuda_entrypoint, cuda_probe
from warehouse_vpc.cuda_entrypoint import (
    CUDA_RUNTIME_DIRECTORY_NAME,
    CudaRuntimeBootstrapError,
    CudaRuntimeBootstrapFailureCode,
    drop_cuda_runtime_privileges,
    prepare_cuda_runtime_environment,
    prepare_cuda_runtime_root,
    prepare_sagemaker_checkpoint_tree,
    prepare_sagemaker_managed_directories,
)
from warehouse_vpc.modeling import cuda_execution, cuda_resume, cuda_training
from warehouse_vpc.modeling.cuda_training import (
    CudaPackageEntryV1,
    CudaPackageRole,
    CudaPackageShardReferenceV1,
    CudaPackageShardV1,
    CudaResumablePartialLabelDetectionTrainer,
    CudaRuntimeObservationV1,
    CudaTrainingError,
    P4016CudaActionV1,
    P4016CudaContainerBuildV1,
    P4016CudaPackageManifestV1,
    admit_cuda_runtime,
    build_cuda_action,
    build_cuda_container_contract,
    validate_cuda_package_inventory,
    validate_cuda_training_overrides,
    verify_cuda_data_package,
)
from warehouse_vpc.modeling.development_training import (
    P4_016_CANDIDATE_BYTES,
    P4_016_CANDIDATE_SHA256,
    P4_016_MODEL_BYTES,
    P4_016_MODEL_SHA256,
)
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import build_development_v1_supervision_policy


def _blob(value: bytes, media_type: str = "application/octet-stream") -> BlobIdentity:
    return BlobIdentity(
        sha256=hashlib.sha256(value).hexdigest(),
        byte_size=len(value),
        media_type=media_type,
    )


def _action() -> P4016CudaActionV1:
    return P4016CudaActionV1(
        repository_commit="a" * 40,
        package_manifest=CanonicalRecordIdentity(sha256="b" * 64, byte_size=1),
        container_build=CanonicalRecordIdentity(sha256="c" * 64, byte_size=1),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
    )


def _runtime(**updates: object) -> CudaRuntimeObservationV1:
    values: dict[str, object] = {
        "platform_os": "linux",
        "platform_architecture": "x86_64",
        "python_version": "3.12.3",
        "torch_version": "2.13.0",
        "torch_cuda_version": "13.0",
        "ultralytics_version": "8.4.114",
        "cuda_available": True,
        "cuda_device_count": 1,
        "selected_device_index": 0,
        "selected_device_name": "NVIDIA A10G",
        "cpu_fallback_used": False,
    }
    values.update(updates)
    return CudaRuntimeObservationV1.model_validate(values)


def test_cuda_development_diagnostic_retains_internal_cause_without_external_data(
    capsys: pytest.CaptureFixture[str],
) -> None:
    sensitive_value = "/private/input/customer-record.json private-payload"
    try:
        try:
            raise OSError(sensitive_value)
        except OSError as cause:
            raise CudaTrainingError("CUDA checkpoint scalar state is invalid") from cause
    except CudaTrainingError as error:
        cuda_training._emit_cuda_diagnostic(
            error, event="p4-016.cuda-candidate-snapshot-capture-failed"
        )

    rendered = capsys.readouterr().out.strip()
    diagnostic = json.loads(rendered)
    assert diagnostic["event"] == "p4-016.cuda-development-diagnostic"
    assert diagnostic["failure_event"] == (
        "p4-016.cuda-candidate-snapshot-capture-failed"
    )
    assert diagnostic["exceptions"] == [
        {
            "exception": "CudaTrainingError",
            "message": "CUDA checkpoint scalar state is invalid",
            "module": "warehouse_vpc.modeling.cuda_training",
        },
        {"exception": "OSError", "module": "builtins"},
    ]
    assert sensitive_value not in rendered
    assert len(diagnostic["frames"]) <= cuda_training._CUDA_DIAGNOSTIC_MAX_FRAMES
    assert all("/" not in frame["file"] for frame in diagnostic["frames"])


def _control_entries() -> list[CudaPackageEntryV1]:
    return [
        CudaPackageEntryV1(
            relative_path="dataset.yaml",
            role=CudaPackageRole.DATA_CONFIG,
            blob=_blob(b"dataset", "application/yaml"),
        ),
        CudaPackageEntryV1(
            relative_path="contracts/candidate-manifest.jsonl",
            role=CudaPackageRole.CANDIDATE_MANIFEST,
            blob=BlobIdentity(
                sha256=P4_016_CANDIDATE_SHA256,
                byte_size=P4_016_CANDIDATE_BYTES,
                media_type="application/x-ndjson",
            ),
        ),
        CudaPackageEntryV1(
            relative_path="contracts/membership.jsonl",
            role=CudaPackageRole.MEMBERSHIP,
            blob=_blob(b"membership", "application/x-ndjson"),
        ),
        CudaPackageEntryV1(
            relative_path="contracts/supervision.jsonl",
            role=CudaPackageRole.SUPERVISION,
            blob=_blob(b"supervision", "application/x-ndjson"),
        ),
        CudaPackageEntryV1(
            relative_path="contracts/supervision-policy.json",
            role=CudaPackageRole.SUPERVISION_POLICY,
            blob=_blob(b"policy", "application/json"),
        ),
        CudaPackageEntryV1(
            relative_path="weights/yolo26s-base.pt",
            role=CudaPackageRole.BASE_MODEL,
            blob=BlobIdentity(
                sha256=P4_016_MODEL_SHA256,
                byte_size=P4_016_MODEL_BYTES,
                media_type="application/vnd.pytorch",
            ),
        ),
    ]


def test_cuda_build_probe_is_exact_and_fail_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        cuda_probe,
        "_runtime_identity",
        lambda: ("linux", "x86_64", "3.12.3", "2.13.0", "13.0", "8.4.114"),
    )

    assert cuda_probe.main() == 0
    assert capsys.readouterr().out.strip() == ('{"event":"p4-016.cuda-build-probe-passed"}')

    monkeypatch.setattr(
        cuda_probe,
        "_runtime_identity",
        lambda: ("linux", "arm64", "3.12.3", "2.13.0", "13.0", "8.4.114"),
    )
    assert cuda_probe.main() == 1
    assert capsys.readouterr().out.strip() == ('{"event":"p4-016.cuda-build-probe-failed"}')


def test_sagemaker_preflight_cli_never_enters_training(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest = P4016CudaPackageManifestV1.model_construct(
        candidate_manifest=CanonicalRecordIdentity(sha256="1" * 64, byte_size=1),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
        training_samples=1,
        validation_samples=1,
        total_entries=1,
        shards=(),
    )
    manifest_path = tmp_path / "package-manifest.json"
    manifest_path.write_bytes(manifest.canonical_bytes())
    action = _action().model_copy(
        update={
            "package_manifest": CanonicalRecordIdentity(
                sha256=hashlib.sha256(manifest.canonical_bytes()).hexdigest(),
                byte_size=len(manifest.canonical_bytes()),
            )
        }
    )
    action_path = tmp_path / "cuda-action.json"
    action_path.write_bytes(action.canonical_bytes())
    events: list[str] = []
    monkeypatch.setattr(
        cuda_training.P4016CudaActionV1,
        "from_json",
        classmethod(lambda _cls, _raw: action),
    )
    monkeypatch.setattr(
        cuda_training.P4016CudaPackageManifestV1,
        "from_json",
        classmethod(lambda _cls, _raw: manifest),
    )
    monkeypatch.setattr(cuda_training, "_build_probe", lambda: events.append("build"))
    monkeypatch.setattr(
        cuda_training,
        "_require_sagemaker_runtime_contract",
        lambda: events.append("runtime"),
    )
    monkeypatch.setattr(
        cuda_training,
        "verify_cuda_data_package",
        lambda **_kwargs: events.append("package"),
    )
    monkeypatch.setattr(
        cuda_training,
        "observe_cuda_runtime",
        lambda: _runtime(),
    )
    monkeypatch.setattr(
        cuda_training,
        "admit_cuda_runtime",
        lambda *_args: events.append("gpu"),
    )
    monkeypatch.setattr(
        cuda_training,
        "_write_sagemaker_preflight_receipt",
        lambda: events.append("receipt"),
    )

    def reject_training(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("preflight entered model training")

    monkeypatch.setattr(cuda_execution, "execute_cuda_smoke_training", reject_training)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cuda-training",
            "sagemaker-preflight",
            "--action",
            str(action_path),
            "--package-manifest",
            str(manifest_path),
            "--package-root",
            str(tmp_path),
        ],
    )

    assert cuda_training._main() == 0
    assert events == ["build", "runtime", "package", "gpu", "receipt"]
    assert capsys.readouterr().out.strip() == ('{"event":"p4-016.sagemaker-preflight-passed"}')


@pytest.mark.parametrize(
    ("eligibility", "expected_return", "terminal_event"),
    (
        (True, 0, "p4-016.cuda-resume-qualification-succeeded"),
        (False, 1, "p4-016.cuda-resume-qualification-not-equivalent"),
    ),
)
def test_cuda_cli_dispatches_resume_qualification_without_smoke_training(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    eligibility: bool,
    expected_return: int,
    terminal_event: str,
) -> None:
    action = _action()
    manifest = P4016CudaPackageManifestV1.model_construct(
        candidate_manifest=CanonicalRecordIdentity(sha256="1" * 64, byte_size=1),
        partial_label_policy_sha256=build_development_v1_supervision_policy().content_digest,
        training_samples=1,
        validation_samples=1,
        total_entries=1,
        shards=(),
    )
    action_path = tmp_path / "action.json"
    manifest_path = tmp_path / "manifest.json"
    action_path.write_bytes(action.canonical_bytes())
    manifest_path.write_bytes(manifest.canonical_bytes())
    package = SimpleNamespace(root=tmp_path, manifest=manifest)
    events: list[object] = []
    monkeypatch.setattr(cuda_training, "_require_sagemaker_runtime_contract", lambda: None)
    monkeypatch.setattr(
        cuda_training.P4016CudaActionV1,
        "from_json",
        classmethod(lambda _cls, _raw: action),
    )
    monkeypatch.setattr(
        cuda_training.P4016CudaPackageManifestV1,
        "from_json",
        classmethod(lambda _cls, _raw: manifest),
    )
    monkeypatch.setattr(cuda_training, "verify_cuda_data_package", lambda **_kwargs: package)
    monkeypatch.setattr(cuda_training, "observe_cuda_runtime", _runtime)
    monkeypatch.setattr(
        cuda_training,
        "admit_cuda_runtime",
        lambda *_args: (_ for _ in ()).throw(
            AssertionError("resume parent acquired a CUDA context")
        ),
    )
    monkeypatch.setattr(
        cuda_execution,
        "execute_cuda_smoke_training",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("smoke path selected")),
    )

    def qualify(**kwargs: object) -> object:
        events.append(kwargs)
        return SimpleNamespace(
            content_digest="f" * 64,
            managed_spot_eligibility_proven=eligibility,
        )

    monkeypatch.setattr(cuda_execution, "run_cuda_resume_qualification_processes", qualify)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cuda-training",
            "run-training",
            "--action",
            str(action_path),
            "--package-manifest",
            str(manifest_path),
            "--package-root",
            str(tmp_path),
            "--purpose",
            "CUDA_RESUME_QUALIFICATION",
            "--seed",
            "4016001",
            "--attempt",
            "1",
        ],
    )

    assert cuda_training._main() == expected_return
    assert len(events) == 1
    assert cast(dict[str, object], events[0])["workspace_root"] == Path(
        "/opt/ml/output/data/resume-qualification"
    )
    assert capsys.readouterr().out.strip() == (
        '{"event":"' + terminal_event + '",'
        '"report_sha256":"' + "f" * 64 + '"}'
    )


def test_cuda_cli_dispatches_candidate_attempt_with_runtime_admission(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    action = _action()
    manifest = P4016CudaPackageManifestV1.model_construct(
        candidate_manifest=CanonicalRecordIdentity(sha256="1" * 64, byte_size=1),
        partial_label_policy_sha256=build_development_v1_supervision_policy().content_digest,
        training_samples=1,
        validation_samples=1,
        total_entries=1,
        shards=(),
    )
    action_path = tmp_path / "action.json"
    manifest_path = tmp_path / "manifest.json"
    action_path.write_bytes(action.canonical_bytes())
    manifest_path.write_bytes(manifest.canonical_bytes())
    package = SimpleNamespace(root=tmp_path, manifest=manifest)
    events: list[object] = []
    monkeypatch.setattr(cuda_training, "_require_sagemaker_runtime_contract", lambda: None)
    monkeypatch.setattr(
        cuda_training.P4016CudaActionV1,
        "from_json",
        classmethod(lambda _cls, _raw: action),
    )
    monkeypatch.setattr(
        cuda_training.P4016CudaPackageManifestV1,
        "from_json",
        classmethod(lambda _cls, _raw: manifest),
    )
    monkeypatch.setattr(cuda_training, "verify_cuda_data_package", lambda **_kwargs: package)
    monkeypatch.setattr(cuda_training, "observe_cuda_runtime", _runtime)
    monkeypatch.setattr(
        cuda_training,
        "admit_cuda_runtime",
        lambda *_args: events.append("gpu"),
    )

    def train_candidate(**kwargs: object) -> object:
        events.append(kwargs)
        return SimpleNamespace(content_digest="e" * 64)

    monkeypatch.setattr(cuda_execution, "execute_cuda_candidate_training", train_candidate)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "cuda-training",
            "run-training",
            "--action",
            str(action_path),
            "--package-manifest",
            str(manifest_path),
            "--package-root",
            str(tmp_path),
            "--purpose",
            "CANDIDATE_ATTEMPT",
            "--seed",
            "4016001",
            "--attempt",
            "1",
        ],
    )

    assert cuda_training._main() == 0
    assert events[0] == "gpu"
    invocation = cast(dict[str, object], events[1])
    assert invocation["checkpoint_directory"] == Path("/opt/ml/checkpoints")
    assert invocation["seed"] == 4_016_001
    assert invocation["attempt"] == 1
    assert capsys.readouterr().out.strip() == (
        '{"event":"p4-016.cuda-candidate-attempt-succeeded",'
        '"report_sha256":"' + "e" * 64 + '"}'
    )


def test_cuda_entrypoint_prepares_private_ephemeral_runtime(tmp_path: Path) -> None:
    scratch_root = tmp_path / "scratch"
    scratch_root.mkdir()
    output_data = tmp_path / "output" / "data"
    output_data.mkdir(parents=True)
    output_marker = output_data / "existing-provider-marker"
    output_marker.write_text("unchanged", encoding="utf-8")
    before = tuple(output_data.iterdir())
    environment = {"SM_OUTPUT_DIR": str(output_data)}

    runtime = prepare_cuda_runtime_environment(
        output_data_directory=output_data,
        scratch_root=scratch_root,
        environ=environment,
    )

    assert runtime == scratch_root / CUDA_RUNTIME_DIRECTORY_NAME
    assert tuple(output_data.iterdir()) == before
    assert output_marker.read_text(encoding="utf-8") == "unchanged"
    assert runtime.stat().st_mode & 0o777 == 0o700
    for variable in (
        "HOME",
        "MPLCONFIGDIR",
        "TMPDIR",
        "TORCH_HOME",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "YOLO_CONFIG_DIR",
    ):
        target = Path(environment[variable])
        assert target.parent == runtime
        assert target.is_dir()
        assert target.stat().st_mode & 0o777 == 0o700


def test_cuda_entrypoint_uses_prepared_runtime_under_nonwritable_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch_root = tmp_path / "scratch"
    scratch_root.mkdir(mode=0o700)
    output_data = tmp_path / "output" / "data"
    output_data.mkdir(parents=True)
    runtime_uid = os.geteuid()
    runtime_gid = os.getegid()
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    prepared = prepare_cuda_runtime_root(
        scratch_root=scratch_root,
        runtime_uid=runtime_uid,
        runtime_gid=runtime_gid,
    )

    monkeypatch.setattr(os, "geteuid", lambda: runtime_uid)
    scratch_root.chmod(0o500)
    try:
        environment = {"SM_OUTPUT_DIR": str(output_data)}
        runtime = prepare_cuda_runtime_environment(
            output_data_directory=output_data,
            scratch_root=scratch_root,
            environ=environment,
        )

        assert prepared == runtime
        assert runtime.stat().st_uid == runtime_uid
        assert runtime.stat().st_gid == runtime_gid
        assert runtime.stat().st_mode & 0o777 == 0o700
    finally:
        scratch_root.chmod(0o700)


def test_cuda_entrypoint_prepares_only_exact_provider_mount_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = tmp_path / "model"
    output = tmp_path / "output"
    checkpoints = tmp_path / "checkpoints"
    for path in (model, output, checkpoints):
        path.mkdir(mode=0o755)
    retained = output / "retained-provider-object"
    retained.write_bytes(b"unchanged")
    retained_mode = retained.stat().st_mode
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    prepare_sagemaker_managed_directories(
        directories=(model, output, checkpoints),
        runtime_uid=retained.stat().st_uid,
        runtime_gid=retained.stat().st_gid,
    )

    assert all(path.stat().st_mode & 0o777 == 0o700 for path in (model, output, checkpoints))
    assert retained.read_bytes() == b"unchanged"
    assert retained.stat().st_mode == retained_mode


def test_cuda_entrypoint_prepares_bounded_restored_checkpoint_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoints = tmp_path / "checkpoints"
    components = checkpoints / "candidate-resume-b" / "components"
    components.mkdir(parents=True, mode=0o700)
    bundle = checkpoints / "candidate-resume-b" / "resume-bundle.json"
    weights = components / "model-weights.bin"
    pointer = checkpoints / "candidate-resume-current.json"
    bundle.write_bytes(b"bundle")
    weights.write_bytes(b"weights")
    pointer.write_bytes(b"pointer")
    runtime_uid = os.geteuid()
    runtime_gid = os.getegid()
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    prepare_sagemaker_checkpoint_tree(
        checkpoint_directory=checkpoints,
        runtime_uid=runtime_uid,
        runtime_gid=runtime_gid,
    )

    assert bundle.read_bytes() == b"bundle"
    assert weights.read_bytes() == b"weights"
    assert pointer.read_bytes() == b"pointer"
    assert all(
        path.stat().st_mode & 0o777 == 0o700
        for path in (checkpoints / "candidate-resume-b", components)
    )
    assert all(
        path.stat().st_mode & 0o777 == 0o600
        for path in (bundle, weights, pointer)
    )


def test_cuda_entrypoint_rejects_linked_or_unbounded_checkpoint_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoints = tmp_path / "checkpoints"
    checkpoints.mkdir()
    target = tmp_path / "outside"
    target.write_bytes(b"outside")
    (checkpoints / "linked").symlink_to(target)
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    with pytest.raises(CudaRuntimeBootstrapError) as linked:
        prepare_sagemaker_checkpoint_tree(
            checkpoint_directory=checkpoints,
            runtime_uid=os.getuid(),
            runtime_gid=os.getgid(),
        )
    assert linked.value.code is CudaRuntimeBootstrapFailureCode.CHECKPOINT_TREE_UNSAFE

    (checkpoints / "linked").unlink()
    (checkpoints / "one").write_bytes(b"one")
    (checkpoints / "two").write_bytes(b"two")
    with pytest.raises(CudaRuntimeBootstrapError) as unbounded:
        prepare_sagemaker_checkpoint_tree(
            checkpoint_directory=checkpoints,
            runtime_uid=os.getuid(),
            runtime_gid=os.getgid(),
            maximum_entries=1,
        )
    assert unbounded.value.code is CudaRuntimeBootstrapFailureCode.CHECKPOINT_TREE_UNSAFE


def test_cuda_entrypoint_privilege_drop_is_ordered_and_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(
        os,
        "getresuid",
        lambda: (65532, 65532, 65532),
        raising=False,
    )
    monkeypatch.setattr(
        os,
        "getresgid",
        lambda: (65532, 65532, 65532),
        raising=False,
    )
    monkeypatch.setattr(os, "setgroups", lambda value: calls.append(("groups", value)))
    monkeypatch.setattr(os, "setgid", lambda value: calls.append(("gid", value)))
    monkeypatch.setattr(os, "setuid", lambda value: calls.append(("uid", value)))
    monkeypatch.setattr(os, "umask", lambda value: calls.append(("umask", value)))

    def record_no_new_privileges(_self: object, *_values: object) -> int:
        calls.append(("nnp", 1))
        return 0

    monkeypatch.setattr(
        ctypes,
        "CDLL",
        lambda *_args, **_kwargs: type("LibC", (), {"prctl": record_no_new_privileges})(),
    )

    drop_cuda_runtime_privileges()

    assert calls == [
        ("groups", []),
        ("gid", 65532),
        ("uid", 65532),
        ("nnp", 1),
        ("umask", 0o077),
    ]


def test_cuda_entrypoint_rejects_intermediate_managed_path_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    actual = tmp_path / "actual"
    actual.mkdir(mode=0o755)
    (tmp_path / "redirect").symlink_to(actual, target_is_directory=True)
    managed = tmp_path / "redirect" / "managed"
    (actual / "managed").mkdir(mode=0o755)
    monkeypatch.setattr(os, "geteuid", lambda: 0)

    with pytest.raises(CudaRuntimeBootstrapError) as failure:
        prepare_sagemaker_managed_directories(
            directories=(managed,),
            runtime_uid=os.geteuid(),
            runtime_gid=os.getegid(),
        )

    assert failure.value.code is (CudaRuntimeBootstrapFailureCode.MANAGED_DIRECTORY_PREPARE_FAILED)
    assert (actual / "managed").stat().st_mode & 0o777 == 0o755


def test_cuda_entrypoint_rejects_changed_output_or_runtime_symlink(
    tmp_path: Path,
) -> None:
    scratch_root = tmp_path / "scratch"
    scratch_root.mkdir()
    output_data = tmp_path / "output" / "data"
    output_data.mkdir(parents=True)
    with pytest.raises(CudaRuntimeBootstrapError) as changed_output:
        prepare_cuda_runtime_environment(
            output_data_directory=output_data,
            scratch_root=scratch_root,
            environ={"SM_OUTPUT_DIR": str(tmp_path / "other")},
        )
    assert changed_output.value.code is (CudaRuntimeBootstrapFailureCode.OUTPUT_DIRECTORY_CHANGED)

    other = tmp_path / "other"
    other.mkdir()
    (scratch_root / CUDA_RUNTIME_DIRECTORY_NAME).symlink_to(other, target_is_directory=True)
    with pytest.raises(CudaRuntimeBootstrapError) as unsafe_runtime:
        prepare_cuda_runtime_environment(
            output_data_directory=output_data,
            scratch_root=scratch_root,
            environ={"SM_OUTPUT_DIR": str(output_data)},
        )
    assert unsafe_runtime.value.code is (CudaRuntimeBootstrapFailureCode.RUNTIME_DIRECTORY_UNSAFE)


def test_cuda_entrypoint_reports_safe_failure_category(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_bootstrap() -> Path:
        raise CudaRuntimeBootstrapError(CudaRuntimeBootstrapFailureCode.SCRATCH_DIRECTORY_UNSAFE)

    monkeypatch.setattr(cuda_entrypoint, "prepare_cuda_runtime_environment", fail_bootstrap)
    monkeypatch.setattr(cuda_entrypoint, "prepare_sagemaker_managed_directories", lambda: None)
    monkeypatch.setattr(cuda_entrypoint, "prepare_sagemaker_checkpoint_tree", lambda: None)
    monkeypatch.setattr(cuda_entrypoint, "prepare_cuda_runtime_root", lambda: Path("/tmp/runtime"))
    monkeypatch.setattr(cuda_entrypoint, "drop_cuda_runtime_privileges", lambda: None)

    assert cuda_entrypoint.main() == 1
    assert capsys.readouterr().out.strip() == (
        '{"code":"SCRATCH_DIRECTORY_UNSAFE","event":"p4-016.cuda-runtime-bootstrap-failed"}'
    )


def _shard_reference(shard: CudaPackageShardV1) -> CudaPackageShardReferenceV1:
    payload = shard.canonical_bytes()
    return CudaPackageShardReferenceV1(
        shard_id=shard.shard_id,
        relative_path=f"inventory/{shard.shard_id}.json",
        artifact=CanonicalRecordIdentity(
            sha256=hashlib.sha256(payload).hexdigest(),
            byte_size=len(payload),
        ),
    )


def test_cuda_action_is_separate_exact_and_non_authorizing() -> None:
    action = _action()

    assert P4016CudaActionV1.from_json(action.canonical_bytes()) == action
    assert action.action_id == "p4-016-development-v1-cuda"
    assert action.authorization_gates == ("G4-COMPUTE", "G4-TRAIN")
    assert action.execution_authorized is False
    assert action.data_upload_authorized is False
    assert action.image_push_authorized is False
    assert action.device == "cuda:0"
    assert action.training_seeds == (4_016_001, 4_016_002, 4_016_003)
    assert action.maximum_epochs_per_seed == 80
    assert action.maximum_attempts_per_seed == 12
    assert action.maximum_wall_time_seconds_per_attempt == 43_200
    assert (
        action.runtime_extension_authorization
        == "p4-016-candidate-runtime-extension-2026-10-19"
    )
    assert action.effective_workers == 2
    with pytest.raises(CudaTrainingError, match="not canonical"):
        P4016CudaActionV1.from_json(b" " + action.canonical_bytes())

    changed = action.model_dump(mode="python")
    changed["training_seeds"] = (4_016_001, 4_016_002, 4_016_004)
    with pytest.raises(ValidationError, match="training seeds changed"):
        P4016CudaActionV1.model_validate(changed)
    changed = action.model_dump(mode="python")
    changed["effective_workers"] = True
    with pytest.raises(ValidationError, match="integers must be exact"):
        P4016CudaActionV1.model_validate(changed)
    changed = action.model_dump(mode="python")
    changed["mosaic"] = False
    with pytest.raises(ValidationError, match="numeric zero"):
        P4016CudaActionV1.model_validate(changed)
    changed = action.model_dump(mode="python")
    changed["runtime_extension_authorization"] = "unapproved"
    with pytest.raises(ValidationError, match="Input should be"):
        P4016CudaActionV1.model_validate(changed)


def test_cuda_action_predecessor_bridge_is_complete_and_semantically_exact() -> None:
    manifest = P4016CudaPackageManifestV1.model_construct(
        candidate_manifest=CanonicalRecordIdentity(sha256="d" * 64, byte_size=1),
        partial_label_policy_sha256=(
            build_development_v1_supervision_policy().content_digest
        ),
        training_samples=17_869,
        validation_samples=1,
        total_entries=35_746,
        shards=(),
    )
    predecessor_container = P4016CudaContainerBuildV1(
        dockerfile=_blob(b"old-dockerfile", "text/x-dockerfile"),
        dependency_lock=_blob(b"lock", "application/toml"),
    )
    predecessor_action = build_cuda_action(
        repository_commit="a" * 40,
        package_manifest=manifest,
        container_build=predecessor_container,
    )
    current_container = P4016CudaContainerBuildV1(
        dockerfile=_blob(b"new-dockerfile", "text/x-dockerfile"),
        dependency_lock=_blob(b"lock", "application/toml"),
    )

    action = build_cuda_action(
        repository_commit="b" * 40,
        package_manifest=manifest,
        container_build=current_container,
        resume_predecessor_action=predecessor_action,
        resume_predecessor_container_build=predecessor_container,
        resume_predecessor_attempt=7,
        resume_predecessor_target_attempts=(10, 11, 12),
        resume_predecessor_completed_epochs=14,
    )

    assert action.resume_predecessor is not None
    assert action.resume_predecessor.action == CanonicalRecordIdentity(
        sha256=hashlib.sha256(predecessor_action.canonical_bytes()).hexdigest(),
        byte_size=len(predecessor_action.canonical_bytes()),
    )
    assert action.resume_predecessor.source_attempt == 7
    assert action.resume_predecessor.target_attempts == (10, 11, 12)
    assert action.resume_predecessor.completed_epochs == 14
    with pytest.raises(CudaTrainingError, match="authority is incomplete"):
        build_cuda_action(
            repository_commit="b" * 40,
            package_manifest=manifest,
            container_build=current_container,
            resume_predecessor_action=predecessor_action,
        )
    with pytest.raises(CudaTrainingError, match="training semantics changed"):
        build_cuda_action(
            repository_commit="b" * 40,
            package_manifest=manifest.model_copy(
                update={
                    "candidate_manifest": CanonicalRecordIdentity(
                        sha256="e" * 64, byte_size=1
                    )
                }
            ),
            container_build=current_container,
            resume_predecessor_action=predecessor_action,
            resume_predecessor_container_build=predecessor_container,
            resume_predecessor_attempt=7,
            resume_predecessor_target_attempts=(10, 11, 12),
            resume_predecessor_completed_epochs=14,
        )


def test_cuda_runtime_admission_has_no_platform_or_cpu_fallback() -> None:
    action = _action()
    admit_cuda_runtime(action, _runtime())

    for changed in (
        _runtime(platform_architecture="arm64"),
        _runtime(cuda_available=False, cuda_device_count=0, selected_device_index=None),
        _runtime(selected_device_name="Other GPU"),
        _runtime(torch_cuda_version="12.8"),
    ):
        with pytest.raises(CudaTrainingError, match="frozen execution profile"):
            admit_cuda_runtime(action, changed)


def test_cuda_package_paths_are_relative_role_bound_and_exclude_protected_scopes() -> None:
    valid = CudaPackageEntryV1(
        relative_path="images/train/record-001.jpg",
        role=CudaPackageRole.TRAINING_MEDIA,
        blob=_blob(b"image", "image/jpeg"),
    )
    assert valid.relative_path == "images/train/record-001.jpg"

    for path in (
        "/images/train/record.jpg",
        "images/train/../record.jpg",
        "images\\train\\record.jpg",
        "images//train/record.jpg",
        "blind-final/record.jpg",
        ".hidden/record.jpg",
    ):
        with pytest.raises(ValidationError):
            CudaPackageEntryV1(
                relative_path=path,
                role=CudaPackageRole.TRAINING_MEDIA,
                blob=_blob(b"image", "image/jpeg"),
            )
    with pytest.raises(ValidationError, match="wrong path"):
        CudaPackageEntryV1(
            relative_path="images/validation/record.jpg",
            role=CudaPackageRole.TRAINING_MEDIA,
            blob=_blob(b"image", "image/jpeg"),
        )


def test_cuda_full_manifest_requires_every_disjoint_candidate_pair() -> None:
    entries = _control_entries()
    for index in range(17_869):
        sample = f"record-{index:05d}"
        entries.extend(
            (
                CudaPackageEntryV1(
                    relative_path=f"images/train/{sample}.jpg",
                    role=CudaPackageRole.TRAINING_MEDIA,
                    blob=_blob(f"image-{index}".encode(), "image/jpeg"),
                ),
                CudaPackageEntryV1(
                    relative_path=f"labels/train/{sample}.txt",
                    role=CudaPackageRole.TRAINING_LABEL,
                    blob=_blob(f"label-{index}".encode(), "text/plain"),
                ),
            )
        )
    entries.extend(
        (
            CudaPackageEntryV1(
                relative_path="images/validation/record-validation.jpg",
                role=CudaPackageRole.VALIDATION_MEDIA,
                blob=_blob(b"validation-image", "image/jpeg"),
            ),
            CudaPackageEntryV1(
                relative_path="labels/validation/record-validation.txt",
                role=CudaPackageRole.VALIDATION_LABEL,
                blob=_blob(b"validation-label", "text/plain"),
            ),
        )
    )
    shards = tuple(
        CudaPackageShardV1(
            shard_id=f"shard-{index // 1024:05d}",
            entries=tuple(entries[index : index + 1024]),
        )
        for index in range(0, len(entries), 1024)
    )
    manifest = P4016CudaPackageManifestV1(
        candidate_manifest=CanonicalRecordIdentity(
            sha256=P4_016_CANDIDATE_SHA256,
            byte_size=P4_016_CANDIDATE_BYTES,
        ),
        partial_label_policy_sha256=(build_development_v1_supervision_policy().content_digest),
        training_samples=17_869,
        validation_samples=1,
        total_entries=len(entries),
        shards=tuple(_shard_reference(shard) for shard in shards),
    )

    payload = manifest.canonical_bytes()
    assert P4016CudaPackageManifestV1.from_json(payload) == manifest
    assert len(validate_cuda_package_inventory(manifest, shards)) == 35_746
    assert len(shards) == 35
    assert all(len(shard.canonical_bytes()) < 1024 * 1024 for shard in shards)
    assert b"/Volumes/" not in payload
    assert b"blind-final" not in payload

    incomplete = list(shards)
    incomplete[-1] = incomplete[-1].model_copy(update={"entries": incomplete[-1].entries[:-1]})
    with pytest.raises(CudaTrainingError, match="entry count changed"):
        validate_cuda_package_inventory(manifest, tuple(incomplete))


def test_cuda_package_verifier_rejects_mutation_extra_and_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    inventory = root / "inventory"
    inventory.mkdir()
    file_path = root / "dataset.yaml"
    file_path.write_bytes(b"dataset")
    entry = CudaPackageEntryV1(
        relative_path="dataset.yaml",
        role=CudaPackageRole.DATA_CONFIG,
        blob=_blob(b"dataset", "application/yaml"),
    )
    shard = CudaPackageShardV1(shard_id="shard-00000", entries=(entry,))
    shard_payload = shard.canonical_bytes()
    (inventory / "shard-00000.json").write_bytes(shard_payload)
    reference = _shard_reference(shard)
    manifest = P4016CudaPackageManifestV1.model_construct(shards=(reference,))
    monkeypatch.setattr(
        cuda_training,
        "validate_cuda_package_inventory",
        lambda _manifest, _shards: (entry,),
    )

    verified = verify_cuda_data_package(root=root, manifest=manifest)
    assert verified.root == root

    file_path.write_bytes(b"changed")
    with pytest.raises(CudaTrainingError, match="identity changed"):
        verify_cuda_data_package(root=root, manifest=manifest)
    file_path.write_bytes(b"dataset")
    (root / "extra.txt").write_text("extra")
    with pytest.raises(CudaTrainingError, match="unlisted file"):
        verify_cuda_data_package(root=root, manifest=manifest)
    (root / "extra.txt").unlink()
    file_path.unlink()
    file_path.symlink_to(root / "missing")
    with pytest.raises(CudaTrainingError, match="not an independent regular file"):
        verify_cuda_data_package(root=root, manifest=manifest)


def test_cuda_training_overrides_are_exact() -> None:
    exact: dict[str, object] = {
        "batch": 4,
        "cache": False,
        "copy_paste": 0.0,
        "cutmix": 0.0,
        "device": 0,
        "epochs": 80,
        "imgsz": 640,
        "mixup": 0.0,
        "mosaic": 0.0,
        "patience": 15,
        "save_period": 1,
        "workers": 2,
    }
    validate_cuda_training_overrides(exact)
    for key, value in (("workers", 0), ("device", "0"), ("cache", 0), ("epochs", True)):
        changed = dict(exact)
        changed[key] = value
        with pytest.raises(CudaTrainingError, match=key):
            validate_cuda_training_overrides(changed)


def test_cuda_trainer_accepts_locked_ultralytics_device_normalization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def initialize_locked_base(trainer: object, *_args: object, **_kwargs: object) -> None:
        trainer.args = SimpleNamespace(workers=2, device="0")  # type: ignore[attr-defined]
        trainer.device = SimpleNamespace(type="cuda", index=0)  # type: ignore[attr-defined]

    monkeypatch.setattr(DetectionTrainer, "__init__", initialize_locked_base)
    overrides = {
        "batch": 4,
        "cache": False,
        "copy_paste": 0.0,
        "cutmix": 0.0,
        "device": 0,
        "epochs": 1,
        "imgsz": 640,
        "mixup": 0.0,
        "mosaic": 0.0,
        "patience": 15,
        "save_period": 1,
        "workers": 2,
    }

    trainer = cuda_training.CudaPartialLabelDetectionTrainer(
        overrides=overrides,
        supervision={"sample": object()},  # type: ignore[dict-item]
        expected_epochs=1,
    )

    assert trainer.args.device == "0"
    assert trainer.device.type == "cuda"
    assert trainer.device.index == 0


def test_resumable_cuda_loader_restores_next_epoch_order_exactly() -> None:
    dataset = torch.utils.data.TensorDataset(torch.arange(16))
    cast(Any, dataset).set_warehouse_epoch = lambda _epoch: None

    def loader() -> torch.utils.data.DataLoader[Any]:
        trainer = object.__new__(CudaResumablePartialLabelDetectionTrainer)
        trainer.args = SimpleNamespace(workers=0, compile=False)
        trainer.device = torch.device("cuda:0")
        cast(Any, trainer).build_dataset = lambda *_args, **_kwargs: dataset
        return trainer.get_dataloader("unused", batch_size=4, rank=-1, mode="train")

    control = loader()
    control_trainer = object.__new__(CudaResumablePartialLabelDetectionTrainer)
    control_trainer.train_loader = control
    control_trainer._prepare_epoch_data_order(0)
    first_epoch = tuple(int(value) for batch in control for value in batch[0])
    control_trainer._prepare_epoch_data_order(1)
    second_epoch = tuple(int(value) for batch in control for value in batch[0])

    resumed = loader()
    resumed_trainer = object.__new__(CudaResumablePartialLabelDetectionTrainer)
    resumed_trainer.train_loader = resumed
    resumed_trainer._prepare_epoch_data_order(1)
    resumed_epoch = tuple(int(value) for batch in resumed for value in batch[0])

    assert len(first_epoch) == len(second_epoch) == 16
    assert first_epoch != second_epoch
    assert resumed_epoch == second_epoch
    assert resumed.generator is not cast(Any, resumed.sampler).generator


def test_resumable_cuda_dataset_augmentation_is_epoch_sample_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset = object.__new__(cuda_training._CudaIsolatedYOLODataset)
    dataset._warehouse_epoch = None
    monkeypatch.setattr(
        "ultralytics.data.dataset.YOLODataset.__getitem__",
        lambda _self, _index: {
            "numpy": float(np.random.random()),
            "python": random.random(),
            "torch": float(torch.rand(())),
        },
    )
    random.seed(11)
    np.random.seed(13)
    torch.manual_seed(17)

    dataset.set_warehouse_epoch(1)
    first = dataset[7]
    random.seed(23)
    np.random.seed(29)
    torch.manual_seed(31)
    expected_next = (random.random(), float(np.random.random()), float(torch.rand(())))
    random.seed(23)
    np.random.seed(29)
    torch.manual_seed(31)
    dataset.set_warehouse_epoch(1)
    repeated = dataset[7]
    actual_next = (random.random(), float(np.random.random()), float(torch.rand(())))
    dataset.set_warehouse_epoch(2)
    next_epoch = dataset[7]

    assert first == repeated
    assert next_epoch != first
    assert actual_next == expected_next


def test_resumable_cuda_validation_loader_does_not_require_random_sampler() -> None:
    dataset = torch.utils.data.TensorDataset(torch.arange(8))
    trainer = object.__new__(CudaResumablePartialLabelDetectionTrainer)
    trainer.args = SimpleNamespace(workers=0, compile=False)
    trainer.device = torch.device("cuda:0")
    cast(Any, trainer).build_dataset = lambda *_args, **_kwargs: dataset

    loader = trainer.get_dataloader("unused", batch_size=4, rank=-1, mode="val")

    assert isinstance(loader.sampler, torch.utils.data.SequentialSampler)
    assert loader.generator is not None
    assert tuple(int(value) for batch in loader for value in batch[0]) == tuple(range(8))


def test_resumable_cuda_dataset_cache_is_redirected_from_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = object.__new__(cuda_training._CudaIsolatedYOLODataset)
    dataset._warehouse_cache_root = tmp_path / "isolated-cache"
    dataset._warehouse_cache_root.mkdir()
    observed: list[Path] = []

    def load_cache(
        _self: object, path: Path, _cache_hash: str
    ) -> tuple[dict[str, Any], bool]:
        observed.append(path)
        return {}, False

    monkeypatch.setattr(
        "ultralytics.data.dataset.YOLODataset._load_or_scan_cache", load_cache
    )

    assert dataset._load_or_scan_cache(Path("/immutable/labels/train.cache"), "hash") == (
        {},
        False,
    )
    assert observed == [dataset._warehouse_cache_root / "train.cache"]


def test_resumable_cuda_setup_starts_at_admitted_archive_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = cuda_resume.VerifiedCudaResumeArchive(
        root=tmp_path / "resume",
        bundle=SimpleNamespace(progress=SimpleNamespace(completed_epochs=1)),  # type: ignore[arg-type]
        component_paths={},
    )
    trainer = object.__new__(CudaResumablePartialLabelDetectionTrainer)
    trainer._warehouse_resume_archive = archive
    trainer._warehouse_sample_order = []
    trainer._warehouse_metric_trace = []
    trainer._warehouse_last_optimizer_step = -1
    trainer._warehouse_selected_checkpoint = None
    trainer.start_epoch = 0
    trainer.epochs = 2
    monkeypatch.setattr(
        cuda_training.CudaPartialLabelDetectionTrainer,
        "_setup_train",
        lambda _self: None,
    )
    monkeypatch.setattr(
        cuda_resume,
        "restore_cuda_trainer_state",
        lambda **_kwargs: SimpleNamespace(
            last_optimizer_step=15,
            accumulation_steps=15,
            sample_order=tuple(f"sample-{index:03d}" for index in range(64)),
            metric_trace=({"fitness": 0.25},),
            selected_checkpoint=_blob(b"selected-epoch-1"),
        ),
    )

    trainer._setup_train()

    assert trainer.start_epoch == 1
    assert trainer._warehouse_last_optimizer_step == 15
    assert len(trainer._warehouse_sample_order) == 64
    assert trainer._warehouse_selected_checkpoint == _blob(b"selected-epoch-1")


def test_resumable_cuda_loop_matches_locked_upstream_except_resume_state() -> None:
    source = inspect.getsource(CudaResumablePartialLabelDetectionTrainer._do_train)
    source = source.replace("    @no_type_check\n", "", 1)
    source = source.replace("    def _do_train(self) -> None:", "    def _do_train(self):", 1)
    source = source.replace(
        "            self._prepare_epoch_data_order(epoch)\n",
        "",
        1,
    )
    source = source.replace(
        "        last_opt_step = self._warehouse_last_optimizer_step",
        "        last_opt_step = -1",
        1,
    )
    source = source.replace(
        "                    self._warehouse_last_optimizer_step = -1\n",
        "",
        1,
    )
    source = source.replace(
        "                    self._warehouse_last_optimizer_step = ni\n",
        "",
        1,
    )
    source = source.replace(
        "        if self.start_epoch == 0:\n            self.optimizer.zero_grad()",
        "        self.optimizer.zero_grad()  # zero any resumed gradients to ensure stability on train start",
        1,
    )

    assert source == inspect.getsource(BaseTrainer._do_train)
    assert cuda_training.CudaPartialLabelDetectionTrainer._do_train is BaseTrainer._do_train


def test_cuda_dockerfile_and_build_contract_are_immutable_and_offline() -> None:
    root = Path(__file__).resolve().parents[2]
    verify_dockerfile(root)
    contract = build_cuda_container_contract(repository_root=root)

    assert "@sha256:" in contract.base_image
    assert "@sha256:" in contract.uv_image
    assert "@sha256:" in contract.scanner_image
    assert contract.target_os == "linux"
    assert contract.target_architecture == "x86_64"
    assert contract.bootstrap_user == "0:0"
    assert contract.runtime_user == "65532:65532"
    assert contract.entrypoint == (
        "/opt/warehouse-vpc/.venv/bin/python -m warehouse_vpc.cuda_entrypoint"
    )
    assert contract.runtime_network_allowed is False
    assert contract.automatic_downloads_allowed is False
    assert contract.aws_credentials_allowed is False


def test_cuda_dockerfile_rejects_unbounded_or_unpinned_security_refresh(
    tmp_path: Path,
) -> None:
    repository = Path(__file__).resolve().parents[2]
    target = tmp_path / "repository"
    dockerfile = target / "containers" / "p4-016-cuda" / "Dockerfile"
    dockerfile.parent.mkdir(parents=True)
    shutil.copy2(repository / "containers" / "p4-016-cuda" / "Dockerfile", dockerfile)
    shutil.copy2(repository / "uv.lock", target / "uv.lock")
    shutil.copy2(repository / "pyproject.toml", target / "pyproject.toml")
    baseline = dockerfile.read_text(encoding="utf-8")

    mutations = (
        baseline.replace("libc6=2.39-0ubuntu8.9", "libc6", 1),
        baseline + "\nRUN apt-get update\n",
        baseline + "\nRUN apt-get upgrade --yes\n",
    )
    for payload in mutations:
        dockerfile.write_text(payload, encoding="utf-8")
        with pytest.raises(CudaContainerVerificationError):
            verify_dockerfile(target)


def test_cuda_dockerfile_rejects_gui_opencv_or_incomplete_runtime_controls(
    tmp_path: Path,
) -> None:
    repository = Path(__file__).resolve().parents[2]
    target = tmp_path / "repository"
    dockerfile = target / "containers" / "p4-016-cuda" / "Dockerfile"
    dockerfile.parent.mkdir(parents=True)
    shutil.copy2(repository / "uv.lock", target / "uv.lock")
    shutil.copy2(repository / "pyproject.toml", target / "pyproject.toml")
    baseline = (repository / "containers" / "p4-016-cuda" / "Dockerfile").read_text(
        encoding="utf-8"
    )

    dockerfile.write_text(
        baseline.replace("--no-emit-package opencv-python \\\n", "", 1),
        encoding="utf-8",
    )
    with pytest.raises(CudaContainerVerificationError):
        verify_dockerfile(target)

    dockerfile.write_text(
        baseline.replace(
            "RUN .venv/bin/python -m warehouse_vpc.cuda_entrypoint build-probe",
            "RUN true # runtime import probe",
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(CudaContainerVerificationError):
        verify_dockerfile(target)

    dockerfile.write_text(
        baseline.replace(
            "YOLO_CONFIG_DIR=/tmp/warehouse-vpc-runtime/yolo",
            "YOLO_CONFIG_DIR=/tmp/warehouse-vpc-yolo",
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(CudaContainerVerificationError):
        verify_dockerfile(target)

    dockerfile.write_text(
        baseline.replace(
            "&& rm -rf /tmp/warehouse-vpc-runtime /tmp/Ultralytics",
            "&& true",
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(CudaContainerVerificationError):
        verify_dockerfile(target)

    dockerfile.write_text(
        baseline.replace(
            "warehouse_vpc.cuda_entrypoint",
            "warehouse_vpc.modeling.cuda_training",
        ),
        encoding="utf-8",
    )
    with pytest.raises(CudaContainerVerificationError):
        verify_dockerfile(target)

    shutil.copy2(repository / "containers" / "p4-016-cuda" / "Dockerfile", dockerfile)
    pyproject = (target / "pyproject.toml").read_text(encoding="utf-8")
    (target / "pyproject.toml").write_text(
        pyproject.replace("opencv-python-headless==5.0.0.93", "opencv-python==5.0.0.93", 1),
        encoding="utf-8",
    )
    with pytest.raises(CudaContainerVerificationError):
        verify_dockerfile(target)
