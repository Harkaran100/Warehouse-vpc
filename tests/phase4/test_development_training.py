from __future__ import annotations

import hashlib
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
import torch
from pydantic import ValidationError
from torch import nn

from warehouse_vpc.modeling import development_training
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.curation import RecordState, SourceClassUse
from warehouse_vpc.modeling.curation_manifests import (
    CanonicalPositiveCount,
    CurationOutcome,
    CurationRecordV1,
    SourceLabelDisposition,
    curation_record_id,
    dependency_global_sample_id,
)
from warehouse_vpc.modeling.development_training import (
    DevelopmentSplit,
    P4016SmokeActionV1,
    P4016SmokeFailureCode,
    P4016SmokeOutcome,
    P4016SmokeReportV1,
    PartialLabelDetectionTrainer,
    PreparedSmokeDataset,
    admit_smoke_child_report,
    build_smoke_action,
    load_smoke_child_report,
    persist_smoke_child_report,
    select_smoke_split,
    split_current_training_candidates,
)
from warehouse_vpc.modeling.partial_label import (
    PARTIAL_LABEL_BATCH_MASK_KEY,
    build_development_v1_sample_supervision,
    build_development_v1_supervision_policy,
)

_SOURCE_CLASS = {
    "addverb-warehouse": ("person", CanonicalClass.PERSON),
    "construction-ppe": ("helmet", CanonicalClass.HARD_HAT),
    "loco": ("pallet", CanonicalClass.PALLET),
}


class _SerializableTrainerModel(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.criterion: object | None = None

    def init_criterion(self) -> object:
        return object()


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _candidate(index: int, *, source_id: str, component: int) -> CurationRecordV1:
    sample_id = f"sample-{_digest(f'sample-{index}')}"
    source_label, canonical_class = _SOURCE_CLASS[source_id]
    return CurationRecordV1(
        record_id=curation_record_id(source_id, sample_id),
        source_id=source_id,
        source_sample_id=sample_id,
        record_state=RecordState.REFERENCED_ADAPTER_ACCEPTED,
        outcome=CurationOutcome.CANDIDATE,
        reason_codes=("positive-only-candidate",),
        publisher_partition="train",
        source_labels=(
            SourceLabelDisposition(
                source_label=source_label,
                count=1,
                use=SourceClassUse.POSITIVE_BOX_ONLY,
                canonical_class_id=canonical_class,
                reason_code="publisher-positive-only",
            ),
        ),
        mapped_positive_counts=(
            CanonicalPositiveCount(canonical_class_id=canonical_class, count=1),
        ),
        declared_annotation_count=1,
        media_sha256=_digest(f"media-{index}"),
        annotation_sha256=_digest(f"annotation-{index}"),
        dependency_global_sample_id=dependency_global_sample_id(source_id, sample_id),
        dependency_component_id=f"component-{_digest(f'component-{component}')} ".strip(),
        unresolved_similarity=False,
    )


def _rows(count: int = 400) -> tuple[CurationRecordV1, ...]:
    sources = tuple(_SOURCE_CLASS)
    return tuple(
        _candidate(index, source_id=sources[index % len(sources)], component=index // 2)
        for index in range(count)
    )


def test_split_is_deterministic_complete_and_dependency_isolated() -> None:
    rows = _rows()

    first = split_current_training_candidates(rows)
    second = split_current_training_candidates(tuple(reversed(rows)))

    assert first == second
    assert len(first.train) + len(first.validation) == len(rows)
    assert {item.record_id for item in first.train}.isdisjoint(
        item.record_id for item in first.validation
    )
    assert {item.dependency_component_id for item in first.train}.isdisjoint(
        item.dependency_component_id for item in first.validation
    )
    assert abs(len(first.train) / len(rows) - 0.8) < 0.05


def test_smoke_selection_is_fixed_and_covers_each_available_source_and_class() -> None:
    split = split_current_training_candidates(_rows())

    selected = select_smoke_split(split)

    assert len(selected.train) == 64
    assert len(selected.validation) == 64
    for source, smoke in ((split.train, selected.train), (split.validation, selected.validation)):
        assert {item.source_id for item in smoke} == {item.source_id for item in source}
        assert {
            value.canonical_class_id for item in smoke for value in item.mapped_positive_counts
        } == {value.canonical_class_id for item in source for value in item.mapped_positive_counts}


def test_smoke_action_is_exact_and_non_authorizing(tmp_path: Path) -> None:
    prepared = PreparedSmokeDataset(
        root=tmp_path,
        data_yaml=tmp_path / "data.yaml",
        base_model=tmp_path / "base.pt",
        membership=tmp_path / "membership.jsonl",
        membership_sha256=_digest("membership"),
        supervision={},
        train_count=64,
        validation_count=64,
    )

    action = build_smoke_action(repository_commit="a" * 40, prepared=prepared)

    assert P4016SmokeActionV1.model_validate_json(action.canonical_bytes()) == action
    assert action.execution_authorized is False
    assert action.network_access_allowed is False
    assert action.paid_compute_authorized is False
    assert action.blind_final_accesses == 0
    assert action.maximum_resident_bytes == 12 * 1024 * 1024 * 1024
    assert action.maximum_retained_artifact_bytes == 50 * 1024 * 1024 * 1024
    assert action.maximum_workers == 2
    assert action.effective_workers == 0
    assert len(action.canonical_bytes()) == 1_630
    assert action.content_digest == (
        "4ab142f0a315fcb6295029d514fa9739c01becbe32eb2cba1fa1a7da552cbf7d"
    )

    changed = action.model_dump(mode="python")
    changed["training_samples"] = 65
    with pytest.raises(ValidationError):
        P4016SmokeActionV1.model_validate(changed)
    changed = action.model_dump(mode="python")
    changed["mosaic"] = False
    with pytest.raises(ValidationError, match="numeric zeros"):
        P4016SmokeActionV1.model_validate(changed)
    changed = action.model_dump(mode="python")
    changed["epochs"] = True
    with pytest.raises(ValidationError, match="integers must be exact"):
        P4016SmokeActionV1.model_validate(changed)
    changed = action.model_dump(mode="python")
    changed["partial_label_policy_sha256"] = "f" * 64
    with pytest.raises(ValidationError, match="partial-label policy is stale"):
        P4016SmokeActionV1.model_validate(changed)


def test_smoke_report_cannot_mix_success_and_failure_claims() -> None:
    succeeded = P4016SmokeReportV1(
        action_sha256="a" * 64,
        outcome=P4016SmokeOutcome.SUCCEEDED,
        attempt=1,
        epochs_completed=1,
        checkpoint_sha256="b" * 64,
        elapsed_milliseconds=1,
        peak_resident_bytes=1,
    )
    assert P4016SmokeReportV1.from_json(succeeded.canonical_bytes()) == succeeded

    failed = P4016SmokeReportV1(
        action_sha256="a" * 64,
        outcome=P4016SmokeOutcome.FAILED,
        failure_code=P4016SmokeFailureCode.TRAINER_FAILED,
        attempt=1,
        epochs_completed=0,
        elapsed_milliseconds=1,
        peak_resident_bytes=1,
    )
    assert P4016SmokeReportV1.from_json(failed.canonical_bytes()) == failed

    changed = failed.model_dump(mode="python")
    changed["checkpoint_sha256"] = "b" * 64
    with pytest.raises(ValidationError, match="success claims"):
        P4016SmokeReportV1.model_validate(changed)


def test_mac_smoke_report_wire_bytes_remain_compatible() -> None:
    action_sha256 = "4ab142f0a315fcb6295029d514fa9739c01becbe32eb2cba1fa1a7da552cbf7d"
    succeeded = P4016SmokeReportV1(
        action_sha256=action_sha256,
        outcome=P4016SmokeOutcome.SUCCEEDED,
        attempt=1,
        epochs_completed=1,
        checkpoint_sha256="b" * 64,
        elapsed_milliseconds=1,
        peak_resident_bytes=1,
    )
    failed = P4016SmokeReportV1(
        action_sha256=action_sha256,
        outcome=P4016SmokeOutcome.FAILED,
        failure_code=P4016SmokeFailureCode.TRAINER_FAILED,
        attempt=1,
        epochs_completed=0,
        elapsed_milliseconds=1,
        peak_resident_bytes=1,
    )

    assert len(succeeded.canonical_bytes()) == 523
    assert hashlib.sha256(succeeded.canonical_bytes()).hexdigest() == (
        "6b3b3ace0cc364a714b84f101d0b3e8067a249e9d2510f1d991676d29345249d"
    )
    assert len(failed.canonical_bytes()) == 470
    assert hashlib.sha256(failed.canonical_bytes()).hexdigest() == (
        "5ca5d03b3385f61ceac5fec2eb0f496e118526369fcc1cbc05ac1040ecb86622"
    )


def test_smoke_execution_revalidates_partial_label_policy_before_environment(
    tmp_path: Path,
) -> None:
    prepared = PreparedSmokeDataset(
        root=tmp_path,
        data_yaml=tmp_path / "data.yaml",
        base_model=tmp_path / "base.pt",
        membership=tmp_path / "membership.jsonl",
        membership_sha256=_digest("membership"),
        supervision={},
        train_count=64,
        validation_count=64,
    )
    valid = build_smoke_action(repository_commit="a" * 40, prepared=prepared)
    unsafe = P4016SmokeActionV1.model_construct(
        **{
            **valid.model_dump(mode="python"),
            "partial_label_policy_sha256": "f" * 64,
        }
    )

    report = development_training.execute_smoke_training(
        action=unsafe,
        prepared=prepared,
        output_root=tmp_path / "output",
        attempt=1,
    )

    assert valid.partial_label_policy_sha256 == (
        build_development_v1_supervision_policy().content_digest
    )
    assert report.outcome is P4016SmokeOutcome.FAILED
    assert report.failure_code is P4016SmokeFailureCode.ACTION_INVALID


def test_child_failure_report_is_preserved_and_exit_status_is_bound(tmp_path: Path) -> None:
    prepared = PreparedSmokeDataset(
        root=tmp_path,
        data_yaml=tmp_path / "data.yaml",
        base_model=tmp_path / "base.pt",
        membership=tmp_path / "membership.jsonl",
        membership_sha256=_digest("membership"),
        supervision={},
        train_count=64,
        validation_count=64,
    )
    action = build_smoke_action(repository_commit="a" * 40, prepared=prepared)
    failed = P4016SmokeReportV1(
        action_sha256=action.content_digest,
        outcome=P4016SmokeOutcome.FAILED,
        failure_code=P4016SmokeFailureCode.DATASET_INVALID,
        attempt=1,
        epochs_completed=0,
        elapsed_milliseconds=13,
        peak_resident_bytes=17,
    )

    assert (
        admit_smoke_child_report(action=action, returncode=1, payload=failed.canonical_bytes())
        == failed
    )
    with pytest.raises(ValueError, match="process result"):
        admit_smoke_child_report(
            action=action,
            returncode=0,
            payload=failed.canonical_bytes(),
        )

    result = tmp_path / "result.json"
    persist_smoke_child_report(result, failed)
    assert load_smoke_child_report(path=result, action=action, returncode=1) == failed
    assert result.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError, match="already exists"):
        persist_smoke_child_report(result, failed)
    result.chmod(0o644)
    with pytest.raises(ValueError, match="child report state"):
        load_smoke_child_report(path=result, action=action, returncode=1)


def test_mac_mps_trainer_requires_zero_effective_workers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = build_development_v1_sample_supervision(
        sample_id="curation-" + "a" * 64,
        source_id="addverb-warehouse",
        mapped_positive_class_ids=(CanonicalClass.PERSON,),
    )

    def initialize(
        trainer: object,
        _cfg: object,
        overrides: dict[str, object],
        _callbacks: object,
    ) -> None:
        trainer.args = SimpleNamespace(workers=overrides["workers"])  # type: ignore[attr-defined]

    monkeypatch.setattr(
        "warehouse_vpc.modeling.development_training.DetectionTrainer.__init__",
        initialize,
    )

    trainer = PartialLabelDetectionTrainer(
        overrides={"workers": 0}, supervision={sample.sample_id: sample}
    )
    assert trainer.args.workers == 0
    with pytest.raises(ValueError, match="requires zero workers"):
        PartialLabelDetectionTrainer(
            overrides={"workers": 2}, supervision={sample.sample_id: sample}
        )

    def drift(
        trainer: object,
        _cfg: object,
        _overrides: dict[str, object],
        _callbacks: object,
    ) -> None:
        trainer.args = SimpleNamespace(workers=1)  # type: ignore[attr-defined]

    monkeypatch.setattr(
        "warehouse_vpc.modeling.development_training.DetectionTrainer.__init__",
        drift,
    )
    with pytest.raises(ValueError, match="boundary changed"):
        PartialLabelDetectionTrainer(
            overrides={"workers": 0}, supervision={sample.sample_id: sample}
        )


def test_materialized_partial_label_criterion_removes_local_method_before_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = _SerializableTrainerModel()

    def install(value: nn.Module) -> None:
        def initialize(_current: nn.Module) -> dict[str, bool]:
            return {"masked": True}

        adapted = value  # retain the instance type for a real serialization check
        vars(adapted)["init_criterion"] = MethodType(initialize, adapted)
        vars(adapted)["_warehouse_partial_label_adapter"] = True

    monkeypatch.setattr(development_training, "install_partial_label_trainer_adapter", install)

    development_training._materialize_partial_label_criterion(model)
    destination = tmp_path / "model.pt"
    torch.save(model, destination)
    reloaded = torch.load(destination, map_location="cpu", weights_only=False)

    assert isinstance(reloaded, _SerializableTrainerModel)
    assert reloaded.criterion == {"masked": True}
    assert "init_criterion" not in vars(reloaded)
    assert "_warehouse_partial_label_adapter" not in vars(reloaded)
    assert reloaded.init_criterion() is not None


def test_batch_adapter_uses_filename_identity_and_rejects_unknown_samples() -> None:
    sample = build_development_v1_sample_supervision(
        sample_id="curation-" + "a" * 64,
        source_id="addverb-warehouse",
        mapped_positive_class_ids=(CanonicalClass.PERSON,),
    )
    batch = {
        "img": torch.zeros((1, 3, 8, 8)),
        "batch_idx": torch.tensor([0.0]),
        "cls": torch.tensor([[0.0]]),
        "im_file": (f"/protected/{sample.sample_id}.jpg",),
    }

    attached = development_training._attach_batch_supervision(batch, {sample.sample_id: sample})

    assert attached[PARTIAL_LABEL_BATCH_MASK_KEY].shape == (1, 12)
    assert attached["warehouse_sample_ids"] == (sample.sample_id,)

    batch["im_file"] = ("/protected/curation-" + "b" * 64 + ".jpg",)
    with pytest.raises(ValueError, match="outside the smoke boundary"):
        development_training._attach_batch_supervision(batch, {sample.sample_id: sample})


def test_smoke_selection_rejects_too_small_partition() -> None:
    rows = _rows(60)
    with pytest.raises(ValueError, match="too small"):
        select_smoke_split(DevelopmentSplit(train=rows, validation=rows))


def test_prepared_directory_rejects_every_unlisted_artifact(tmp_path: Path) -> None:
    expected = tmp_path / "expected.txt"
    expected.write_text("listed", encoding="utf-8")

    development_training._require_exact_directory_entries(tmp_path, {expected.name})

    (tmp_path / "extra.jpg").write_bytes(b"unlisted")
    with pytest.raises(ValueError, match="unlisted artifact"):
        development_training._require_exact_directory_entries(tmp_path, {expected.name})


def test_prepared_data_yaml_is_bound_to_exact_root(tmp_path: Path) -> None:
    first = development_training._data_yaml_payload(tmp_path / "first")
    second = development_training._data_yaml_payload(tmp_path / "second")

    assert first != second
    assert b"images/train" in first
    assert b"images/validation" in first


def test_cache_cleanup_removes_only_exact_private_regular_files(tmp_path: Path) -> None:
    labels = tmp_path / "labels"
    labels.mkdir()
    train_cache = labels / "train.cache"
    train_cache.write_bytes(b"cache")

    development_training.remove_prepared_smoke_caches(tmp_path)

    assert not train_cache.exists()
    unrelated = labels / "other.cache"
    unrelated.write_bytes(b"keep")
    unsafe_target = tmp_path / "unsafe"
    unsafe_target.write_bytes(b"unsafe")
    (labels / "validation.cache").symlink_to(unsafe_target)
    with pytest.raises(ValueError, match="cache is unsafe"):
        development_training.remove_prepared_smoke_caches(tmp_path)
    assert unrelated.read_bytes() == b"keep"
