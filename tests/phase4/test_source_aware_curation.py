from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from warehouse_vpc.modeling.contracts import CanonicalClass
from warehouse_vpc.modeling.curation import (
    AnnotationCompleteness,
    CanonicalTargetRule,
    NegativeSupervision,
    RecordDecisionStage,
    RecordState,
    RecordUse,
    SourceAwareCurationPolicyV1,
    SourceClassRule,
    SourceClassUse,
    SourceDomainRole,
    TargetSupport,
    admit_current_source_aware_curation_policy,
    build_current_source_aware_curation_policy,
    current_literal_class_names,
    current_source_aware_curation_policy_sha256,
    decide_record_use,
)

EXPECTED_POLICY_SHA256 = "d55f253778524934a3e4dece2dc5f039bd4c0fa0378518f8b56b2f897f666200"


def _policy() -> SourceAwareCurationPolicyV1:
    return build_current_source_aware_curation_policy()


def test_current_policy_is_exact_canonical_and_digest_bound() -> None:
    policy = _policy()

    assert policy.content_digest == EXPECTED_POLICY_SHA256
    assert current_source_aware_curation_policy_sha256() == EXPECTED_POLICY_SHA256
    assert SourceAwareCurationPolicyV1.from_json(policy.canonical_bytes()) == policy
    assert admit_current_source_aware_curation_policy(policy.canonical_bytes()) == policy


def test_policy_covers_every_literal_source_class_once() -> None:
    policy = _policy()
    sources = {source.source_id: source for source in policy.sources}

    assert set(sources) == set(current_literal_class_names())
    for source_id, literal_classes in current_literal_class_names().items():
        assert {rule.source_label for rule in sources[source_id].class_rules} == set(
            literal_classes
        )
        assert sources[source_id].annotation_completeness is AnnotationCompleteness.UNKNOWN
        assert all(
            rule.completeness is AnnotationCompleteness.UNKNOWN
            for rule in sources[source_id].class_rules
        )
        assert all(
            rule.negative_supervision is NegativeSupervision.PROHIBITED
            for rule in sources[source_id].class_rules
        )


def test_source_roles_and_positive_only_mappings_are_explicit() -> None:
    policy = _policy()
    sources = {source.source_id: source for source in policy.sources}
    assert sources["addverb-warehouse"].domain_role is SourceDomainRole.WAREHOUSE_PRIMARY
    assert sources["loco"].domain_role is SourceDomainRole.LOGISTICS_REINFORCEMENT
    assert sources["construction-ppe"].domain_role is SourceDomainRole.OUT_OF_DOMAIN_PPE_TRANSFER

    mappings = {
        (source.source_id, rule.source_label): rule.canonical_class_id
        for source in policy.sources
        for rule in source.class_rules
        if rule.use is SourceClassUse.POSITIVE_BOX_ONLY
    }
    assert mappings == {
        ("addverb-warehouse", "AMR"): CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
        ("addverb-warehouse", "cart"): CanonicalClass.CART,
        ("addverb-warehouse", "forklift"): CanonicalClass.FORKLIFT,
        ("addverb-warehouse", "ladder"): CanonicalClass.LADDER,
        ("addverb-warehouse", "pallet"): CanonicalClass.PALLET,
        ("addverb-warehouse", "person"): CanonicalClass.PERSON,
        ("construction-ppe", "Person"): CanonicalClass.PERSON,
        ("construction-ppe", "boots"): CanonicalClass.SAFETY_FOOTWEAR,
        ("construction-ppe", "gloves"): CanonicalClass.PROTECTIVE_GLOVES,
        ("construction-ppe", "goggles"): CanonicalClass.EYE_PROTECTION,
        ("construction-ppe", "helmet"): CanonicalClass.HARD_HAT,
        ("construction-ppe", "vest"): CanonicalClass.HIGH_VISIBILITY_GARMENT,
        ("loco", "forklift"): CanonicalClass.FORKLIFT,
        ("loco", "pallet"): CanonicalClass.PALLET,
        ("loco", "small_load_carrier"): CanonicalClass.SMALL_LOAD_CARRIER,
    }


def test_ambiguous_state_and_out_of_scope_labels_are_not_detector_targets() -> None:
    policy = _policy()
    rules = {
        (source.source_id, rule.source_label): rule
        for source in policy.sources
        for rule in source.class_rules
    }

    for key in (
        ("addverb-warehouse", "palletjack"),
        ("loco", "pallet_truck"),
    ):
        assert rules[key].use is SourceClassUse.BLOCKING_MAPPING_GAP
        assert rules[key].reason_code == "powered-state-unresolved"
        assert rules[key].canonical_class_id is None

    assert rules[("loco", "stillage")].use is SourceClassUse.EXCLUDED_OUT_OF_SCOPE
    for label in ("none", "no_helmet", "no_goggle", "no_gloves", "no_boots"):
        rule = rules[("construction-ppe", label)]
        assert rule.use is SourceClassUse.CONTEXT_ONLY
        assert rule.canonical_class_id is None


def test_record_eligibility_never_promotes_unpaired_or_invalid_records() -> None:
    for source in _policy().sources:
        rules = {rule.state: rule.use for rule in source.record_rules}
        assert rules == {
            RecordState.REFERENCED_ADAPTER_ACCEPTED: RecordUse.CANDIDATE_IF_MAPPED_POSITIVE,
            RecordState.UNREFERENCED_MEDIA: RecordUse.EXCLUDE,
            RecordState.UNREFERENCED_LABEL_NO_MEDIA: RecordUse.EXCLUDE,
            RecordState.ADAPTER_REJECTED: RecordUse.QUARANTINE,
        }
        assert source.publisher_partitions_are_final_splits is False


def test_record_decision_precedence_is_deterministic_and_fail_closed() -> None:
    policy = _policy()
    assert policy.record_decision_precedence == (
        RecordDecisionStage.ADAPTER_REJECTED,
        RecordDecisionStage.UNPAIRED_RECORD,
        RecordDecisionStage.BLOCKING_MAPPING,
        RecordDecisionStage.NO_MAPPED_POSITIVE,
        RecordDecisionStage.POSITIVE_ONLY_CANDIDATE,
    )
    assert (
        decide_record_use(
            policy, "addverb-warehouse", RecordState.ADAPTER_REJECTED, ("palletjack",)
        )
        is RecordUse.QUARANTINE
    )
    assert (
        decide_record_use(
            policy, "addverb-warehouse", RecordState.UNREFERENCED_MEDIA, ("palletjack",)
        )
        is RecordUse.EXCLUDE
    )
    assert (
        decide_record_use(
            policy,
            "addverb-warehouse",
            RecordState.REFERENCED_ADAPTER_ACCEPTED,
            ("person", "palletjack"),
        )
        is RecordUse.GAP
    )
    assert (
        decide_record_use(
            policy,
            "addverb-warehouse",
            RecordState.REFERENCED_ADAPTER_ACCEPTED,
            ("person",),
        )
        is RecordUse.CANDIDATE_IF_MAPPED_POSITIVE
    )
    assert (
        decide_record_use(
            policy,
            "construction-ppe",
            RecordState.REFERENCED_ADAPTER_ACCEPTED,
            ("Person", "no_helmet"),
        )
        is RecordUse.CANDIDATE_IF_MAPPED_POSITIVE
    )
    assert (
        decide_record_use(policy, "loco", RecordState.REFERENCED_ADAPTER_ACCEPTED, ("stillage",))
        is RecordUse.EXCLUDE
    )
    assert (
        decide_record_use(
            policy,
            "addverb-warehouse",
            RecordState.REFERENCED_ADAPTER_ACCEPTED,
            ("new-label",),
        )
        is RecordUse.GAP
    )


def test_record_decisions_reject_tampered_or_unknown_policy_sources() -> None:
    policy = _policy()
    addverb = next(source for source in policy.sources if source.source_id == "addverb-warehouse")
    rules = tuple(
        rule.model_copy(
            update={
                "use": SourceClassUse.POSITIVE_BOX_ONLY,
                "canonical_class_id": CanonicalClass.PERSON,
            }
        )
        if rule.source_label == "palletjack"
        else rule
        for rule in addverb.class_rules
    )
    altered_source = addverb.model_copy(update={"class_rules": rules})
    altered = policy.model_copy(
        update={
            "sources": tuple(
                altered_source if source.source_id == "addverb-warehouse" else source
                for source in policy.sources
            )
        }
    )

    with pytest.raises(ValueError, match="approved current policy"):
        decide_record_use(
            altered,
            "addverb-warehouse",
            RecordState.REFERENCED_ADAPTER_ACCEPTED,
            ("palletjack",),
        )
    with pytest.raises(ValueError, match="source is not"):
        decide_record_use(
            policy,
            "unknown-source",
            RecordState.REFERENCED_ADAPTER_ACCEPTED,
            ("person",),
        )


def test_target_support_exposes_positive_only_parent_and_blocked_states() -> None:
    targets = {target.canonical_class_id: target for target in _policy().target_rules}

    assert set(targets) == set(CanonicalClass)
    assert targets[CanonicalClass.POWERED_PALLET_TRUCK].support is TargetSupport.BLOCKING_GAP
    assert targets[CanonicalClass.HEARING_PROTECTION].support is TargetSupport.BLOCKING_GAP
    assert targets[CanonicalClass.PPE_ITEM].support is TargetSupport.ABSTRACT_PARENT_ONLY
    assert targets[CanonicalClass.OBSTRUCTION_OBJECT].support is TargetSupport.ABSTRACT_PARENT_ONLY
    assert targets[CanonicalClass.POWERED_VEHICLE].support is TargetSupport.DERIVED_PARENT_ONLY
    assert targets[CanonicalClass.LOAD_UNIT].support is TargetSupport.DERIVED_PARENT_ONLY

    positive_targets = {
        target.canonical_class_id
        for target in targets.values()
        if target.support is TargetSupport.POSITIVE_ONLY
    }
    assert positive_targets == {
        CanonicalClass.PERSON,
        CanonicalClass.FORKLIFT,
        CanonicalClass.MOBILE_INDUSTRIAL_ROBOT,
        CanonicalClass.PALLET,
        CanonicalClass.SMALL_LOAD_CARRIER,
        CanonicalClass.HARD_HAT,
        CanonicalClass.HIGH_VISIBILITY_GARMENT,
        CanonicalClass.EYE_PROTECTION,
        CanonicalClass.PROTECTIVE_GLOVES,
        CanonicalClass.SAFETY_FOOTWEAR,
        CanonicalClass.CART,
        CanonicalClass.LADDER,
    }


def test_training_remains_blocked_from_naive_yolo_export() -> None:
    policy = _policy()

    assert policy.direct_standard_yolo_export_allowed is False
    assert policy.anchor_target_loss_mask_required is True
    assert (
        policy.partial_label_loss.unknown_coverage_zero_targets
        == "SUPPRESS_EVERY_ZERO_VALUED_ANCHOR_CLASS_TERM"
    )
    assert policy.partial_label_loss.mapped_positive_classification == (
        "RETAIN_ASSIGNED_POSITIVE_TERMS"
    )
    assert policy.partial_label_loss.box_regression == "MAPPED_POSITIVES_ONLY"
    assert policy.partial_label_loss.identity_preserving_augmentations == (
        "MASK_PROPAGATION_REQUIRED"
    )
    assert policy.partial_label_loss.composite_augmentations == (
        "PROHIBITED_UNTIL_EXACT_MASK_PROPAGATION_VERIFIED"
    )
    assert policy.partial_label_loss.negative_supervision == "SEPARATELY_QUALIFIED_ONLY"
    assert policy.model_assisted_flagging_allowed is True
    assert policy.model_assisted_exclusion_mode == "POLICY_REASON_REQUIRED"
    assert policy.model_assisted_certification_allowed is False
    assert policy.model_assisted_label_changes_allowed is False
    assert "anchor-target-loss-mask-not-implemented" in policy.residual_gaps
    assert "no-class-complete-negative-supervision" in policy.residual_gaps


def test_batch_one_retains_only_an_unbound_decision_and_manual_batches_are_stopped() -> None:
    calibration = _policy().calibration

    assert calibration.completed_batch_count == 1
    assert calibration.stopped_batch_count == 21
    assert calibration.evidence_status == "DECISION_ONLY_UNBOUND"
    assert calibration.replayable_judgments is False
    assert calibration.claim_limit == "decision-only-no-judgment-replay"
    assert set(calibration.reason_codes) == {
        "annotation-completeness-conflated",
        "domain-fit-conflated",
        "training-eligibility-conflated",
    }

    assert "batch1-ledger-not-bound" in _policy().residual_gaps


@pytest.mark.parametrize(
    ("path", "invalid_value"),
    (
        (("schema_version",), 1.0),
        (("policy_version",), True),
        (("calibration", "completed_batch_count"), True),
        (("calibration", "stopped_batch_count"), 21.0),
        (("calibration", "replayable_judgments"), 0),
        (("sources", 0, "publisher_partitions_are_final_splits"), 0),
        (("direct_standard_yolo_export_allowed",), 0),
        (("anchor_target_loss_mask_required",), 1),
        (("model_assisted_flagging_allowed",), 1),
        (("model_assisted_certification_allowed",), 0),
        (("model_assisted_label_changes_allowed",), 0),
    ),
)
def test_wire_admission_rejects_type_coerced_literals(
    path: tuple[str | int, ...], invalid_value: object
) -> None:
    payload = json.loads(_policy().canonical_bytes())
    target = payload
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = invalid_value

    with pytest.raises((ValueError, ValidationError)):
        admit_current_source_aware_curation_policy(json.dumps(payload))


def test_invalid_source_rules_and_target_claims_fail_closed() -> None:
    with pytest.raises(ValidationError, match="requires a canonical target"):
        SourceClassRule(
            source_label="person",
            use=SourceClassUse.POSITIVE_BOX_ONLY,
            reason_code="invalid",
        )
    with pytest.raises(ValidationError, match="cannot claim a canonical target"):
        SourceClassRule(
            source_label="state",
            use=SourceClassUse.CONTEXT_ONLY,
            canonical_class_id=CanonicalClass.PERSON,
            reason_code="invalid",
        )
    with pytest.raises(ValidationError, match="requires a source"):
        CanonicalTargetRule(
            canonical_class_id=CanonicalClass.PERSON,
            support=TargetSupport.POSITIVE_ONLY,
            reason_code="invalid",
        )
    with pytest.raises(ValidationError, match="abstract canonical classes"):
        SourceClassRule(
            source_label="ppe",
            use=SourceClassUse.POSITIVE_BOX_ONLY,
            canonical_class_id=CanonicalClass.PPE_ITEM,
            reason_code="invalid",
        )


def test_policy_rejects_target_sources_outside_its_source_set() -> None:
    policy = _policy()
    person = next(
        target
        for target in policy.target_rules
        if target.canonical_class_id is CanonicalClass.PERSON
    )
    altered_person = person.model_copy(update={"source_ids": ("unknown-source",)})
    altered = policy.model_copy(
        update={
            "target_rules": tuple(
                altered_person if target is person else target for target in policy.target_rules
            )
        }
    )

    with pytest.raises(ValidationError, match="unknown source"):
        altered.canonical_bytes()


def test_exact_current_policy_admission_rejects_canonical_tampering() -> None:
    payload = json.loads(_policy().canonical_bytes())
    payload["residual_gaps"].append("invented-gap")
    tampered = SourceAwareCurationPolicyV1.model_validate(payload)

    with pytest.raises(ValueError, match="not the approved current artifact"):
        admit_current_source_aware_curation_policy(tampered.canonical_bytes())

    noncanonical = _policy().canonical_bytes().decode("utf-8") + "\n"
    with pytest.raises(ValueError, match="canonical encoding"):
        admit_current_source_aware_curation_policy(noncanonical)


def test_recursive_revalidation_blocks_unchecked_nested_mutation() -> None:
    policy = _policy()
    invalid_rule = policy.sources[0].class_rules[0].model_copy(update={"canonical_class_id": None})
    invalid_source = policy.sources[0].model_copy(
        update={"class_rules": (invalid_rule, *policy.sources[0].class_rules[1:])}
    )
    altered = policy.model_copy(update={"sources": (invalid_source, *policy.sources[1:])})

    with pytest.raises(ValidationError, match="requires a canonical target"):
        altered.canonical_bytes()
