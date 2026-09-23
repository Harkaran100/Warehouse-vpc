# Documentation Index

This index answers where to look. It deliberately does not repeat current
ticket status or commit history; see [STATUS.md](STATUS.md) for that information.

## Start here

| Document | Purpose |
|---|---|
| [Product foundation](01_PRODUCT_FOUNDATION.md) | Product, customer, value, and prohibited-use boundaries. |
| [Product specification](02_PRODUCT_SPEC.md) | Functional requirements and Visual Procedure Definition semantics. |
| [Roadmap](ROADMAP.md) | Approved phase sequence, outcomes, dependencies, and exit gates. |
| [Current status](STATUS.md) | The sole live record of phase progress, current work, and authorization boundaries. |
| [Repository README](../README.md) | Setup, commands, project structure, and operational entry points. |

## Current work: Phase 4

| Document | Purpose |
|---|---|
| [Phase 4 plan](build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md) | Approved scope, non-scope, evidence requirements, gates, and completion criteria. |
| [Phase 4 execution tickets](build/PHASE_04_EXECUTION_TICKETS.md) | Dependency-ordered active and future work definitions. |
| [Phase 4 decision register](architecture/PHASE_04_DECISION_REGISTER.md) | Stable technical decisions, owners, open findings, and stop conditions. |
| [Temporary AWS training compute](architecture/PHASE_04_AWS_TRAINING_COMPUTE.md) | Non-authorizing P4-016 CUDA/SageMaker architecture, controls, and approval boundaries. |
| [Current data characterization](research/PHASE_04_DATA_CHARACTERIZATION.md) | Reproducible facts and limitations for the current admitted data. |
| [Source-aware curation policy](architecture/PHASE_04_SOURCE_AWARE_CURATION.md) | Current source roles, positive-only mappings, exclusions, gaps, and partial-label safety boundary. |
| [Phase 3 evaluation protocol](architecture/PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md) | Separation of model, recorded-rule, and later real-site evidence. |
| [Phase 3 capability matrix](product/PHASE_03_CAPABILITY_MATRIX.md) | Model and product capabilities required by the ten selected presets. |

### Implemented Phase 4 contracts

- [Model result contract](architecture/PHASE_04_MODEL_RESULT_CONTRACT.md)
- [Artifact, run, and release manifests](architecture/PHASE_04_MODEL_MANIFESTS.md)
- [Safe model-input admission](architecture/PHASE_04_MODEL_INPUT_ADMISSION.md)
- [Annotation normalization](architecture/PHASE_04_ANNOTATION_NORMALIZATION.md)
- [Grouping and split isolation](architecture/PHASE_04_SPLIT_ISOLATION.md)
- [Offline model evaluation](architecture/PHASE_04_MODEL_EVALUATION.md)
- [Training and smoke harness](architecture/PHASE_04_TRAINING_HARNESS.md)

## Maintained platform reference

The phase number in an architecture filename records when the contract was
introduced; it does not make an implemented contract obsolete. Use the
[architecture directory](architecture/) for detailed edge/cloud, identity,
configuration, evidence, recovery, authentication, authorization, retention,
observability, security, and live-camera contracts.

The highest-value entry points are:

- [Identity and delivery retry](architecture/IDENTITY_AND_DELIVERY_RETRY.md)
- [Phase 1 decision register](architecture/PHASE_01_DECISION_REGISTER.md)
- [Phase 1 threat model](architecture/PHASE_01_THREAT_MODEL.md)
- [Phase 1 security matrix](architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md)
- [Phase 2 decision register](architecture/PHASE_02_DECISION_REGISTER.md)
- [Phase 2 threat model](architecture/PHASE_02_THREAT_MODEL.md)
- [Phase 2 security matrix](architecture/PHASE_02_SECURITY_VERIFICATION_MATRIX.md)
- [Development-host runtime](architecture/PHASE_01_DEVELOPMENT_HOST_RUNTIME.md)

## Historical evidence

Completed Phase 0–3 plans and ticket ledgers under [build/](build/) explain how
the implemented system was produced. They are frozen history and do not
override current status, roadmap ownership, code, or maintained architecture
contracts. The Phase 4 plan and ticket file listed above remain active.

Closeout evidence is retained in:

- [v1 closeout](audits/V1_CLOSEOUT_REPORT.md)
- [Phase 1 closeout](audits/PHASE_01_CLOSEOUT_REPORT.md)
- [Phase 2 qualified closeout](audits/PHASE_02_CLOSEOUT_REPORT.md)
- [Phase 3 closeout](audits/PHASE_03_CLOSEOUT_REPORT.md)

Phase 3 research and candidate assessments remain useful provenance, but their
later substitutions and current use are governed by Phase 4 decisions and
[STATUS.md](STATUS.md):

- [Preset candidates](product/PHASE_03_PRESET_CANDIDATES.md)
- [Model stack assessment](research/PHASE_03_MODEL_STACK_ASSESSMENT.md)
- [Dataset inventory](research/PHASE_03_DATASET_RIGHTS_INVENTORY.md)
- [Phase 3 decision register](architecture/PHASE_03_DECISION_REGISTER.md)

## Authority and lifecycle

When documents conflict, apply this order:

1. product boundaries in [01_PRODUCT_FOUNDATION.md](01_PRODUCT_FOUNDATION.md);
2. requirements in [02_PRODUCT_SPEC.md](02_PRODUCT_SPEC.md);
3. phase sequence and ownership in [ROADMAP.md](ROADMAP.md);
4. the current phase plan and stable architecture contracts; and
5. ticket definitions and historical evidence.

Use [STATUS.md](STATUS.md) only for current progress and granted authority. A
status entry cannot weaken a product requirement, architecture safety boundary,
or named approval gate.

Documentation should be added only when it owns a durable decision, contract,
operational procedure, evidence summary, or active plan. Temporary investigation
notes and repeated test transcripts belong in the ticket discussion or Git
history, not in multiple maintained documents.
