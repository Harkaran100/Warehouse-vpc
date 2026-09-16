"""Fail-closed partial-label loss masking for the bounded YOLO26s trainer path."""

from __future__ import annotations

import hashlib
import hmac
import importlib.metadata
import math
from types import MethodType
from typing import Annotated, Any, Literal, cast

import torch
from pydantic import Field, StringConstraints, field_validator, model_validator
from torch import Tensor, nn
from torch.nn import functional as functional_loss
from ultralytics.utils.loss import E2ELoss, v8DetectionLoss

from warehouse_vpc.contracts.canonical import JsonValue, canonical_bytes, parse_json_strict
from warehouse_vpc.contracts.envelope import Sha256Digest
from warehouse_vpc.contracts.model import ContractModel
from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.curation import (
    AnnotationCompleteness,
    SourceClassUse,
    build_current_source_aware_curation_policy,
    current_source_aware_curation_policy_sha256,
)

PARTIAL_LABEL_POLICY_ID: Literal["single-sample-mask-safe-v1"] = (
    "single-sample-mask-safe-v1"
)
PARTIAL_LABEL_BATCH_MASK_KEY = "warehouse_zero_target_class_mask"
PARTIAL_LABEL_SAMPLE_IDS_KEY = "warehouse_sample_ids"
P4_014B_ULTRALYTICS_VERSION = "8.4.114"
MAX_PARTIAL_LABEL_BATCH_SIZE = 512
MAX_PARTIAL_LABEL_RECORD_BYTES = 256 * 1024

P4_014B_CLASS_ORDER = (
    CanonicalClass.PERSON,
    CanonicalClass.FORKLIFT,
    CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
    CanonicalClass.PALLET,
    CanonicalClass.SMALL_LOAD_CARRIER,
    CanonicalClass.EYE_PROTECTION,
    CanonicalClass.HARD_HAT,
    CanonicalClass.HIGH_VISIBILITY_GARMENT,
    CanonicalClass.PROTECTIVE_GLOVES,
    CanonicalClass.SAFETY_FOOTWEAR,
    CanonicalClass.CART,
    CanonicalClass.LADDER,
)

type SampleToken = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z0-9][a-z0-9]*(?:[._-][a-z0-9]+)*$",
    ),
]


class PartialLabelAdapterError(ValueError):
    """The requested loss mask or trainer integration is unsafe."""


class DevelopmentV1SourceSupervisionV1(ContractModel):
    """Classes one current source may supervise under the explicit V1 assumption."""

    source_id: SampleToken
    zero_target_loss_class_ids: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=12)
    annotation_completeness: Literal[AnnotationCompleteness.UNKNOWN] = (
        AnnotationCompleteness.UNKNOWN
    )
    authority: Literal["DEVELOPMENT_SOURCE_CLASS_ASSUMPTION"] = (
        "DEVELOPMENT_SOURCE_CLASS_ASSUMPTION"
    )

    @field_validator("zero_target_loss_class_ids")
    @classmethod
    def _sort_unique_classes(
        cls, values: tuple[CanonicalClass, ...]
    ) -> tuple[CanonicalClass, ...]:
        if any(value not in P4_014B_CLASS_ORDER for value in values):
            raise ValueError("development supervision contains an unsupported class")
        ordered = tuple(sorted(values, key=P4_014B_CLASS_ORDER.index))
        if len(set(ordered)) != len(ordered):
            raise ValueError("development supervision classes must be unique")
        return ordered


class DevelopmentV1SupervisionPolicyV1(ContractModel):
    """Current-data-only training assumption; never evaluation or production evidence."""

    schema_version: Literal[1] = 1
    policy_id: Literal["p4-development-v1-source-supervision"] = (
        "p4-development-v1-source-supervision"
    )
    curation_policy_sha256: Sha256Digest
    sources: tuple[DevelopmentV1SourceSupervisionV1, ...] = Field(min_length=3, max_length=3)
    current_admitted_data_only: Literal[True] = True
    evaluation_qualified: Literal[False] = False
    production_qualified: Literal[False] = False
    deployment_authorized: Literal[False] = False
    training_authorized: Literal[False] = False

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("development supervision version must be exact")
        return value

    @field_validator(
        "current_admitted_data_only",
        "evaluation_qualified",
        "production_qualified",
        "deployment_authorized",
        "training_authorized",
        mode="before",
    )
    @classmethod
    def _require_exact_flags(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("development supervision flags must be booleans")
        return value

    @field_validator("sources", mode="before")
    @classmethod
    def _revalidate_sources(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @field_validator("sources")
    @classmethod
    def _sort_sources(
        cls, values: tuple[DevelopmentV1SourceSupervisionV1, ...]
    ) -> tuple[DevelopmentV1SourceSupervisionV1, ...]:
        ordered = tuple(sorted(values, key=lambda item: item.source_id))
        if len({item.source_id for item in ordered}) != len(ordered):
            raise ValueError("development supervision sources must be unique")
        return ordered

    @model_validator(mode="after")
    def _require_non_authorizing_scope(self) -> DevelopmentV1SupervisionPolicyV1:
        if (
            not self.current_admitted_data_only
            or self.evaluation_qualified
            or self.production_qualified
            or self.deployment_authorized
            or self.training_authorized
        ):
            raise ValueError("development supervision policy cannot expand authority")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_PARTIAL_LABEL_RECORD_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> DevelopmentV1SupervisionPolicyV1:
        value = parse_json_strict(raw, max_bytes=MAX_PARTIAL_LABEL_RECORD_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise PartialLabelAdapterError("development supervision policy version is invalid")
        return cls.model_validate(value)


def build_development_v1_supervision_policy() -> DevelopmentV1SupervisionPolicyV1:
    """Bind the V1 assumption to the exact current source-aware policy."""

    curation = build_current_source_aware_curation_policy()
    sources = tuple(
        DevelopmentV1SourceSupervisionV1(
            source_id=source.source_id,
            zero_target_loss_class_ids=tuple(
                sorted(
                    {
                        rule.canonical_class_id
                        for rule in source.class_rules
                        if rule.use is SourceClassUse.POSITIVE_BOX_ONLY
                        and rule.canonical_class_id is not None
                    },
                    key=P4_014B_CLASS_ORDER.index,
                )
            ),
        )
        for source in curation.sources
    )
    return DevelopmentV1SupervisionPolicyV1(
        curation_policy_sha256=current_source_aware_curation_policy_sha256(),
        sources=sources,
    )


def admit_development_v1_supervision_policy(
    raw: bytes | str,
) -> DevelopmentV1SupervisionPolicyV1:
    """Accept only the exact current V1 assumption bytes."""

    candidate = DevelopmentV1SupervisionPolicyV1.from_json(raw)
    current = build_development_v1_supervision_policy()
    supplied = raw.encode("utf-8") if isinstance(raw, str) else raw
    if (
        not hmac.compare_digest(supplied, candidate.canonical_bytes())
        or candidate != current
        or not hmac.compare_digest(candidate.content_digest, current.content_digest)
    ):
        raise PartialLabelAdapterError("development supervision policy is not current")
    return candidate


class PartialLabelSampleSupervisionV1(ContractModel):
    """Class supervision carried with one, and only one, source sample."""

    schema_version: Literal[1] = 1
    sample_id: SampleToken
    source_id: SampleToken
    policy_sha256: Sha256Digest
    mapped_positive_class_ids: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=12)
    zero_target_loss_class_ids: tuple[CanonicalClass, ...] = Field(min_length=1, max_length=12)
    source_sample_count: Literal[1] = 1

    @field_validator("schema_version", "source_sample_count", mode="before")
    @classmethod
    def _require_exact_integers(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("partial-label supervision integers must be exact")
        return value

    @field_validator("mapped_positive_class_ids", "zero_target_loss_class_ids")
    @classmethod
    def _sort_unique_classes(
        cls, values: tuple[CanonicalClass, ...]
    ) -> tuple[CanonicalClass, ...]:
        if any(value not in P4_014B_CLASS_ORDER for value in values):
            raise ValueError("partial-label supervision contains an unsupported class")
        ordered = tuple(sorted(values, key=P4_014B_CLASS_ORDER.index))
        if len(set(ordered)) != len(ordered):
            raise ValueError("partial-label supervision classes must be unique")
        return ordered

    @model_validator(mode="after")
    def _validate_development_assumption(self) -> PartialLabelSampleSupervisionV1:
        policy = build_development_v1_supervision_policy()
        rules = {item.source_id: item for item in policy.sources}
        source = rules.get(self.source_id)
        if source is None:
            raise ValueError("sample source is outside the development V1 policy")
        if self.policy_sha256 != policy.content_digest:
            raise ValueError("sample supervision is not bound to the current V1 policy")
        if self.zero_target_loss_class_ids != source.zero_target_loss_class_ids:
            raise ValueError("sample zero-target classes do not match its source assumption")
        if not set(self.mapped_positive_class_ids).issubset(
            source.zero_target_loss_class_ids
        ):
            raise ValueError("sample positives are outside its source assumption")
        return self


def build_development_v1_sample_supervision(
    *,
    sample_id: str,
    source_id: str,
    mapped_positive_class_ids: tuple[CanonicalClass, ...],
) -> PartialLabelSampleSupervisionV1:
    """Build one sample mask from the exact current-data V1 policy."""

    policy = build_development_v1_supervision_policy()
    source = next((item for item in policy.sources if item.source_id == source_id), None)
    if source is None:
        raise PartialLabelAdapterError("sample source is outside the development V1 policy")
    return PartialLabelSampleSupervisionV1(
        sample_id=sample_id,
        source_id=source_id,
        policy_sha256=policy.content_digest,
        mapped_positive_class_ids=mapped_positive_class_ids,
        zero_target_loss_class_ids=source.zero_target_loss_class_ids,
    )


class PartialLabelBatchSupervisionV1(ContractModel):
    """Exact ordered supervision for one trainer batch."""

    schema_version: Literal[1] = 1
    policy_id: Literal["single-sample-mask-safe-v1"] = PARTIAL_LABEL_POLICY_ID
    class_order: tuple[CanonicalClass, ...] = P4_014B_CLASS_ORDER
    development_policy_sha256: Sha256Digest
    samples: tuple[PartialLabelSampleSupervisionV1, ...] = Field(
        min_length=1, max_length=MAX_PARTIAL_LABEL_BATCH_SIZE
    )
    sample_composing_augmentation_allowed: Literal[False] = False

    @field_validator("schema_version", mode="before")
    @classmethod
    def _require_exact_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("partial-label batch version must be exact")
        return value

    @field_validator("sample_composing_augmentation_allowed", mode="before")
    @classmethod
    def _require_exact_false(cls, value: object) -> object:
        if type(value) is not bool:
            raise ValueError("sample composition flag must be a boolean")
        return value

    @field_validator("samples", mode="before")
    @classmethod
    def _revalidate_samples(cls, value: object) -> object:
        if isinstance(value, tuple | list):
            return tuple(
                item.model_dump(mode="python") if isinstance(item, ContractModel) else item
                for item in value
            )
        return value

    @model_validator(mode="after")
    def _validate_batch(self) -> PartialLabelBatchSupervisionV1:
        if self.class_order != P4_014B_CLASS_ORDER:
            raise ValueError("partial-label class order must equal the frozen P4-014B order")
        policy = build_development_v1_supervision_policy()
        if self.development_policy_sha256 != policy.content_digest:
            raise ValueError("batch is not bound to the current development V1 policy")
        if len({item.sample_id for item in self.samples}) != len(self.samples):
            raise ValueError("partial-label batch sample identities must be unique")
        if any(item.policy_sha256 != self.development_policy_sha256 for item in self.samples):
            raise ValueError("batch samples and development policy disagree")
        if self.sample_composing_augmentation_allowed:
            raise ValueError("sample-composing augmentation is prohibited")
        return self

    def canonical_bytes(self) -> bytes:
        validated = type(self).model_validate(self.model_dump(mode="python"))
        return canonical_bytes(
            cast(JsonValue, validated.model_dump(mode="json")),
            max_bytes=MAX_PARTIAL_LABEL_RECORD_BYTES,
        )

    @property
    def content_digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_json(cls, raw: bytes | str) -> PartialLabelBatchSupervisionV1:
        value = parse_json_strict(raw, max_bytes=MAX_PARTIAL_LABEL_RECORD_BYTES)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise PartialLabelAdapterError("partial-label batch version is invalid")
        return cls.model_validate(value)


def _require_tensor(value: object, *, name: str) -> Tensor:
    if not isinstance(value, Tensor):
        raise PartialLabelAdapterError(f"{name} must be a torch tensor")
    return value


def _validate_batch_targets(
    batch: dict[str, Any], supervision: PartialLabelBatchSupervisionV1
) -> Tensor:
    images = _require_tensor(batch.get("img"), name="batch images")
    if images.ndim < 1 or images.shape[0] != len(supervision.samples):
        raise PartialLabelAdapterError("batch image count and supervision count disagree")
    raw_sample_ids = batch.get(PARTIAL_LABEL_SAMPLE_IDS_KEY)
    if not isinstance(raw_sample_ids, tuple) or not all(
        isinstance(value, str) for value in raw_sample_ids
    ):
        raise PartialLabelAdapterError("batch requires an ordered immutable sample-id tuple")
    if raw_sample_ids != tuple(item.sample_id for item in supervision.samples):
        raise PartialLabelAdapterError("batch sample order and supervision order disagree")

    batch_indices = _require_tensor(batch.get("batch_idx"), name="batch indices").reshape(-1)
    class_indices = _require_tensor(batch.get("cls"), name="batch classes").reshape(-1)
    if batch_indices.numel() != class_indices.numel():
        raise PartialLabelAdapterError("batch target indices and classes disagree")
    if not torch.isfinite(batch_indices).all() or not torch.isfinite(class_indices).all():
        raise PartialLabelAdapterError("batch target indices and classes must be finite")
    if batch_indices.is_floating_point() and not torch.equal(
        batch_indices, batch_indices.trunc()
    ):
        raise PartialLabelAdapterError("batch target indices must be integral")
    if class_indices.is_floating_point() and not torch.equal(class_indices, class_indices.trunc()):
        raise PartialLabelAdapterError("batch classes must be integral")

    batch_indices_long = batch_indices.to(dtype=torch.long)
    class_indices_long = class_indices.to(dtype=torch.long)
    if batch_indices_long.numel() and (
        int(batch_indices_long.min()) < 0
        or int(batch_indices_long.max()) >= len(supervision.samples)
    ):
        raise PartialLabelAdapterError("batch target index is outside the supervised batch")
    if class_indices_long.numel() and (
        int(class_indices_long.min()) < 0
        or int(class_indices_long.max()) >= len(supervision.class_order)
    ):
        raise PartialLabelAdapterError("batch class index is outside the frozen class order")

    for sample_index, sample in enumerate(supervision.samples):
        observed = {
            supervision.class_order[int(class_index)]
            for class_index in class_indices_long[batch_indices_long == sample_index]
        }
        if not observed.issubset(sample.mapped_positive_class_ids):
            raise PartialLabelAdapterError(
                "batch contains a positive target absent from its supervision record"
            )
    return images


def attach_partial_label_supervision(
    batch: dict[str, Any],
    supervision: PartialLabelBatchSupervisionV1,
    *,
    admitted_development_policy: DevelopmentV1SupervisionPolicyV1,
) -> dict[str, Any]:
    """Attach a device-local zero-target mask after proving batch/sample alignment."""

    safe = PartialLabelBatchSupervisionV1.model_validate(
        supervision.model_dump(mode="python")
    )
    if PARTIAL_LABEL_BATCH_MASK_KEY in batch:
        raise PartialLabelAdapterError("batch already contains a partial-label mask")
    try:
        admitted = admit_development_v1_supervision_policy(
            admitted_development_policy.canonical_bytes()
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise PartialLabelAdapterError("development supervision policy is invalid") from error
    if safe.development_policy_sha256 != admitted.content_digest:
        raise PartialLabelAdapterError("batch development policy identity does not match")
    images = _validate_batch_targets(batch, safe)
    class_indices = {class_id: index for index, class_id in enumerate(safe.class_order)}
    mask = torch.zeros(
        (len(safe.samples), len(safe.class_order)),
        dtype=torch.bool,
        device=images.device,
    )
    for sample_index, sample in enumerate(safe.samples):
        for class_id in sample.zero_target_loss_class_ids:
            mask[sample_index, class_indices[class_id]] = True
    attached = dict(batch)
    attached[PARTIAL_LABEL_BATCH_MASK_KEY] = mask
    return attached


def validate_partial_label_augmentation_arguments(arguments: object) -> None:
    """Reject every Ultralytics transform capable of composing multiple samples."""

    for name in ("mosaic", "mixup", "cutmix", "copy_paste"):
        value = getattr(arguments, name, None)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise PartialLabelAdapterError(
                "partial-label trainer arguments omit an exact composition probability"
            )
        if not math.isfinite(float(value)) or float(value) != 0.0:
            raise PartialLabelAdapterError("sample-composing augmentation must be disabled")
    if getattr(arguments, "augmentations", None) is not None:
        raise PartialLabelAdapterError("custom augmentation pipelines are not adapter-qualified")


def _validated_loss_mask(logits: Tensor, targets: Tensor, zero_target_mask: Tensor) -> Tensor:
    if logits.shape != targets.shape or logits.ndim != 3:
        raise PartialLabelAdapterError("classification logits and targets must be equal BxAxC")
    if zero_target_mask.dtype is not torch.bool:
        raise PartialLabelAdapterError("zero-target class mask must be boolean")
    if zero_target_mask.shape != (logits.shape[0], logits.shape[2]):
        raise PartialLabelAdapterError("zero-target class mask must be BxC")
    if logits.device != targets.device or logits.device != zero_target_mask.device:
        raise PartialLabelAdapterError("classification tensors must share one device")
    if not torch.isfinite(logits).all() or not torch.isfinite(targets).all():
        raise PartialLabelAdapterError("classification tensors must be finite")
    if bool(torch.any(targets < 0)) or bool(torch.any(targets > 1)):
        raise PartialLabelAdapterError("classification targets must be within zero and one")
    positive_terms = targets > 0
    qualified_zero_terms = zero_target_mask.unsqueeze(1).expand_as(targets) & ~positive_terms
    return positive_terms | qualified_zero_terms


def masked_binary_cross_entropy_with_logits(
    logits: Tensor, targets: Tensor, zero_target_mask: Tensor
) -> Tensor:
    """Return unreduced BCE with every unauthorized zero-target term exactly zeroed."""

    retained = _validated_loss_mask(logits, targets, zero_target_mask)
    loss = functional_loss.binary_cross_entropy_with_logits(logits, targets, reduction="none")
    return loss * retained.to(dtype=loss.dtype)


class _BoundMaskedBce(nn.Module):
    """Ultralytics-compatible BCE seam whose mask is bound for exactly one loss call."""

    def __init__(self) -> None:
        super().__init__()
        self._zero_target_mask: Tensor | None = None

    def bind(self, value: Tensor) -> None:
        if self._zero_target_mask is not None:
            raise PartialLabelAdapterError("partial-label mask is already bound")
        self._zero_target_mask = value

    def clear(self) -> None:
        self._zero_target_mask = None

    def forward(self, logits: Tensor, targets: Tensor) -> Tensor:
        if self._zero_target_mask is None:
            raise PartialLabelAdapterError("partial-label loss called without a bound mask")
        return masked_binary_cross_entropy_with_logits(
            logits, targets, self._zero_target_mask
        )


class PartialLabelV8DetectionLoss(v8DetectionLoss):
    """Exact Ultralytics detection loss with only the BCE term mask replaced."""

    def __init__(
        self, model: nn.Module, tal_topk: int = 10, tal_topk2: int | None = None
    ) -> None:
        require_partial_label_runtime()
        super().__init__(model, tal_topk=tal_topk, tal_topk2=tal_topk2)
        if self.nc != len(P4_014B_CLASS_ORDER):
            raise PartialLabelAdapterError("trainer class count is not the frozen P4-014B order")
        names = getattr(model, "names", None)
        if not isinstance(names, dict) or tuple(names) != tuple(range(len(P4_014B_CLASS_ORDER))):
            raise PartialLabelAdapterError("trainer class names do not declare an exact index order")
        if tuple(names[index] for index in range(len(names))) != tuple(
            item.value for item in P4_014B_CLASS_ORDER
        ):
            raise PartialLabelAdapterError("trainer class names do not match the frozen P4-014B order")
        self._partial_label_bce = _BoundMaskedBce()
        self.bce = self._partial_label_bce  # type: ignore[assignment]

    def loss(
        self, preds: dict[str, Tensor], batch: dict[str, Tensor]
    ) -> tuple[Tensor, dict[str, Tensor]]:
        value = batch.get(PARTIAL_LABEL_BATCH_MASK_KEY)
        if not isinstance(value, Tensor):
            raise PartialLabelAdapterError("trainer batch has no partial-label mask")
        self._partial_label_bce.bind(value)
        try:
            return super().loss(preds, batch)
        finally:
            self._partial_label_bce.clear()


def require_partial_label_runtime() -> None:
    """Fail closed if the inspected Ultralytics loss implementation changed."""

    try:
        version = importlib.metadata.version("ultralytics")
    except importlib.metadata.PackageNotFoundError as error:
        raise PartialLabelAdapterError("the partial-label runtime is unavailable") from error
    if version != P4_014B_ULTRALYTICS_VERSION:
        raise PartialLabelAdapterError("the Ultralytics runtime is not adapter-qualified")


def build_partial_label_criterion(model: nn.Module) -> Any:
    """Build the masked criterion for a frozen-class-order Ultralytics model."""

    require_partial_label_runtime()
    if getattr(model, "end2end", False):
        return E2ELoss(model, loss_fn=PartialLabelV8DetectionLoss)
    return PartialLabelV8DetectionLoss(model)


def install_partial_label_trainer_adapter(model: nn.Module) -> None:
    """Install the criterion factory before Ultralytics lazily initializes loss."""

    if getattr(model, "criterion", None) is not None:
        raise PartialLabelAdapterError("trainer criterion was already initialized")
    if getattr(model, "_warehouse_partial_label_adapter", False):
        raise PartialLabelAdapterError("partial-label trainer adapter is already installed")
    validate_partial_label_augmentation_arguments(getattr(model, "args", None))

    def initialize(current: nn.Module) -> Any:
        return build_partial_label_criterion(current)

    adapted_model = cast(Any, model)
    adapted_model.init_criterion = MethodType(initialize, model)
    adapted_model._warehouse_partial_label_adapter = True


__all__ = [
    "MAX_PARTIAL_LABEL_BATCH_SIZE",
    "MAX_PARTIAL_LABEL_RECORD_BYTES",
    "P4_014B_CLASS_ORDER",
    "P4_014B_ULTRALYTICS_VERSION",
    "PARTIAL_LABEL_BATCH_MASK_KEY",
    "PARTIAL_LABEL_POLICY_ID",
    "PARTIAL_LABEL_SAMPLE_IDS_KEY",
    "DevelopmentV1SourceSupervisionV1",
    "DevelopmentV1SupervisionPolicyV1",
    "PartialLabelAdapterError",
    "PartialLabelBatchSupervisionV1",
    "PartialLabelSampleSupervisionV1",
    "PartialLabelV8DetectionLoss",
    "admit_development_v1_supervision_policy",
    "attach_partial_label_supervision",
    "build_development_v1_sample_supervision",
    "build_development_v1_supervision_policy",
    "build_partial_label_criterion",
    "install_partial_label_trainer_adapter",
    "masked_binary_cross_entropy_with_logits",
    "require_partial_label_runtime",
    "validate_partial_label_augmentation_arguments",
]
