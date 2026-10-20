from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from warehouse_vpc.contracts.canonical import canonical_bytes, parse_json_strict
from warehouse_vpc.modeling import cuda_execution
from warehouse_vpc.modeling.cuda_execution import (
    CudaExecutionRecords,
    CudaResumeQualificationStage,
    CudaRunFailureCode,
    CudaRunOutcome,
    P4016CudaCandidateCheckpointPointerV1,
    P4016CudaCandidateRunReportV1,
    P4016CudaEntrypointContractV1,
    P4016CudaResumeQualificationReportV1,
    P4016CudaResumeStageReportV1,
    P4016CudaRunReportV1,
    _capture_training_epoch_snapshot,
    _hash_checkpoint,
    _load_candidate_resume_archive,
    _resume_membership_identity,
    _write_candidate_resume_archive,
    execute_cuda_candidate_training,
    execute_cuda_smoke_training,
    run_cuda_resume_qualification_processes,
    select_cuda_smoke_membership,
)
from warehouse_vpc.modeling.cuda_package import CudaPackageMembershipV1
from warehouse_vpc.modeling.cuda_resume import CudaTrainerStateSnapshot
from warehouse_vpc.modeling.cuda_training import (
    CudaTrainingError,
    P4016CudaActionV1,
    P4016CudaPackageManifestV1,
    P4016CudaResumePredecessorV1,
    VerifiedCudaDataPackage,
)
from warehouse_vpc.modeling.manifests import BlobIdentity, CanonicalRecordIdentity
from warehouse_vpc.modeling.partial_label import (
    PartialLabelSampleSupervisionV1,
    build_development_v1_sample_supervision,
    build_development_v1_supervision_policy,
)
from warehouse_vpc.modeling.training_checkpoint import (
    CheckpointComponentKind,
    CheckpointStateComponentV1,
    EarlyStoppingStateV1,
    ResumeEquivalenceObservationV1,
    ResumeQualificationOutcome,
    TrainingProgressStateV1,
)


def _identity(payload: bytes) -> CanonicalRecordIdentity:
    return CanonicalRecordIdentity(
        sha256=hashlib.sha256(payload).hexdigest(), byte_size=len(payload)
    )


def _blob(payload: bytes) -> BlobIdentity:
    return BlobIdentity(
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_size=len(payload),
        media_type="application/octet-stream",
    )


def _resume_observation(
    *, scheduler: bytes = b"scheduler", completed_epochs: int = 2
) -> ResumeEquivalenceObservationV1:
    return ResumeEquivalenceObservationV1(
        progress=TrainingProgressStateV1(
            completed_epochs=completed_epochs,
            active_epoch=completed_epochs + 1,
            next_batch_index=0,
            global_step=16 * completed_epochs,
            samples_consumed=64 * completed_epochs,
        ),
        early_stopping=EarlyStoppingStateV1(
            metric_id="trainer-fitness",
            direction="MAXIMIZE",
            best_metric=0.25,
            best_epoch=completed_epochs,
            patience_epochs=15,
            epochs_without_improvement=0,
        ),
        model_state=_blob(b"model"),
        ema_state=_blob(b"ema"),
        optimizer_state=_blob(b"optimizer"),
        scheduler_state=_blob(scheduler),
        scaler_state=_blob(b"scaler"),
        rng_state=_identity(b"rng"),
        data_order_state=_identity(b"data-order"),
        sample_order=_identity(b"sample-order"),
        metric_trace=_identity(b"metric-trace"),
        selected_checkpoint=_blob(b"selected-checkpoint"),
    )


def test_cuda_resume_snapshot_ignores_ultralytics_final_evaluation_callback() -> None:
    snapshot = CudaTrainerStateSnapshot(
        components=(),
        component_payloads={},
        observation=_resume_observation(),
    )

    class Trainer:
        epoch = 0
        capture_calls = 0

        def capture_resume_snapshot(self) -> CudaTrainerStateSnapshot:
            self.capture_calls += 1
            return snapshot

    trainer = Trainer()
    snapshots: list[CudaTrainerStateSnapshot] = []
    for epoch in range(3):
        trainer.epoch = epoch
        _capture_training_epoch_snapshot(
            trainer,
            target_epochs=2,
            snapshots=snapshots,
        )

    assert trainer.capture_calls == 2
    assert snapshots == [snapshot, snapshot]


def test_cuda_resume_interruption_stops_at_target_without_changing_horizon() -> None:
    snapshot = CudaTrainerStateSnapshot(
        components=(),
        component_payloads={},
        observation=_resume_observation(completed_epochs=1),
    )

    class Trainer:
        epoch = 0
        stop = False

        def capture_resume_snapshot(self) -> CudaTrainerStateSnapshot:
            return snapshot

    trainer = Trainer()
    snapshots: list[CudaTrainerStateSnapshot] = []
    _capture_training_epoch_snapshot(
        trainer,
        target_epochs=1,
        snapshots=snapshots,
        stop_at_target=True,
    )

    assert trainer.stop is True
    assert snapshots == [snapshot]


def test_cuda_resume_qualification_requires_exact_terminal_equivalence() -> None:
    observation = _resume_observation()
    report = P4016CudaResumeQualificationReportV1(
        action=_identity(b"action"),
        package_manifest=_identity(b"package"),
        entrypoint=_identity(b"entrypoint"),
        seed=4_016_001,
        interruption_checkpoint=_blob(b"interruption-checkpoint"),
        interruption_resume_bundle=_identity(b"resume-bundle"),
        control=observation,
        interrupted_then_resumed=observation,
        outcome=ResumeQualificationOutcome.EQUIVALENT,
        mismatch_fields=(),
        managed_spot_eligibility_proven=True,
    )

    assert report.content_digest == hashlib.sha256(report.canonical_bytes()).hexdigest()
    assert report.training_authorized is False
    assert report.promotion_authorized is False
    assert report.deployment_authorized is False

    changed = _resume_observation(scheduler=b"changed-scheduler")
    with pytest.raises(ValidationError, match="outcome and mismatches disagree"):
        P4016CudaResumeQualificationReportV1(
            **{
                **report.model_dump(mode="python"),
                "interrupted_then_resumed": changed,
            }
        )

    mismatch = P4016CudaResumeQualificationReportV1(
        **{
            **report.model_dump(mode="python"),
            "interrupted_then_resumed": changed,
            "outcome": ResumeQualificationOutcome.NOT_EQUIVALENT,
            "mismatch_fields": ("scheduler_state",),
            "managed_spot_eligibility_proven": False,
        }
    )
    assert mismatch.outcome is ResumeQualificationOutcome.NOT_EQUIVALENT


def test_cuda_resume_qualification_runs_three_isolated_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    action, package = _smoke_package(tmp_path)
    action_path = tmp_path / "cuda-action.json"
    manifest_path = tmp_path / "package-manifest.json"
    action_path.write_bytes(action.canonical_bytes())
    manifest_path.write_bytes(package.manifest.canonical_bytes())
    workspace = tmp_path / "qualification"
    action_identity = _identity(action.canonical_bytes())
    package_identity = _identity(package.manifest.canonical_bytes())
    entrypoint_identity = _identity(P4016CudaEntrypointContractV1().canonical_bytes())
    terminal = _resume_observation()
    interruption = _resume_observation(completed_epochs=1)
    commands: list[tuple[str, ...]] = []

    def child(command: tuple[str, ...], **_kwargs: Any) -> Any:
        commands.append(command)
        stage = CudaResumeQualificationStage(command[command.index("--stage") + 1])
        stage_root = workspace / stage.value.lower()
        stage_root.mkdir()
        report = P4016CudaResumeStageReportV1(
            action=action_identity,
            package_manifest=package_identity,
            entrypoint=entrypoint_identity,
            seed=4_016_001,
            stage=stage,
            completed_epochs=(
                1 if stage is CudaResumeQualificationStage.INTERRUPTION else 2
            ),
            observation=(
                interruption
                if stage is CudaResumeQualificationStage.INTERRUPTION
                else terminal
            ),
            checkpoint=(
                interruption.selected_checkpoint
                if stage is CudaResumeQualificationStage.INTERRUPTION
                else terminal.selected_checkpoint
            ),
            resume_bundle=(
                _identity(b"resume-bundle")
                if stage is CudaResumeQualificationStage.INTERRUPTION
                else None
            ),
        )
        (stage_root / "stage-report.json").write_bytes(report.canonical_bytes())
        return __import__("subprocess").CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr("warehouse_vpc.modeling.cuda_execution.subprocess.run", child)
    report = run_cuda_resume_qualification_processes(
        action_path=action_path,
        package_manifest_path=manifest_path,
        package_root=package.root,
        workspace_root=workspace,
        seed=4_016_001,
        interpreter=Path("/bounded/python"),
    )

    assert [command[command.index("--stage") + 1] for command in commands] == [
        "CONTROL",
        "INTERRUPTION",
        "RESUME",
    ]
    assert len({id(command) for command in commands}) == 3
    assert report.outcome is ResumeQualificationOutcome.EQUIVALENT
    assert report.managed_spot_eligibility_proven is True
    assert report.training_authorized is False
    assert (workspace / "qualification-report.json").read_bytes() == report.canonical_bytes()


def test_cuda_resume_qualification_retains_only_safe_child_failure_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = tmp_path / "qualification"
    completed = __import__("subprocess").CompletedProcess(
        ("child",),
        1,
        (
            b'{"event":"p4-016.cuda-resume-child-started"}\n'
            b"untrusted trainer output /private/path\n"
            b'{"event":"not-allowed"}\n'
            b'{"event":"p4-016.cuda-resume-child-runtime-admitted"}\n'
            b'{"event":"p4-016.cuda-admission-failed"}\n'
        ),
        b"secret stderr",
    )
    monkeypatch.setattr(
        "warehouse_vpc.modeling.cuda_execution.subprocess.run",
        lambda *_args, **_kwargs: completed,
    )

    with pytest.raises(CudaTrainingError, match="child failed") as raised:
        run_cuda_resume_qualification_processes(
            action_path=tmp_path / "action.json",
            package_manifest_path=tmp_path / "manifest.json",
            package_root=tmp_path,
            workspace_root=workspace,
            seed=4_016_001,
            interpreter=Path("/bounded/python"),
        )

    assert raised.value.event == "p4-016.cuda-resume-child-failed"
    failure = parse_json_strict(
        (workspace / "resume-child-failure.json").read_bytes(), max_bytes=64 * 1024
    )
    assert failure == {
        "child_events": [
            "p4-016.cuda-resume-child-started",
            "p4-016.cuda-resume-child-runtime-admitted",
            "p4-016.cuda-admission-failed",
        ],
        "deployment_authorized": False,
        "promotion_authorized": False,
        "report_id": "p4-016-cuda-resume-child-failure-v1",
        "return_code": 1,
        "schema_version": 1,
        "stage": "CONTROL",
        "training_authorized": False,
    }
    output = capsys.readouterr().out
    assert "untrusted" not in output
    assert "not-allowed" not in output
    assert "secret" not in output
    assert output.count("p4-016.cuda-resume-child-diagnostic") == 3


def test_cuda_resume_qualification_preserves_virtual_environment_python_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_python = tmp_path / "base-python"
    base_python.write_bytes(b"")
    venv_python = tmp_path / "venv-python"
    venv_python.symlink_to(base_python)
    commands: list[tuple[str, ...]] = []

    def child(command: tuple[str, ...], **_kwargs: Any) -> Any:
        commands.append(command)
        return __import__("subprocess").CompletedProcess(
            command, 1, b'{"event":"p4-016.cuda-admission-failed"}\n', b""
        )

    monkeypatch.setattr("warehouse_vpc.modeling.cuda_execution.sys.executable", str(venv_python))
    monkeypatch.setattr("warehouse_vpc.modeling.cuda_execution.subprocess.run", child)

    with pytest.raises(CudaTrainingError, match="child failed"):
        run_cuda_resume_qualification_processes(
            action_path=tmp_path / "action.json",
            package_manifest_path=tmp_path / "manifest.json",
            package_root=tmp_path,
            workspace_root=tmp_path / "qualification",
            seed=4_016_001,
        )

    assert commands[0][0] == str(venv_python)
    assert commands[0][0] != str(base_python)


def test_cuda_resume_stage_report_rejects_cross_stage_artifacts() -> None:
    with pytest.raises(ValidationError, match="stage artifacts disagree"):
        P4016CudaResumeStageReportV1(
            action=_identity(b"action"),
            package_manifest=_identity(b"package"),
            entrypoint=_identity(b"entrypoint"),
            seed=4_016_001,
            stage=CudaResumeQualificationStage.CONTROL,
            completed_epochs=2,
            observation=_resume_observation(),
            checkpoint=_resume_observation().selected_checkpoint,
            resume_bundle=_identity(b"not-allowed"),
        )


def _records() -> CudaExecutionRecords:
    source = build_development_v1_supervision_policy().sources[0]
    class_id = source.zero_target_loss_class_ids[0]
    membership: list[CudaPackageMembershipV1] = []
    supervision: dict[str, PartialLabelSampleSupervisionV1] = {}
    for partition in ("train", "validation"):
        for index in range(65):
            record_id = f"{partition}-record-{index:03d}"
            sample = build_development_v1_sample_supervision(
                sample_id=record_id,
                source_id=source.source_id,
                mapped_positive_class_ids=(class_id,),
            )
            sample_bytes = canonical_bytes(sample.model_dump(mode="json"))
            supervision[record_id] = sample
            membership.append(
                CudaPackageMembershipV1(
                    record_id=record_id,
                    partition=partition,
                    source_id=source.source_id,
                    source_sample_id=f"sample-{partition}-{index:03d}",
                    dependency_component_id=f"component-{partition}-{index:03d}",
                    media_relative_path=f"images/{partition}/{record_id}.jpg",
                    label_relative_path=f"labels/{partition}/{record_id}.txt",
                    media_sha256="a" * 64,
                    label_sha256="b" * 64,
                    supervision_sha256=hashlib.sha256(sample_bytes).hexdigest(),
                )
            )
    return CudaExecutionRecords(tuple(membership), supervision)


def test_cuda_smoke_selection_is_exact_deterministic_and_partitioned() -> None:
    records = _records()

    selected = select_cuda_smoke_membership(records, split_seed=4_016_000)

    assert selected == select_cuda_smoke_membership(records, split_seed=4_016_000)
    assert sum(item.partition == "train" for item in selected) == 64
    assert sum(item.partition == "validation" for item in selected) == 64
    assert len({item.record_id for item in selected}) == 128


def test_cuda_terminal_report_cannot_claim_success_without_checkpoint() -> None:
    values: dict[str, Any] = {
        "action": CanonicalRecordIdentity(sha256="a" * 64, byte_size=1),
        "package_manifest": CanonicalRecordIdentity(sha256="b" * 64, byte_size=1),
        "entrypoint": CanonicalRecordIdentity(sha256="c" * 64, byte_size=1),
        "seed": 4_016_001,
        "attempt": 1,
        "outcome": CudaRunOutcome.SUCCEEDED,
        "epochs_completed": 1,
    }
    with pytest.raises(ValidationError, match="retained checkpoint disagree"):
        P4016CudaRunReportV1.model_validate(values)

    values.update(
        {
            "outcome": CudaRunOutcome.FAILED,
            "failure_code": CudaRunFailureCode.TRAINER_FAILED,
            "epochs_completed": 0,
        }
    )
    report = P4016CudaRunReportV1.model_validate(values)
    assert report.promotion_authorized is False
    assert report.deployment_authorized is False


class _FakeTrainer:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.overrides = kwargs["overrides"]
        self.last = Path(self.overrides["project"]) / "training" / "weights" / "last.pt"
        self.callbacks: dict[str, list[Any]] = {}

    def add_callback(self, name: str, callback: Any) -> None:
        self.callbacks.setdefault(name, []).append(callback)

    def train(self) -> None:
        self.last.parent.mkdir(mode=0o700, parents=True)
        self.last.write_bytes(b"exact-smoke-checkpoint")
        for callback in self.callbacks.get("on_model_save", []):
            callback(self)


class _FakeCandidateTrainer:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.overrides = kwargs["overrides"]
        self.epoch = 0
        project = self.overrides.get("project")
        self.best = (
            Path(project) / "training" / "weights" / "best.pt"
            if project is not None
            else Path("best.pt")
        )
        self.callbacks: dict[str, list[Any]] = {}
        self.warehouse_samples_consumed = 64

    def add_callback(self, name: str, callback: Any) -> None:
        self.callbacks.setdefault(name, []).append(callback)

    def capture_resume_snapshot(self) -> CudaTrainerStateSnapshot:
        kinds = (
            CheckpointComponentKind.MODEL_WEIGHTS,
            CheckpointComponentKind.MODEL_GRADIENTS,
            CheckpointComponentKind.EMA_WEIGHTS,
            CheckpointComponentKind.OPTIMIZER_STATE,
            CheckpointComponentKind.LR_SCHEDULER_STATE,
            CheckpointComponentKind.PYTHON_RNG_STATE,
            CheckpointComponentKind.NUMPY_RNG_STATE,
            CheckpointComponentKind.TORCH_CPU_RNG_STATE,
            CheckpointComponentKind.DATA_SAMPLER_STATE,
            CheckpointComponentKind.DATALOADER_GENERATOR_STATE,
            CheckpointComponentKind.GRADIENT_ACCUMULATION_STATE,
            CheckpointComponentKind.TRAINER_STATE,
            CheckpointComponentKind.TRAINING_TRACE_STATE,
        )
        payloads: dict[tuple[CheckpointComponentKind, int | None], bytes] = {
            (kind, None): f"candidate:{kind.value}".encode() for kind in kinds
        }
        payloads[(CheckpointComponentKind.TORCH_CUDA_RNG_STATE, 0)] = b"candidate:cuda:0"
        return CudaTrainerStateSnapshot(
            components=tuple(
                CheckpointStateComponentV1(
                    kind=kind,
                    replica_index=replica,
                    blob=_blob(payload),
                )
                for (kind, replica), payload in payloads.items()
            ),
            component_payloads=payloads,
            observation=_resume_observation(completed_epochs=1),
        )

    def train(self) -> None:
        self.best.parent.mkdir(mode=0o700, parents=True)
        self.best.write_bytes(b"exact-selected-candidate-checkpoint")
        for callback in self.callbacks.get("on_fit_epoch_end", []):
            callback(self)


class _FailingInitializationTrainer:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("sensitive provider detail")


class _FailingCandidateSnapshotTrainer(_FakeCandidateTrainer):
    def capture_resume_snapshot(self) -> CudaTrainerStateSnapshot:
        raise ValueError("sensitive checkpoint detail")


class _FakeResumedCandidateTrainer(_FakeCandidateTrainer):
    def capture_resume_snapshot(self) -> CudaTrainerStateSnapshot:
        captured = super().capture_resume_snapshot()
        observation = _resume_observation(completed_epochs=2)
        return CudaTrainerStateSnapshot(
            components=captured.components,
            component_payloads=captured.component_payloads,
            observation=observation.model_copy(
                update={
                    "early_stopping": observation.early_stopping.model_copy(
                        update={"best_epoch": 1, "epochs_without_improvement": 1}
                    )
                }
            ),
        )

    def train(self) -> None:
        assert self.best.read_bytes() == b"exact-selected-candidate-checkpoint"
        self.epoch = 1
        self.warehouse_samples_consumed = 128
        for callback in self.callbacks.get("on_fit_epoch_end", []):
            callback(self)


class _FakeEarlyStoppedCandidateTrainer(_FakeCandidateTrainer):
    def train(self) -> None:
        super().train()
        self.epoch += 1
        for callback in self.callbacks.get("on_fit_epoch_end", []):
            callback(self)
        self.epoch -= 1


def _smoke_package(tmp_path: Path) -> tuple[P4016CudaActionV1, VerifiedCudaDataPackage]:
    records = _records()
    package_root = tmp_path / "package"
    (package_root / "contracts").mkdir(parents=True)
    (package_root / "weights").mkdir()
    membership_lines = tuple(
        canonical_bytes(item.model_dump(mode="json")) + b"\n"
        for item in records.membership
    )
    supervision_lines = tuple(
        canonical_bytes(item.model_dump(mode="json")) + b"\n"
        for item in records.supervision.values()
    )
    (package_root / "contracts" / "membership.jsonl").write_bytes(
        b"".join(membership_lines)
    )
    (package_root / "contracts" / "supervision.jsonl").write_bytes(
        b"".join(supervision_lines)
    )
    (package_root / "weights" / "yolo26s-base.pt").write_bytes(b"base")
    manifest = P4016CudaPackageManifestV1.model_construct(
        candidate_manifest=CanonicalRecordIdentity(sha256="d" * 64, byte_size=1),
        partial_label_policy_sha256=(
            build_development_v1_supervision_policy().content_digest
        ),
        training_samples=65,
        validation_samples=65,
        total_entries=266,
        shards=(),
    )
    action = P4016CudaActionV1(
        repository_commit="a" * 40,
        package_manifest=_identity(manifest.canonical_bytes()),
        container_build=CanonicalRecordIdentity(sha256="e" * 64, byte_size=1),
        partial_label_policy_sha256=(
            build_development_v1_supervision_policy().content_digest
        ),
    )
    package = VerifiedCudaDataPackage(package_root, manifest, ())
    return action, package


def test_cuda_smoke_execution_emits_exact_terminal_report(tmp_path: Path) -> None:
    action, package = _smoke_package(tmp_path)

    report = execute_cuda_smoke_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=1,
        model_directory=tmp_path / "model",
        output_directory=tmp_path / "output",
        checkpoint_directory=tmp_path / "checkpoints",
        trainer_type=_FakeTrainer,  # type: ignore[arg-type]
    )

    assert report.outcome is CudaRunOutcome.SUCCEEDED
    assert report.checkpoint is not None
    assert report.checkpoint.sha256 == hashlib.sha256(b"exact-smoke-checkpoint").hexdigest()
    assert (tmp_path / "checkpoints" / "last.pt").read_bytes() == b"exact-smoke-checkpoint"
    assert (tmp_path / "output" / "p4-016-run-report.json").read_bytes() == (
        report.canonical_bytes()
    )
    assert report.entrypoint == _identity(P4016CudaEntrypointContractV1().canonical_bytes())


def test_cuda_candidate_execution_uses_full_membership_and_retains_resume_evidence(
    tmp_path: Path,
) -> None:
    action, package = _smoke_package(tmp_path)
    report = execute_cuda_candidate_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=1,
        model_directory=tmp_path / "candidate-model",
        output_directory=tmp_path / "candidate-output",
        checkpoint_directory=tmp_path / "candidate-checkpoints",
        trainer_type=_FakeCandidateTrainer,  # type: ignore[arg-type]
    )

    assert report == P4016CudaCandidateRunReportV1.model_validate_json(
        report.canonical_bytes()
    )
    assert report.outcome is CudaRunOutcome.SUCCEEDED
    assert report.epochs_completed == 1
    assert report.training_samples == 65
    assert report.validation_samples == 65
    assert report.resume_bundle is not None
    checkpoint_root = tmp_path / "candidate-checkpoints"
    selected_checkpoint = checkpoint_root / "candidate-selected-best.pt"
    assert selected_checkpoint.read_bytes() == b"exact-selected-candidate-checkpoint"
    assert report.checkpoint == _hash_checkpoint(selected_checkpoint)
    assert (
        tmp_path / "candidate-model" / "training" / "weights" / "best.pt"
    ).read_bytes() == selected_checkpoint.read_bytes()
    pointer = P4016CudaCandidateCheckpointPointerV1.from_json(
        (checkpoint_root / "candidate-resume-current.json").read_bytes()
    )
    assert pointer.selected_checkpoint == report.checkpoint
    assert (checkpoint_root / "candidate-resume-a" / "resume-bundle.json").is_file()
    assert (checkpoint_root / "candidate-resume-current.json").is_file()
    selected = tuple(sorted(_records().membership, key=lambda item: item.record_id))
    archive = _load_candidate_resume_archive(
        checkpoint_directory=checkpoint_root,
        action=action,
        selected=selected,
        seed=4_016_001,
        attempt=1,
    )
    assert archive is not None
    assert archive.bundle.progress.completed_epochs == 1
    candidate_input = tmp_path / "candidate-output" / "candidate-input"
    assert (candidate_input / "train.txt").read_text().count("\n") == 65
    assert (candidate_input / "validation.txt").read_text().count("\n") == 65
    assert (
        tmp_path / "candidate-output" / "p4-016-candidate-report.json"
    ).read_bytes() == report.canonical_bytes()


def test_cuda_candidate_execution_ignores_early_stop_final_eval_callback(
    tmp_path: Path,
) -> None:
    action, package = _smoke_package(tmp_path)

    report = execute_cuda_candidate_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=1,
        model_directory=tmp_path / "candidate-model",
        output_directory=tmp_path / "candidate-output",
        checkpoint_directory=tmp_path / "candidate-checkpoints",
        trainer_type=_FakeEarlyStoppedCandidateTrainer,  # type: ignore[arg-type]
    )

    assert report.outcome is CudaRunOutcome.SUCCEEDED
    assert report.epochs_completed == 1
    assert report.resume_bundle is not None


def test_cuda_candidate_continuation_restores_and_retains_selected_checkpoint(
    tmp_path: Path,
) -> None:
    action, package = _smoke_package(tmp_path)
    checkpoint_directory = tmp_path / "candidate-checkpoints"
    first = execute_cuda_candidate_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=1,
        model_directory=tmp_path / "first-model",
        output_directory=tmp_path / "first-output",
        checkpoint_directory=checkpoint_directory,
        trainer_type=_FakeCandidateTrainer,  # type: ignore[arg-type]
    )

    resumed = execute_cuda_candidate_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=2,
        model_directory=tmp_path / "resumed-model",
        output_directory=tmp_path / "resumed-output",
        checkpoint_directory=checkpoint_directory,
        trainer_type=_FakeResumedCandidateTrainer,  # type: ignore[arg-type]
    )

    assert resumed.epochs_completed == 2
    assert resumed.checkpoint == first.checkpoint
    assert (
        tmp_path / "resumed-model" / "training" / "weights" / "best.pt"
    ).read_bytes() == b"exact-selected-candidate-checkpoint"


def test_cuda_candidate_continuation_rejects_changed_selected_checkpoint(
    tmp_path: Path,
) -> None:
    action, package = _smoke_package(tmp_path)
    checkpoint_directory = tmp_path / "candidate-checkpoints"
    execute_cuda_candidate_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=1,
        model_directory=tmp_path / "first-model",
        output_directory=tmp_path / "first-output",
        checkpoint_directory=checkpoint_directory,
        trainer_type=_FakeCandidateTrainer,  # type: ignore[arg-type]
    )
    (checkpoint_directory / "candidate-selected-best.pt").write_bytes(b"changed")

    with pytest.raises(CudaTrainingError, match="pointer changed identity"):
        execute_cuda_candidate_training(
            action=action,
            package=package,
            seed=4_016_001,
            attempt=2,
            model_directory=tmp_path / "resumed-model",
            output_directory=tmp_path / "resumed-output",
            checkpoint_directory=checkpoint_directory,
            trainer_type=_FakeResumedCandidateTrainer,  # type: ignore[arg-type]
        )


def test_cuda_candidate_resume_membership_identity_is_bounded_and_complete() -> None:
    template = _records().membership[0]
    selected = tuple(
        template.model_copy(
            update={
                "record_id": f"bounded-membership-{index:05d}",
                "media_relative_path": (
                    f"images/train/bounded-membership-{index:05d}.jpg"
                ),
                "label_relative_path": (
                    f"labels/train/bounded-membership-{index:05d}.txt"
                ),
                "partition": "train",
            }
        )
        for index in range(1_025)
    )

    identity = _resume_membership_identity(selected, partition="train")
    changed = selected[:-1] + (
        selected[-1].model_copy(update={"supervision_sha256": "f" * 64}),
    )

    assert identity == _resume_membership_identity(selected, partition="train")
    assert identity != _resume_membership_identity(changed, partition="train")
    assert identity.byte_size > 0


def test_cuda_candidate_checkpoint_copy_commits_after_verified_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    action, _ = _smoke_package(tmp_path)
    selected = tuple(sorted(_records().membership, key=lambda item: item.record_id))
    trainer = _FakeCandidateTrainer(overrides={})
    snapshot = trainer.capture_resume_snapshot()
    checkpoint_directory = tmp_path / "checkpoints"
    checkpoint_directory.mkdir()
    (checkpoint_directory / "candidate-selected-best.pt").write_bytes(b"selected")
    original_write_exact = cuda_execution._write_exact

    def publish_with_sagemaker_marker(path: Path, payload: bytes) -> None:
        original_write_exact(path, payload)
        if path == checkpoint_directory / "candidate-resume-a" / "resume-bundle.json":
            path.with_name(f"{path.name}.sagemaker-uploading").write_bytes(b"sync")

    monkeypatch.setattr(cuda_execution, "_write_exact", publish_with_sagemaker_marker)
    monkeypatch.setattr(
        os,
        "rename",
        lambda _source, _destination: pytest.fail("cross-device rename was attempted"),
    )

    archive, identity = _write_candidate_resume_archive(
        checkpoint_directory=checkpoint_directory,
        action=action,
        selected=selected,
        seed=4_016_001,
        attempt=1,
        snapshot=snapshot,
    )

    assert archive.root == checkpoint_directory / "candidate-resume-a"
    assert archive.bundle.progress.completed_epochs == 1
    assert identity == _identity(archive.bundle.canonical_bytes())
    assert not (tmp_path / ".checkpoints-candidate-resume-a.pending").exists()
    assert (archive.root / "resume-bundle.json.sagemaker-uploading").is_file()


def test_cuda_candidate_resume_accepts_exact_authorized_predecessor(
    tmp_path: Path,
) -> None:
    predecessor_action, _ = _smoke_package(tmp_path)
    selected = tuple(sorted(_records().membership, key=lambda item: item.record_id))
    captured = _FakeCandidateTrainer(overrides={}).capture_resume_snapshot()
    snapshot = CudaTrainerStateSnapshot(
        components=captured.components,
        component_payloads=captured.component_payloads,
        observation=_resume_observation(completed_epochs=14),
    )
    checkpoint_directory = tmp_path / "candidate-checkpoints"
    checkpoint_directory.mkdir()
    (checkpoint_directory / "candidate-selected-best.pt").write_bytes(b"selected")
    _write_candidate_resume_archive(
        checkpoint_directory=checkpoint_directory,
        action=predecessor_action,
        selected=selected,
        seed=4_016_001,
        attempt=7,
        snapshot=snapshot,
    )
    successor_action = P4016CudaActionV1.model_validate(
        {
            **predecessor_action.model_dump(mode="python"),
            "repository_commit": "b" * 40,
            "container_build": CanonicalRecordIdentity(
                sha256="c" * 64, byte_size=2
            ),
            "resume_predecessor": P4016CudaResumePredecessorV1(
                action=_identity(predecessor_action.canonical_bytes()),
                container_build=predecessor_action.container_build,
                source_attempt=7,
                target_attempts=(10, 11, 12),
                completed_epochs=14,
            ),
        }
    )

    for attempt in (10, 11, 12):
        archive = _load_candidate_resume_archive(
            checkpoint_directory=checkpoint_directory,
            action=successor_action,
            selected=selected,
            seed=4_016_001,
            attempt=attempt,
        )

        assert archive is not None
        assert archive.bundle.source_attempt == 7
        assert archive.bundle.progress.completed_epochs == 14


def test_cuda_candidate_resume_rejects_predecessor_outside_exact_bridge(
    tmp_path: Path,
) -> None:
    predecessor_action, _ = _smoke_package(tmp_path)
    selected = tuple(sorted(_records().membership, key=lambda item: item.record_id))
    captured = _FakeCandidateTrainer(overrides={}).capture_resume_snapshot()
    snapshot = CudaTrainerStateSnapshot(
        components=captured.components,
        component_payloads=captured.component_payloads,
        observation=_resume_observation(completed_epochs=14),
    )
    checkpoint_directory = tmp_path / "candidate-checkpoints"
    checkpoint_directory.mkdir()
    (checkpoint_directory / "candidate-selected-best.pt").write_bytes(b"selected")
    _write_candidate_resume_archive(
        checkpoint_directory=checkpoint_directory,
        action=predecessor_action,
        selected=selected,
        seed=4_016_001,
        attempt=7,
        snapshot=snapshot,
    )
    successor_action = P4016CudaActionV1.model_validate(
        {
            **predecessor_action.model_dump(mode="python"),
            "repository_commit": "b" * 40,
            "container_build": CanonicalRecordIdentity(
                sha256="c" * 64, byte_size=2
            ),
            "resume_predecessor": P4016CudaResumePredecessorV1(
                action=_identity(predecessor_action.canonical_bytes()),
                container_build=predecessor_action.container_build,
                source_attempt=7,
                target_attempts=(10, 11, 12),
                completed_epochs=13,
            ),
        }
    )

    with pytest.raises(CudaTrainingError, match="pointer changed identity"):
        _load_candidate_resume_archive(
            checkpoint_directory=checkpoint_directory,
            action=successor_action,
            selected=selected,
            seed=4_016_001,
            attempt=10,
        )
    predecessor = successor_action.resume_predecessor
    assert predecessor is not None
    with pytest.raises(CudaTrainingError, match="pointer changed identity"):
        _load_candidate_resume_archive(
            checkpoint_directory=checkpoint_directory,
            action=successor_action.model_copy(
                update={
                    "resume_predecessor": predecessor.model_copy(
                        update={
                            "completed_epochs": 14,
                            "target_attempts": (10, 11),
                        }
                    ),
                }
            ),
            selected=selected,
            seed=4_016_001,
            attempt=12,
        )


def test_cuda_candidate_resume_rejects_archive_without_commit_pointer(
    tmp_path: Path,
) -> None:
    action, package = _smoke_package(tmp_path)
    checkpoint_directory = tmp_path / "candidate-checkpoints"
    execute_cuda_candidate_training(
        action=action,
        package=package,
        seed=4_016_001,
        attempt=1,
        model_directory=tmp_path / "candidate-model",
        output_directory=tmp_path / "candidate-output",
        checkpoint_directory=checkpoint_directory,
        trainer_type=_FakeCandidateTrainer,  # type: ignore[arg-type]
    )
    (checkpoint_directory / "candidate-resume-current.json").unlink()
    selected = tuple(sorted(_records().membership, key=lambda item: item.record_id))

    with pytest.raises(CudaTrainingError, match="no valid pointer"):
        _load_candidate_resume_archive(
            checkpoint_directory=checkpoint_directory,
            action=action,
            selected=selected,
            seed=4_016_001,
            attempt=1,
        )


def test_cuda_candidate_checkpoint_copy_rejects_changed_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    action, _ = _smoke_package(tmp_path)
    selected = tuple(sorted(_records().membership, key=lambda item: item.record_id))
    snapshot = _FakeCandidateTrainer(overrides={}).capture_resume_snapshot()
    checkpoint_directory = tmp_path / "checkpoints"
    checkpoint_directory.mkdir()
    (checkpoint_directory / "candidate-selected-best.pt").write_bytes(b"selected")
    original_write_exact = cuda_execution._write_exact

    def publish_with_changed_file(path: Path, payload: bytes) -> None:
        original_write_exact(path, payload)
        if path == checkpoint_directory / "candidate-resume-a" / "resume-bundle.json":
            path.write_bytes(payload + b"changed")

    monkeypatch.setattr(cuda_execution, "_write_exact", publish_with_changed_file)

    with pytest.raises(CudaTrainingError, match="copy changed identity"):
        _write_candidate_resume_archive(
            checkpoint_directory=checkpoint_directory,
            action=action,
            selected=selected,
            seed=4_016_001,
            attempt=1,
            snapshot=snapshot,
        )
    assert not (checkpoint_directory / "candidate-resume-current.json").exists()


def test_cuda_candidate_execution_rejects_corrupt_restored_checkpoint(
    tmp_path: Path,
) -> None:
    action, package = _smoke_package(tmp_path)
    checkpoint_directory = tmp_path / "candidate-checkpoints"
    corrupt_slot = checkpoint_directory / "candidate-resume-a"
    corrupt_slot.mkdir(parents=True)
    (corrupt_slot / "resume-bundle.json").write_bytes(b"not-json")

    with pytest.raises(CudaTrainingError, match="no valid pointer"):
        execute_cuda_candidate_training(
            action=action,
            package=package,
            seed=4_016_001,
            attempt=1,
            model_directory=tmp_path / "candidate-model",
            output_directory=tmp_path / "candidate-output",
            checkpoint_directory=checkpoint_directory,
            trainer_type=_FakeCandidateTrainer,  # type: ignore[arg-type]
        )


def test_cuda_candidate_execution_emits_safe_snapshot_stage_failure(tmp_path: Path) -> None:
    action, package = _smoke_package(tmp_path)

    with pytest.raises(CudaTrainingError) as error:
        execute_cuda_candidate_training(
            action=action,
            package=package,
            seed=4_016_001,
            attempt=1,
            model_directory=tmp_path / "candidate-model",
            output_directory=tmp_path / "candidate-output",
            checkpoint_directory=tmp_path / "candidate-checkpoints",
            trainer_type=_FailingCandidateSnapshotTrainer,  # type: ignore[arg-type]
        )

    assert error.value.event == "p4-016.cuda-candidate-snapshot-capture-failed"
    assert "sensitive checkpoint detail" not in error.value.event


def test_cuda_smoke_initialization_failure_emits_safe_terminal_report(tmp_path: Path) -> None:
    action, package = _smoke_package(tmp_path)
    output_directory = tmp_path / "output"

    with pytest.raises(CudaTrainingError, match="trainer initialization failed") as error:
        execute_cuda_smoke_training(
            action=action,
            package=package,
            seed=4_016_001,
            attempt=1,
            model_directory=tmp_path / "model",
            output_directory=output_directory,
            checkpoint_directory=tmp_path / "checkpoints",
            trainer_type=_FailingInitializationTrainer,  # type: ignore[arg-type]
        )

    assert error.value.event == "p4-016.cuda-trainer-initialization-failed"
    report = P4016CudaRunReportV1.model_validate_json(
        (output_directory / "p4-016-run-report.json").read_bytes()
    )
    assert report.outcome is CudaRunOutcome.FAILED
    assert report.failure_code is CudaRunFailureCode.TRAINER_FAILED
    assert report.epochs_completed == 0
    assert report.checkpoint is None
