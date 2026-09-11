# Warehouse Visual Procedure Compiler: Founding Documents

**Baseline date:** 2026-08-06
**Document version:** 1.0
**Updated:** 2026-09-11
**Status:** Founding baseline + approved Phase 3–13 roadmap + Phase 0/1 closeouts + qualified Phase 2 closeout approved 2026-08-30; ED2-003 preserves P2-029 as unpassed/unwaived and reassigns its representative exercise to the Phase 8 pre-pilot gate; Phase 3 P3-001–P3-008 are complete and founder-approved as of 2026-09-01; P4-001–P4-011 and P4-009A are committed; P4-010A is complete as `a3af20a`, P4-010B as `3e33fda`, P4-011A as `c237070`, and P4-012A is implemented and reproduced locally pending founder acceptance/commit; later semantic review, training, deployment and release work remains gated

This directory records the company and product definition, canonical VPD semantics, approved high-level architecture, and phased product roadmap. Detailed implementation architecture is created one phase at a time.

## Document map

| File | Governing question |
|---|---|
| `01_PRODUCT_FOUNDATION.md` | What are we building, for whom, with what boundaries, and how do we capture value? |
| `02_PRODUCT_SPEC.md` | What must the first product do, and how is a warehouse instruction represented, validated, and operated? |
| `ROADMAP.md` | What milestones follow v1, and in what order? |
| `build/00_V1_BUILD_PLAN.md` | How is the v1 prototype being built, layer by layer? |
| `build/PHASE_00_V1_CLOSEOUT.md` | How will the recorded-video v1 be audited, corrected, verified, and closed? |
| `build/PHASE_01_PLATFORM_FOUNDATION.md` | How will the minimum secure edge/cloud foundation be built without premature hardware or fleet work? |
| `build/PHASE_01_EXECUTION_TICKETS.md` | In what commit-sized order will Phase 1 be executed, and where may work proceed in parallel? |
| `build/PHASE_02_LIVE_VERTICAL_SLICE.md` | How will one authorized RTSP camera become a bounded, shadow-only live workflow without bypassing Phase 1 controls? |
| `build/PHASE_02_EXECUTION_TICKETS.md` | In what commit-sized order will Phase 2 establish its account, contracts, cloud/edge workflow, UI, verification, and controlled camera exercises? |
| `build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md` | What research, evidence, rights, decision, and claim boundaries must Phase 3 satisfy before model development? |
| `build/PHASE_03_EXECUTION_TICKETS.md` | In what bounded order will Phase 3 research warehouse presets, reusable capabilities, model and dataset rights, and offline evaluation before founder approval? |
| `architecture/PHASE_01_DECISION_REGISTER.md` | Which P1-001 founder and technical architecture decisions were approved, and why? |
| `architecture/PHASE_02_DECISION_REGISTER.md` | Which founder decisions approve the Phase 2 one-camera live slice and constrain its later execution tickets? |
| `architecture/PHASE_03_DECISION_REGISTER.md` | What does the current product verifiably support, which P3-007 decisions were approved, and what remains gated before Phase 4 planning? |
| `product/PHASE_03_PRESET_CANDIDATES.md` | Which warehouse preset candidates are supported by current hazard, competitor-category, observability, reuse, and product-risk evidence before capability mapping? |
| `product/PHASE_03_CAPABILITY_MATRIX.md` | Which model, VPD, configuration, evidence, reporting, and multi-rule capabilities would the advanced warehouse candidates require, and what exists versus remains new or unsupported? |
| `research/PHASE_03_MODEL_STACK_ASSESSMENT.md` | Which model/training paths are technically credible, how do their components and portability differ, and which bounded shortlist should reach the founder gate? |
| `research/PHASE_03_DATASET_RIGHTS_INVENTORY.md` | Which warehouse datasets provide the required media, annotations and model-task coverage, what provenance/leakage limits apply, and which sources are selected, held, or excluded? |
| `architecture/PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md` | How must Phase 4 model and Phase 5 recorded-rule evidence be split, measured, reproduced, reported, and kept separate from real-site activation evidence? |
| `audits/PHASE_03_CLOSEOUT_REPORT.md` | What did P3-008 independently review, which corrections were applied, and what remains gated before Phase 3 closure and Phase 4 planning? |
| `build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md` | How will Phase 4 safely intake data, train, evaluate, reproduce, and promote the warehouse model package without making real-site claims? |
| `build/PHASE_04_EXECUTION_TICKETS.md` | In what dependency order will Phase 4 build local tooling, admit exact inputs, train YOLO26s, qualify tracking/export, and close the model release? |
| `architecture/PHASE_04_DECISION_REGISTER.md` | What are Phase 4's current inference facts, decision owners, approval gates, inherited findings, and stop conditions? |
| `architecture/PHASE_04_MODEL_RESULT_CONTRACT.md` | Which framework-neutral model tasks, warehouse labels, visibility/uncertainty states, associations and tracking facts may Phase 4 adapters emit without claiming a Phase 5 rule? |
| `architecture/PHASE_04_MODEL_MANIFESTS.md` | How are exact model inputs, transformations, runs, artifacts, releases, rollback and runtime byte/pipeline admission represented and cross-validated? |
| `architecture/PHASE_04_MODEL_INPUT_ADMISSION.md` | How are future datasets and base-model bytes accepted into an ignored local workspace with exact manifest identity, bounded extraction, deterministic admission and safe quarantine? |
| `architecture/PHASE_04_ANNOTATION_NORMALIZATION.md` | How are source labels, boxes, visibility and lineage converted into the canonical warehouse ontology and deterministic YOLO views without manufacturing negative labels? |
| `architecture/PHASE_04_SPLIT_ISOLATION.md` | How are related samples grouped transitively, incomplete authority quarantined, deterministic partitions sealed and blind-final membership kept behind a separate custodian interface? |
| `architecture/PHASE_04_MODEL_EVALUATION.md` | How are exact offline model predictions measured, sliced, gated, compared, reported and kept separate from warehouse-rule or real-camera claims? |
| `architecture/PHASE_04_TRAINING_HARNESS.md` | How are bounded training plans, attempts, retries, checkpoints, resources and the later gated Mac/MPS smoke represented without downloading or training yet? |
| `architecture/PHASE_02_THREAT_MODEL.md` | Which live-workflow assets, data flows, trust boundaries, and risks must Phase 2 controls address? |
| `architecture/PHASE_02_SECURITY_VERIFICATION_MATRIX.md` | Which future test, gate, synthetic canary, and safe evidence closes each Phase 2 live-workflow threat? |
| `architecture/PHASE_02_LIVE_CONTRACT_CORE.md` | Which exact safe, versioned shared facts may later Phase 2 cloud and edge tickets exchange? |
| `architecture/PHASE_02_AWS_INTEGRATION_CONTROLS.md` | How is the controlled Phase 2 AWS development account protected, accessed, budgeted, tagged, and prepared for later verification? |
| `build/P2_003_ISOLATED_VERIFICATION.md` | How do Phase 2 tests remain run-scoped, synthetic-only, locally reproducible, and separate from Phase 1/AWS/camera state? |
| `build/P2_005_CAMERA_SETUP_OPERATIONS.md` | How are the two finite, edge-polled camera setup requests authorized, scoped, recorded, and kept media-free? |
| `build/P2_006_CAMERA_LOCATION_PROFILES.md` | How do immutable, frame-aware, camera-specific W-SAF-004 zone profiles remain scope-safe and media-free? |
| `build/P2_007_LIVE_SHADOW_CONFIGURATIONS.md` | How do separately confirmed, immutable W-SAF-004 live-shadow desired-state configurations remain safe and non-live compatible? |
| `build/P2_008_CAMERA_OPERATION_STATE.md` | How do bounded, server-derived camera operation and coverage-gap projections remain scoped, monotonic, and media-free? |
| `build/P2_009_LIVE_EDGE_STATE.md` | How do one camera's live configuration, run, session, gap, receipt, and restart coordinates remain durable without persisting source material? |
| `build/P2_015_LIVE_SHADOW_CONTROL.md` | How does an authenticated edge apply one immutable live configuration and enforce safe start, pause, and recovery? |
| `architecture/IDENTITY_AND_DELIVERY_RETRY.md` | Which identities survive processing, sessions, evidence finalization, and at-least-once delivery retries? |
| `architecture/PHASE_01_CONTRACT_IDENTITY_CORE.md` | What exact identity, canonicalization, envelope, timestamp, size, and safe-error rules govern Phase 1 contracts? |
| `architecture/PHASE_01_TRUST_CONTRACT_POLICY.md` | How do enrollment, schema/capability negotiation, authenticated requests, and replay classification work without coupling contracts to AWS or storage? |
| `architecture/PHASE_01_PAIRING_CHALLENGES.md` | How do facility-scoped, single-use pairing challenges bind one installation without granting unpaired tenant authority? |
| `architecture/PHASE_01_EDGE_PAIRING.md` | How does an edge installation prove and retain one local identity through enrollment, response loss, and protected certificate receipt? |
| `architecture/PHASE_01_AGENT_REQUEST_AUTHENTICATION.md` | How do AWS IoT mTLS requests derive installation scope and reject replay without adding a general agent HTTP API? |
| `architecture/PHASE_01_AGENT_TRUST_LIFECYCLE.md` | How are installation certificates rotated, revoked, reset, and re-enrolled without retaining former tenant authority? |
| `architecture/PHASE_01_CREDENTIAL_DELIVERY.md` | How is RTSP plaintext delivered once over an AWS-IoT-certificate-scoped HTTPS boundary and recovered safely? |
| `architecture/PHASE_01_CREDENTIAL_LIFECYCLE.md` | How are credential replacement, revocation, offline retention, local removal, and leak verification handled? |
| `architecture/PHASE_01_EVIDENCE_MANIFESTS.md` | How are triggered-event and evidence identities, immutable manifests, and the later upload boundary constrained? |
| `architecture/PHASE_01_EVENT_INGESTION.md` | How does authenticated event metadata reach one durable cloud lifecycle effect and replay-safe acknowledgement? |
| `architecture/PHASE_01_EVIDENCE_OBJECT_DELIVERY.md` | How are bounded evidence objects authorized, verified, retried, and made visible without broad bucket access? |
| `architecture/PHASE_01_CONFIGURATION_PUBLICATION.md` | How does the cloud publish immutable, tenant-scoped, non-live configuration history without guessing edge capability or exposing secrets? |
| `architecture/PHASE_01_THREAT_MODEL.md` | Which Phase 1 assets and trust boundaries exist, what can go wrong, and which controls/tickets own each risk? |
| `architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md` | Which focused test, fault/security gate, synthetic canary, isolation rule, and evidence closes each Phase 1 threat? |
| `architecture/PHASE_01_HUMAN_AUTHENTICATION.md` | How are Cognito access tokens verified and mapped to safe internal human sessions without trusting browser tenant claims? |
| `architecture/PHASE_01_ADMINISTRATION_UI.md` | How do the static administration UI, generated human API client, and controlled first-tenant onboarding remain scope-safe? |
| `architecture/PHASE_01_SETUP_UI.md` | How do authorized administrators pair site agents and register cameras/RTSP credentials without exposing secrets? |
| `architecture/PHASE_01_OPERATIONS_UI.md` | How does the administration UI expose non-live configuration, health, audit, rollback, and agent revocation without inventing new authority? |
| `architecture/PHASE_01_RETENTION_ENFORCEMENT.md` | How are fixed evidence deadlines executed, reconciled, retried, and cleaned up without policy overrides? |
| `architecture/PHASE_01_FAILURE_VERIFICATION.md` | How does the P1-040 gate run all durable-boundary and compatibility tests without skipped cloud coverage? |
| `architecture/PHASE_02_FAILURE_VERIFICATION.md` | How does the P2-023 gate compose failure and compatibility evidence without skipped P1/P2 durable-cloud coverage? |
| `architecture/PHASE_02_SECURITY_VERIFICATION.md` | How does the P2-024 gate re-run live security/privacy controls and verify the complete synthetic output inventory? |
| `architecture/PHASE_02_LOCAL_E2E.md` | How does the P2-025 gate compose the isolated synthetic one-camera workflow without a real source, AWS account, or MPS requirement? |
| `audits/PHASE_02_CLOSEOUT_REPORT.md` | What evidence supports the qualified Phase 2 functional closeout, which P2-029 obligations remain carried to Phase 8, and what remains unauthorized? |
| `architecture/PHASE_01_SECURITY_VERIFICATION.md` | How does the P1-041 gate re-run all security controls with fresh dependency and secret scans? |
| `architecture/PHASE_01_FOUNDATION_E2E.md` | How does P1-042 prove the approved 15-step foundation scenario and complete Phase 0 regressions on the supported host? |
| `audits/PHASE_01_CLOSEOUT_REPORT.md` | What Phase 1 evidence supports the founder's gate decision before Phase 2? |
| `architecture/PHASE_01_DEVELOPMENT_HOST_RUNTIME.md` | How does the supported macOS/MPS development host install, run, report, and safely remove the Phase 1 edge runtime? |

## Phase 2 execution backlog

The detailed Phase 2 dependency, verification, and controlled-camera backlog is
[PHASE_02_EXECUTION_TICKETS.md](build/PHASE_02_EXECUTION_TICKETS.md).

## Phase 3 planning and execution

The approved Phase 3 scope and research controls are in
[PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md](build/PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md).
Its eight-ticket execution backlog is
[PHASE_03_EXECUTION_TICKETS.md](build/PHASE_03_EXECUTION_TICKETS.md). The founder
authorized P3-001–P3-006 read-only research execution on 2026-08-30, and those
six tickets are complete. The founder approved the integrated P3-007 decisions
on 2026-08-31. The P3-008 independent review and approved corrections were
founder-approved on 2026-09-01, closing Phase 3 and authorizing detailed Phase 4
planning only. That Phase 3 closeout did not authorize external action,
acquisition, training, implementation, deployment, or spend.

## Phase 4 planning

The founder-approved detailed Phase 4 plan is
[PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md](build/PHASE_04_WAREHOUSE_MODEL_DEVELOPMENT.md),
with its twenty-three-ticket dependency backlog in
[PHASE_04_EXECUTION_TICKETS.md](build/PHASE_04_EXECUTION_TICKETS.md). These
documents were created under the Phase 3 planning handoff and founder-approved
on 2026-09-02. P4-001 through P4-004 are complete and pushed through
`9939d76`. P4-005 is complete as `8fe3e2a`, and P4-006 is complete as
`b9db620`. P4-007 is complete as `81cc63b` after its clean
independent review. P4-008's synthetic-only implementation and clean final
independent rereview are complete as `8b27a1c`.
P4-009 exact input acquisition and bounded, network-denied Mac/MPS smoke are
complete as `b6e51e5` under the recorded `G4-INPUT` boundary. The former
combined characterization ticket is now split into P4-010 objective facts,
P4-011 dependency/similarity grouping and P4-012 structured semantic audit.
P4-010 is complete as `cc3e928`; P4-011's implementation and two identical
full-corpus runs are complete as `b050f0f`. Their exact local results are recorded in
[`PHASE_04_DATA_CHARACTERIZATION.md`](research/PHASE_04_DATA_CHARACTERIZATION.md);
after P4-009A they are historical evidence for the retired source set. P4-010A
strict Construction-PPE adapter validation is complete as `a3af20a`, and
P4-010B replacement-source characterization is complete as `3e33fda`.
P4-011A replacement dependency analysis is complete as `c237070`. P4-012A's
replacement semantic-audit plan is implemented and reproduced locally, with
acceptance and commit pending. P4-012B must execute that frozen plan before
real release training. Spend, deployment, camera use and hardware purchase
remain unauthorized.

## Authority order

If two documents conflict, use this order:

1. Product boundaries in `01_PRODUCT_FOUNDATION.md`
2. Requirements and procedure semantics in `02_PRODUCT_SPEC.md`
3. Approved architecture and phase sequence in `ROADMAP.md`
4. The applicable approved detailed phase plan under `build/`

A hypothesis is not a verified fact. Product and engineering work must not convert a hypothesis into a permanent product constraint without documented justification.

## Implementation documents created at their decision point

The following artifacts are intentionally created inside their owning phase rather than decided speculatively in the founding documents:

- Phase 1 implementation ADRs or amendments required by evidence that changes
  the approved `architecture/PHASE_01_DECISION_REGISTER.md`
- Database migrations and wire-contract schemas
- API specification and Phase 1 administration UI flows
- Phase 6 provisional hardware requirements, Phase 8 candidate qualification,
  and Phase 9 permanent pilot-server specification based on the representative
  model and multi-rule workload
- Full security and compliance program
- Investor presentation
- Five-year financial forecast

They should be created only when the relevant work package or implementation milestone requires them.
