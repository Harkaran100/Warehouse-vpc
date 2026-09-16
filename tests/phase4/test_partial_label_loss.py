from __future__ import annotations

from types import SimpleNamespace

import pytest
import torch
from pydantic import ValidationError
from torch import nn

from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.partial_label import (
    P4_014B_CLASS_ORDER,
    PARTIAL_LABEL_BATCH_MASK_KEY,
    PARTIAL_LABEL_SAMPLE_IDS_KEY,
    DevelopmentV1SupervisionPolicyV1,
    PartialLabelAdapterError,
    PartialLabelBatchSupervisionV1,
    PartialLabelSampleSupervisionV1,
    PartialLabelV8DetectionLoss,
    admit_development_v1_supervision_policy,
    attach_partial_label_supervision,
    build_development_v1_sample_supervision,
    build_development_v1_supervision_policy,
    build_partial_label_criterion,
    install_partial_label_trainer_adapter,
    masked_binary_cross_entropy_with_logits,
    require_partial_label_runtime,
    validate_partial_label_augmentation_arguments,
)


def _policy() -> DevelopmentV1SupervisionPolicyV1:
    return build_development_v1_supervision_policy()


def _sample(
    sample_id: str,
    *,
    source_id: str = "addverb-warehouse",
    positives: tuple[CanonicalClass, ...] = (CanonicalClass.PERSON,),
) -> PartialLabelSampleSupervisionV1:
    return build_development_v1_sample_supervision(
        sample_id=sample_id,
        source_id=source_id,
        mapped_positive_class_ids=positives,
    )


def _supervision(
    samples: tuple[PartialLabelSampleSupervisionV1, ...],
) -> PartialLabelBatchSupervisionV1:
    return PartialLabelBatchSupervisionV1(
        development_policy_sha256=_policy().content_digest,
        samples=samples,
    )


def _batch(
    samples: tuple[PartialLabelSampleSupervisionV1, ...],
    *,
    batch_indices: tuple[float, ...] = (),
    classes: tuple[float, ...] = (),
) -> dict[str, object]:
    return {
        "img": torch.zeros((len(samples), 3, 8, 8)),
        "batch_idx": torch.tensor(batch_indices),
        "cls": torch.tensor(classes).reshape(-1, 1),
        PARTIAL_LABEL_SAMPLE_IDS_KEY: tuple(item.sample_id for item in samples),
    }


def _tensor(value: object) -> torch.Tensor:
    assert isinstance(value, torch.Tensor)
    return value


def test_development_policy_is_canonical_current_and_non_authorizing() -> None:
    policy = _policy()
    source_classes = {
        source.source_id: source.zero_target_loss_class_ids for source in policy.sources
    }

    assert DevelopmentV1SupervisionPolicyV1.from_json(policy.canonical_bytes()) == policy
    assert admit_development_v1_supervision_policy(policy.canonical_bytes()) == policy
    assert policy.current_admitted_data_only
    assert not policy.evaluation_qualified
    assert not policy.production_qualified
    assert not policy.deployment_authorized
    assert not policy.training_authorized
    assert source_classes == {
        "addverb-warehouse": (
            CanonicalClass.PERSON,
            CanonicalClass.FORKLIFT,
            CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
            CanonicalClass.PALLET,
            CanonicalClass.CART,
            CanonicalClass.LADDER,
        ),
        "construction-ppe": (
            CanonicalClass.PERSON,
            CanonicalClass.EYE_PROTECTION,
            CanonicalClass.HARD_HAT,
            CanonicalClass.HIGH_VISIBILITY_GARMENT,
            CanonicalClass.PROTECTIVE_GLOVES,
            CanonicalClass.SAFETY_FOOTWEAR,
        ),
        "loco": (
            CanonicalClass.FORKLIFT,
            CanonicalClass.PALLET,
            CanonicalClass.SMALL_LOAD_CARRIER,
        ),
    }


def test_development_policy_admission_rejects_noncanonical_or_tampered_input() -> None:
    policy = _policy()
    with pytest.raises(PartialLabelAdapterError, match="not current"):
        admit_development_v1_supervision_policy(b" " + policy.canonical_bytes())

    value = policy.model_dump(mode="python")
    value["curation_policy_sha256"] = "b" * 64
    tampered = DevelopmentV1SupervisionPolicyV1.model_validate(value)
    with pytest.raises(PartialLabelAdapterError, match="not current"):
        admit_development_v1_supervision_policy(tampered.canonical_bytes())


def test_sample_supervision_is_derived_from_one_current_source() -> None:
    sample = _sample("sample-a")

    assert sample.source_id == "addverb-warehouse"
    assert sample.policy_sha256 == _policy().content_digest
    assert sample.mapped_positive_class_ids == (CanonicalClass.PERSON,)
    assert CanonicalClass.FORKLIFT in sample.zero_target_loss_class_ids
    assert CanonicalClass.HARD_HAT not in sample.zero_target_loss_class_ids

    with pytest.raises(PartialLabelAdapterError, match="outside"):
        _sample("sample-b", source_id="unknown-source")
    with pytest.raises(ValidationError, match="outside its source assumption"):
        _sample("sample-c", positives=(CanonicalClass.HARD_HAT,))

    changed = sample.model_dump(mode="python")
    changed["zero_target_loss_class_ids"] = (CanonicalClass.PERSON,)
    with pytest.raises(ValidationError, match="do not match"):
        PartialLabelSampleSupervisionV1.model_validate(changed)


def test_batch_contract_is_canonical_and_bound_to_current_policy() -> None:
    samples = (
        _sample("sample-a"),
        _sample("sample-b", source_id="loco", positives=(CanonicalClass.FORKLIFT,)),
    )
    supervision = _supervision(samples)

    assert PartialLabelBatchSupervisionV1.from_json(supervision.canonical_bytes()) == supervision
    assert len(supervision.content_digest) == 64
    assert supervision.class_order == P4_014B_CLASS_ORDER

    changed = supervision.model_dump(mode="python")
    changed["development_policy_sha256"] = "b" * 64
    with pytest.raises(ValidationError, match="not bound"):
        PartialLabelBatchSupervisionV1.model_validate(changed)
    changed = supervision.model_dump(mode="python")
    changed["sample_composing_augmentation_allowed"] = True
    with pytest.raises(ValidationError):
        PartialLabelBatchSupervisionV1.model_validate(changed)


def test_batch_attachment_binds_source_masks_sample_order_targets_and_device() -> None:
    samples = (
        _sample("sample-a"),
        _sample(
            "sample-b",
            source_id="construction-ppe",
            positives=(CanonicalClass.HARD_HAT,),
        ),
        _sample("sample-c", source_id="loco", positives=(CanonicalClass.FORKLIFT,)),
    )
    supervision = _supervision(samples)
    batch = _batch(samples, batch_indices=(0.0, 1.0, 2.0), classes=(0.0, 6.0, 1.0))

    attached = attach_partial_label_supervision(
        batch,
        supervision,
        admitted_development_policy=_policy(),
    )
    mask = _tensor(attached[PARTIAL_LABEL_BATCH_MASK_KEY])

    assert mask.dtype is torch.bool
    assert mask.device == _tensor(batch["img"]).device
    assert mask.shape == (3, len(P4_014B_CLASS_ORDER))
    assert mask[0, P4_014B_CLASS_ORDER.index(CanonicalClass.FORKLIFT)]
    assert not mask[0, P4_014B_CLASS_ORDER.index(CanonicalClass.HARD_HAT)]
    assert mask[1, P4_014B_CLASS_ORDER.index(CanonicalClass.HARD_HAT)]
    assert not mask[1, P4_014B_CLASS_ORDER.index(CanonicalClass.FORKLIFT)]
    assert mask[2, P4_014B_CLASS_ORDER.index(CanonicalClass.FORKLIFT)]
    assert not mask[2, P4_014B_CLASS_ORDER.index(CanonicalClass.PERSON)]
    assert PARTIAL_LABEL_BATCH_MASK_KEY not in batch


@pytest.mark.parametrize(
    ("mutation", "message"),
    (
        ({PARTIAL_LABEL_SAMPLE_IDS_KEY: ("sample-b", "sample-a")}, "sample order"),
        ({"cls": torch.tensor([[1.0]])}, "positive target"),
        ({"batch_idx": torch.tensor([2.0])}, "outside the supervised batch"),
        ({"batch_idx": torch.tensor([0.5])}, "must be integral"),
    ),
)
def test_batch_attachment_rejects_misalignment_and_undeclared_positives(
    mutation: dict[str, object], message: str
) -> None:
    samples = (_sample("sample-a"), _sample("sample-b"))
    batch = _batch(samples, batch_indices=(0.0,), classes=(0.0,))
    batch.update(mutation)

    with pytest.raises(PartialLabelAdapterError, match=message):
        attach_partial_label_supervision(
            batch,
            _supervision(samples),
            admitted_development_policy=_policy(),
        )


def test_batch_attachment_requires_exact_separately_admitted_policy() -> None:
    samples = (_sample("sample-a"),)
    supervision = _supervision(samples)
    altered = _policy().model_dump(mode="python")
    altered["curation_policy_sha256"] = "b" * 64
    noncurrent = DevelopmentV1SupervisionPolicyV1.model_validate(altered)

    with pytest.raises(PartialLabelAdapterError, match="invalid"):
        attach_partial_label_supervision(
            _batch(samples),
            supervision,
            admitted_development_policy=noncurrent,
        )


def test_batch_attachment_rejects_reuse_size_mismatch_and_duplicate_samples() -> None:
    samples = (_sample("sample-a"),)
    supervision = _supervision(samples)
    already_attached = _batch(samples)
    already_attached[PARTIAL_LABEL_BATCH_MASK_KEY] = torch.zeros(
        (1, len(P4_014B_CLASS_ORDER)), dtype=torch.bool
    )

    with pytest.raises(PartialLabelAdapterError, match="already contains"):
        attach_partial_label_supervision(
            already_attached,
            supervision,
            admitted_development_policy=_policy(),
        )

    wrong_size = _batch(samples)
    wrong_size["img"] = torch.zeros((2, 3, 8, 8))
    with pytest.raises(PartialLabelAdapterError, match="image count"):
        attach_partial_label_supervision(
            wrong_size,
            supervision,
            admitted_development_policy=_policy(),
        )

    with pytest.raises(ValidationError, match="identities must be unique"):
        _supervision((_sample("same"), _sample("same")))


def test_unknown_zero_terms_are_exactly_suppressed_including_foreground_anchor() -> None:
    logits = torch.zeros((1, 2, 3), requires_grad=True)
    targets = torch.tensor([[[0.75, 0.0, 0.0], [0.0, 0.0, 0.0]]])
    zero_mask = torch.zeros((1, 3), dtype=torch.bool)

    losses = masked_binary_cross_entropy_with_logits(logits, targets, zero_mask)
    losses.sum().backward()  # type: ignore[no-untyped-call]

    assert losses[0, 0, 0] > 0
    assert torch.count_nonzero(losses).item() == 1
    assert logits.grad is not None
    assert logits.grad[0, 0, 0] != 0
    assert logits.grad[0, 0, 1] == 0
    assert logits.grad[0, 1, 0] == 0
    assert torch.count_nonzero(logits.grad).item() == 1


def test_development_assumed_source_class_contributes_zero_loss_and_gradient() -> None:
    logits = torch.zeros((1, 2, 3), requires_grad=True)
    targets = torch.zeros_like(logits)
    zero_mask = torch.tensor([[False, True, False]])

    losses = masked_binary_cross_entropy_with_logits(logits, targets, zero_mask)
    losses.sum().backward()  # type: ignore[no-untyped-call]

    assert torch.count_nonzero(losses).item() == 2
    assert torch.all(losses[0, :, 1] > 0)
    assert torch.count_nonzero(losses[0, :, (0, 2)]).item() == 0
    assert logits.grad is not None
    assert torch.all(logits.grad[0, :, 1] > 0)
    assert torch.count_nonzero(logits.grad[0, :, (0, 2)]).item() == 0


def test_loss_rejects_bad_shapes_types_ranges_and_nonfinite_values() -> None:
    logits = torch.zeros((1, 2, 3))
    targets = torch.zeros_like(logits)
    mask = torch.zeros((1, 3), dtype=torch.bool)

    invalid = (
        (logits[:, 0], targets[:, 0], mask),
        (logits, targets, mask.to(dtype=torch.float32)),
        (logits, targets, torch.zeros((2, 3), dtype=torch.bool)),
        (logits, targets + 2, mask),
        (
            logits,
            targets.masked_fill(torch.ones_like(targets, dtype=torch.bool), float("nan")),
            mask,
        ),
    )
    for args in invalid:
        with pytest.raises(PartialLabelAdapterError):
            masked_binary_cross_entropy_with_logits(*args)


class _DummyHead(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.stride = torch.tensor([8.0, 16.0, 32.0])
        self.nc = len(P4_014B_CLASS_ORDER)
        self.reg_max = 1


class _DummyDetectionModel(nn.Module):
    def __init__(self, *, end2end: bool = False) -> None:
        super().__init__()
        self.weight = nn.Parameter(torch.zeros(1))
        self.args = SimpleNamespace(
            box=7.5,
            cls=0.5,
            dfl=1.5,
            epochs=80,
            mosaic=0.0,
            mixup=0.0,
            cutmix=0.0,
            copy_paste=0.0,
            augmentations=None,
        )
        self.model = nn.ModuleList([_DummyHead()])
        self.names = {index: item.value for index, item in enumerate(P4_014B_CLASS_ORDER)}
        self.end2end = end2end
        self.criterion: object | None = None

    def init_criterion(self) -> object:
        return object()


def test_exact_runtime_and_trainer_adapter_install_before_lazy_criterion() -> None:
    require_partial_label_runtime()
    model = _DummyDetectionModel()

    install_partial_label_trainer_adapter(model)
    criterion = model.init_criterion()

    assert isinstance(criterion, PartialLabelV8DetectionLoss)
    with pytest.raises(PartialLabelAdapterError, match="already installed"):
        install_partial_label_trainer_adapter(model)

    initialized = _DummyDetectionModel()
    initialized.criterion = object()
    with pytest.raises(PartialLabelAdapterError, match="already initialized"):
        install_partial_label_trainer_adapter(initialized)


def test_runtime_version_drift_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "warehouse_vpc.modeling.partial_label.importlib.metadata.version",
        lambda _package: "8.4.115",
    )

    with pytest.raises(PartialLabelAdapterError, match="not adapter-qualified"):
        require_partial_label_runtime()


def test_end_to_end_model_uses_masked_loss_in_both_assignment_branches() -> None:
    criterion = build_partial_label_criterion(_DummyDetectionModel(end2end=True))

    assert isinstance(criterion.one2many, PartialLabelV8DetectionLoss)
    assert isinstance(criterion.one2one, PartialLabelV8DetectionLoss)


def test_unbound_ultralytics_bce_seam_fails_closed() -> None:
    criterion = build_partial_label_criterion(_DummyDetectionModel())
    logits = torch.zeros((1, 2, len(P4_014B_CLASS_ORDER)))

    with pytest.raises(PartialLabelAdapterError, match="without a bound mask"):
        criterion.bce(logits, torch.zeros_like(logits))


def test_loss_mask_binding_is_cleared_after_a_failed_loss_call() -> None:
    criterion = build_partial_label_criterion(_DummyDetectionModel())
    batch = {
        PARTIAL_LABEL_BATCH_MASK_KEY: torch.zeros(
            (1, len(P4_014B_CLASS_ORDER)), dtype=torch.bool
        )
    }

    with pytest.raises(KeyError):
        criterion.loss({}, batch)
    with pytest.raises(PartialLabelAdapterError, match="without a bound mask"):
        criterion.bce(
            torch.zeros((1, 1, len(P4_014B_CLASS_ORDER))),
            torch.zeros((1, 1, len(P4_014B_CLASS_ORDER))),
        )


def test_real_ultralytics_loss_path_suppresses_unknowns_and_keeps_source_zeros() -> None:
    criterion = build_partial_label_criterion(_DummyDetectionModel())
    predictions = {
        "boxes": torch.zeros((1, 4, 1), requires_grad=True),
        "scores": torch.zeros((1, len(P4_014B_CLASS_ORDER), 1), requires_grad=True),
        "feats": [torch.zeros((1, 1, 1, 1))],
    }
    batch = {
        "batch_idx": torch.empty((0,)),
        "cls": torch.empty((0, 1)),
        "bboxes": torch.empty((0, 4)),
        PARTIAL_LABEL_BATCH_MASK_KEY: torch.zeros(
            (1, len(P4_014B_CLASS_ORDER)), dtype=torch.bool
        ),
    }

    unknown_loss, _ = criterion.loss(predictions, batch)
    batch[PARTIAL_LABEL_BATCH_MASK_KEY][0, 0] = True
    negative_loss, _ = criterion.loss(predictions, batch)

    assert torch.equal(unknown_loss, torch.zeros_like(unknown_loss))
    assert negative_loss[1] > 0
    assert negative_loss[0] == 0
    assert negative_loss[2] == 0


@pytest.mark.parametrize("name", ("mosaic", "mixup", "cutmix", "copy_paste"))
def test_every_sample_composing_augmentation_is_rejected(name: str) -> None:
    arguments = _DummyDetectionModel().args
    setattr(arguments, name, 0.01)

    with pytest.raises(PartialLabelAdapterError, match="must be disabled"):
        validate_partial_label_augmentation_arguments(arguments)


def test_custom_augmentation_pipeline_is_rejected() -> None:
    arguments = _DummyDetectionModel().args
    arguments.augmentations = [object()]

    with pytest.raises(PartialLabelAdapterError, match="not adapter-qualified"):
        validate_partial_label_augmentation_arguments(arguments)


def test_model_class_order_is_bound_not_only_class_count() -> None:
    model = _DummyDetectionModel()
    model.names[0], model.names[1] = model.names[1], model.names[0]

    with pytest.raises(PartialLabelAdapterError, match="frozen P4-014B order"):
        build_partial_label_criterion(model)
