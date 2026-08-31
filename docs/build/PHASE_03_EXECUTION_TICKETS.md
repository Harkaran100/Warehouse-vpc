# Phase 3 — Research and Decision Execution Tickets

**Parent plan:**
[`PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md`](PHASE_03_CAPABILITY_RIGHTS_DEFINITION.md)
**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)
**Version:** 1.1
**Date:** 2026-08-31
**Status:** P3-001–P3-007 complete; P3-008 independent closeout pending
**Scope:** Research and approve the warehouse capability, commercial-rights,
model-path, dataset, and offline-evaluation inputs required before Phase 4

## 1. Purpose

This backlog turns the Phase 3 plan into bounded, reviewable research and
decision tickets. The research is performed while executing these tickets; it
is not completed once merely because this backlog describes it.

Every ticket must distinguish:

- verified repository facts;
- current external source facts;
- product hypotheses;
- engineering recommendations;
- legal questions;
- founder decisions; and
- later-phase work.

No ticket may convert a recommendation into commercial permission, spend,
dataset acquisition, training, implementation, or deployment authority.

## 2. Execution rules

1. This backlog and the parent plan require founder approval before P3-001.
2. One ticket produces one focused commit after its findings and documentation
   are reviewed.
3. External research is read-only. Do not accept terms, create vendor accounts,
   request quotes, send messages, download dataset contents, or incur cost.
4. Use current primary/official sources for licensing and technical facts.
   Record access dates and ambiguity; do not rely on search snippets.
5. Keep third-party content, private terms, personal data, account information,
   dataset media, model weights, and credentials out of the repository.
6. Do not change product code, schemas, APIs, infrastructure, generated clients,
   model configuration, or runtime dependencies in Phase 3.
7. Do not weaken or reinterpret a Phase 0–2 contract to make a candidate rule,
   model, or dataset appear compatible.
8. A candidate is not selected merely because the current base model supports
   it. A candidate is not rejected merely because it requires a reusable
   capability that Phase 5 could appropriately add.
9. Commercial-rights ambiguity is recorded as `LEGAL_REVIEW_REQUIRED`, not
   resolved by assumption, attribution, notification, or likely invisibility.
10. Founder decisions occur only at the named gate. A research ticket may
    recommend; it may not silently approve.
11. If new evidence materially changes phase scope, stop and amend the plan
    before continuing.
12. No push or external publication occurs unless separately requested.

## 3. Dependency map

```text
SERIAL ENTRY
P3-001 evidence and decision controls
   │
   ├──────────────→ P3-002 preset candidates → P3-003 capability matrix ─┐
   │                                                                     │
   └──────────────→ P3-004 model-stack assessment ───────────────────────┤
                                                                         ▼
P3-003 + P3-004 ─────────────────────────────→ P3-005 dataset rights inventory
                                                                         │
P3-003 + P3-004 + P3-005 ───────────────────→ P3-006 evaluation protocol
                                                                         │
P3-002 through P3-006 ──────────────────────→ P3-007 founder decision package
                                                                         │
Founder approval ─────────────────────────────────→ P3-008 closeout review
```

P3-002 and P3-004 may proceed in parallel after P3-001. All other dependencies
are serial because later work needs the earlier decision shape. Parallel work
does not share an editable decision artifact without one integration owner.

## 4. Planned artifacts

| Artifact | Owner | Purpose |
|---|---|---|
| `docs/architecture/PHASE_03_DECISION_REGISTER.md` | P3-001, updated P3-007/P3-008 | Open questions, recommendations, founder decisions, authorization limits |
| `docs/product/PHASE_03_PRESET_CANDIDATES.md` | P3-002 | Candidate warehouse rules, evidence, scoring, exclusions |
| `docs/product/PHASE_03_CAPABILITY_MATRIX.md` | P3-003, finalized P3-007 | Entities, model outputs, VPD/UI/evidence/report needs and reusable capability status |
| `docs/research/PHASE_03_MODEL_STACK_ASSESSMENT.md` | P3-004 | Commercial/technical model-stack comparison and recommendation |
| `docs/research/PHASE_03_DATASET_RIGHTS_INVENTORY.md` | P3-005 | Dataset/media/annotation rights, coverage, gaps, exclusions |
| `docs/architecture/PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md` | P3-006 | Phase 4 model and Phase 5 recorded-rule evaluation gates |
| `docs/audits/PHASE_03_CLOSEOUT_REPORT.md` | P3-008 | Independent disposition, evidence index, limits, Phase 4 handoff |

Paths are proposed, not pre-created outputs. An owning ticket may refine a path
if it updates `docs/INDEX.md` and leaves one clear authority per subject.

## 5. Ticket specifications

### P3-001 — Establish Phase 3 evidence, inventory, and decision controls

**Status:** Complete on 2026-08-30; later decisions remain open.

**Depends on:** Founder approval of the Phase 3 plan and this backlog
**Commit:** `docs: establish Phase 3 research controls`
**Primary output:** Phase 3 decision register and current-capability inventory

Inspect the implemented repository and governing documents to record the
current verified capability baseline. Inventory the detector abstraction and
known entity outputs, tracking, zones, VPD operators, schedules/durations,
evidence, review, reporting, configuration/lifecycle, edge/cloud contracts, and
current license/dependency facts that constrain later recommendations.

Create the Phase 3 decision register with stable decision IDs for:

- exact ten-preset catalogue;
- commercial model/training-stack path;
- dataset shortlist and exclusions;
- offline evaluation protocol;
- Phase 4 planning/spend boundary; and
- final Phase 3/Phase 4 handoff.

Create reusable research-record templates for source citations, rights review,
candidate scoring, capability status, uncertainty, private-record references,
and stop/escalation conditions. Record the repository locations that future
tickets own so parallel research does not create competing authorities.

Do not research and select the ten presets, model stack, or datasets in this
ticket. Do not change dependency declarations or product code based on the
inventory.

**Acceptance:**

- Every existing capability statement cites code/tests or a governing
  requirement and is labelled verified, partial, planned, or unsupported.
- The decision register names every founder decision and current authorization
  boundary without assigning an answer.
- Research templates require primary sources, access dates, ambiguity, and safe
  private-record handling.
- Current Phase 0–2 limitations and ED2-003 are preserved.
- No external state, dataset content, model artifact, code, schema, API,
  infrastructure, or dependency changes occur.
- Documentation links and repository secret/candidate-content checks pass.

### P3-002 — Assess warehouse preset candidates

**Status:** Complete on 2026-08-30; this research ticket made no exact-ten
decision. P3-007 later resolved D3-001.

**Depends on:** P3-001
**May run in parallel with:** P3-004
**Commit:** `docs: assess warehouse preset candidates`
**Primary output:** Preset candidate assessment

Research a longlist large enough to make a genuine ten-preset choice. It should
contain at least fifteen materially distinct candidates unless the evidence
shows fewer candidates can be responsibly supported; in that case, record the
gap instead of adding filler.

For each candidate:

- state the warehouse problem and intended operational user;
- translate it into an objective fixed-camera observation;
- identify the operational decision the evidence could support;
- distinguish customer/market evidence from a product hypothesis;
- score the parent-plan selection dimensions consistently;
- state false-positive, false-negative, not-observable, misuse, and wording
  risks;
- identify likely required entities, zones, timing, relationships, evidence,
  review, and actions at a preliminary level;
- state whether it is distinct from threshold/configuration variants of another
  candidate; and
- recommend `ADVANCE`, `HOLD`, `REFRAME`, or `REJECT` with rationale.

Research may use current reputable warehouse/safety/operations sources to
understand workflows, but the ticket does not claim buyer demand without direct
evidence. It does not choose the final ten; it produces a ranked recommendation
for later integration.

Automatically reject or reframe candidates requiring facial/identity
recognition, intent/emotion/honesty, individual productivity scoring, automatic
discipline, hidden causation, guaranteed observation outside the view, or
safety-critical machine control.

**Acceptance:**

- The longlist is materially broader than the final target or explicitly
  documents why that is not responsible.
- Every candidate uses the same scoring rubric and observable wording.
- Similar rules are not counted separately without a distinct workflow and
  configuration/evidence contract.
- Source-backed facts, founder assumptions, and hypotheses are visibly
  separated.
- Rejected/reframed candidates and reasons are retained.
- No final catalogue decision, implementation, dataset acquisition, external
  contact, cost, or product claim occurs.

### P3-003 — Map candidate presets to reusable capabilities

**Status:** Complete on 2026-08-30; this mapping ticket made no catalogue or
implementation decision. P3-007 later approved the catalogue.

**Depends on:** P3-002
**Commit:** `docs: map Phase 3 warehouse capabilities`
**Primary output:** Candidate capability matrix

Map every `ADVANCE` and material `HOLD` candidate to the complete capability
contract required by the parent plan. Inspect current VPD/model/UI/evidence
abstractions before classifying a need as new.

For each candidate, record:

- entities/attributes and model task/output;
- existing, extended, new reusable, warehouse-package, and unsupported
  capabilities;
- required VPD primitives and temporal/spatial semantics;
- configuration questions, zones, schedules, durations, counts, relationships,
  exceptions, uncertainty, and camera-view assumptions;
- evidence/review/report/lifecycle/action requirements;
- multi-rule shared-inference behavior and possible conflicts;
- dataset/evaluation needs and real-site validation dependency; and
- prohibited or unsupported interpretations.

Group missing capabilities into coherent reusable increments. Do not design one
execution path per preset. Identify when a candidate likely requires another
model task or separate runtime cost instead of pretending all rules share the
same output.

**Acceptance:**

- Every advanced candidate has a complete, comparable matrix row.
- Existing capabilities cite their current implementation/requirement owner;
  planned features are not labelled implemented.
- No missing model/VPD/UI/evidence capability is hidden as configuration.
- Core primitives remain industry-neutral while warehouse entities/presets
  remain package-level.
- Multi-rule state/evidence isolation and shared inference assumptions are
  explicit.
- The matrix supports dataset and evaluation research without selecting the
  final ten or prescribing implementation tickets.

### P3-004 — Compare commercial model and training-stack paths

**Status:** Complete on 2026-08-30; P3-007 later approved Ultralytics YOLO
Small as the starting path, with Medium conditional on a frozen quality gate.

**Depends on:** P3-001
**May run in parallel with:** P3-002
**Commit:** `docs: assess commercial model stack options`
**Primary output:** Model-stack assessment and recommendation

Evaluate the current Ultralytics path and at least one technically credible
alternative path where current evidence permits. Do not assume that a software
repository license automatically covers pretrained weights, architecture,
training outputs, or a proprietary deployment.

For each path, use current first-party sources to record:

- licenses/terms for code, architecture, weights, training pipeline, exports,
  modifications, fine-tuned outputs, and deployment;
- proprietary/commercial/private-use and source-disclosure implications;
- attribution, redistribution, renewal, termination, audit, support, and
  negotiated-license dependencies;
- compatibility with required model tasks, class extension, tracking, current
  detector boundaries, macOS development, and later Linux/CUDA portability;
- training reproducibility, export formats, maintenance/security posture, and
  migration/lock-in risk; and
- public cost information or a safe `QUOTE_REQUIRED` marker, without contacting
  a vendor or exposing confidential terms.

Recommend one path, a bounded shortlist, or `LEGAL_REVIEW_REQUIRED`. Explain why
rejected options do not meet commercial, technical, or maintainability needs.
If the current dependency creates a present compliance concern, record it
without changing code or dependency declarations in this ticket.

**Acceptance:**

- At least the current path and one credible alternative are assessed, or the
  absence of a credible alternative is evidenced.
- Material legal/technical facts cite current official sources and access dates.
- Code, weights, outputs, training, and deployment rights are not conflated.
- Cost and lock-in are considered without accepting terms, requesting a quote,
  purchasing a license, or contacting a company.
- The recommendation is explicit about uncertainty and founder/legal gates.
- No model is downloaded, trained, exported, benchmarked, or integrated.

### P3-005 — Qualify candidate dataset and annotation rights

**Status:** Complete on 2026-08-30; P3-007 later approved Addverb Warehouse,
LOCO v1, and SH17 as the technical starting stack for Phase 4 planning.

**Depends on:** P3-003 and P3-004
**Commit:** `docs: inventory warehouse dataset rights`
**Primary output:** Dataset and annotation rights inventory

Use the capability matrix and model-task shortlist to conduct a targeted search
for external datasets. Do not perform an unbounded collection of popular
warehouse datasets and do not acquire dataset contents.

For each candidate source, separately record the parent-plan dataset
qualification fields for media, annotations, metadata, repository code, and any
bundled weights. Verify the canonical license/terms and publisher record from
primary sources. Record access/account conditions without accepting them.

Assess:

- commercial training and proprietary-product suitability;
- modification/combination/redistribution/attribution obligations;
- trained-output or share-alike implications;
- source provenance, privacy/publicity/personal-data concerns, and geographic or
  field-of-use limitations;
- entity/class ontology, annotation format/task, warehouse relevance, camera
  viewpoint, lighting, occlusion, scale, negatives, and documented label
  quality;
- duplicate/source-overlap and train/test leakage risk; and
- fit as training, validation, untouched test, gap-analysis, or excluded data.

Assign one honest status from the parent plan. A dataset with no explicit
license, noncommercial restrictions, unclear media rights, or contradictory
terms is excluded from the commercial shortlist unless later written permission
or legal review resolves it.

Summarize unresolved class/scene gaps and later options such as paid data or an
external labelling provider. Do not assume the founder will personally label
footage and do not include customer footage in the plan.

**Acceptance:**

- Research is targeted to the capability/model task matrix.
- Every recommended source has separate rights records for relevant components
  and current primary citations.
- No-license, noncommercial, unclear-provenance, and conflicting sources are
  excluded or explicitly marked for legal review.
- Coverage and quality limitations are as visible as licensing conclusions.
- Gaps and later paid/external-labelling options include safe uncertainty/cost
  categories but no purchase or outreach.
- No dataset content, account, accepted term, personal data, private quote, or
  model artifact enters the repository or local project data.

### P3-006 — Define offline model and recorded-rule evaluation

**Status:** Complete on 2026-08-30; P3-007 later approved the protocol while
deferring numeric gates to Phase 4 data characterization before blind testing.

**Depends on:** P3-003, P3-004, and P3-005
**Commit:** `docs: define Phase 3 offline evaluation gates`
**Primary output:** Offline evaluation protocol

Define the evidence protocol that Phase 4 model development and Phase 5
recorded-video product work must satisfy. The protocol must use the actual
candidate model tasks, qualified data shapes, and preset capabilities rather
than generic computer-vision metrics.

Define:

- immutable dataset/source/version manifests and rights references;
- split strategy by source, scene, sequence, camera, and near-duplicate groups;
- untouched final-test protection and conditions for refreshing a worn test
  set;
- class/task metrics, scenario slices, negative examples, calibration,
  uncertainty/abstention, repeatability, and baseline comparison;
- temporal rule/event ground truth, start/end boundaries, missed-event sampling,
  multi-rule concurrency, evidence correctness, and procedure-level metrics;
- minimum reporting fields, confidence intervals/sample-size caveats, error
  taxonomy, regression policy, and model/artifact provenance;
- prohibited aggregation and claim patterns; and
- explicit deferral of real-site/per-camera activation evidence to Phase 10.

Recommend Phase 4 and Phase 5 numeric or evidence gates only where qualified
data evidence supports them. Otherwise identify the decision formula and the
minimum information needed before a number is approved. Do not copy active
procedure thresholds into offline model gates without justification.

**Acceptance:**

- Model/entity, recorded-rule/system, and real-site evidence are separate.
- Leakage, duplicate, repeated-test tuning, best-run selection, difficult
  negative exclusion, and misleading aggregation controls are explicit.
- The existing base model is included as a same-boundary comparison.
- Every selected metric has an intended decision and limitation; confidence is
  not treated as accuracy.
- Phase 4/5 gates are reproducible and cannot imply pilot, capacity, safety, or
  activation readiness.
- No dataset is acquired, no evaluation is run, and no production threshold is
  silently approved.

### P3-007 — Produce and obtain approval for the integrated decision package

**Status:** Complete on 2026-08-31; all D3-001–D3-006 dispositions approved.

**Depends on:** P3-002 through P3-006
**Founder gate:** Required before completion
**Commit:** `docs: approve Phase 3 warehouse capability decisions`
**Primary output:** Approved decision register, exact ten-preset matrix, and
Phase 4 handoff

Integrate the completed evidence without re-performing or selectively omitting
the underlying research. Produce a concise founder decision package containing:

- recommended exact ten presets plus alternates and rejected candidates;
- complete capability matrix for the proposed ten;
- recommended model/training stack and alternatives;
- qualified dataset shortlist, exclusions, legal-review items, and coverage
  gaps;
- approved-ready offline evaluation protocol;
- local-first/no-spend Phase 4 planning boundary and decisions that would
  trigger separate later spend approval;
- Phase 4 prerequisites, risks, and stop conditions; and
- claims that remain prohibited until Phases 5, 8, and 10.

Check the ten as a portfolio: shared capabilities, customer usefulness,
configuration burden, data feasibility, model-task count, runtime implications,
and coverage across meaningful warehouse workflows. Do not preserve a weak rule
only because earlier research invested time in it.

Present the decisions to the founder. Record approval, rejection, or required
revision for each decision ID. A partial approval must clearly identify which
downstream work remains blocked. Do not acquire approved items or begin Phase 4
inside this ticket.

**Acceptance:**

- Exactly ten useful presets are approved, or the ticket remains open with an
  honest documented shortfall rather than filling the count.
- Every approved preset has complete capability, data, model, evaluation, risk,
  and real-site dependency records.
- One model-stack path is approved or explicitly remains blocked for legal or
  commercial resolution.
- Dataset sources are approved only for later acquisition; no acquisition has
  occurred.
- Evaluation gates and the local-first/no-spend boundary receive explicit
  founder disposition.
- Decision register, roadmap/product references, capability matrix, and source
  artifacts agree.
- The commit contains only approved documentation and no external state or
  implementation.

### P3-008 — Independently review and close Phase 3

**Depends on:** Founder approval of all required P3-007 decisions
**Commit:** `docs: close Phase 3 capability definition`
**Primary output:** Phase 3 closeout report and Phase 4 planning handoff

Conduct an independent review of the complete Phase 3 evidence interval. The
reviewer must challenge, rather than merely summarize:

- source currency and primary-source support;
- license/component distinctions and unresolved legal interpretations;
- dataset media/annotation provenance and exclusion consistency;
- candidate scoring consistency and absence of filler/duplicate presets;
- capability completeness and absence of hidden template-specific forks;
- model-stack technical fit and migration/lock-in risks;
- evaluation leakage, representativeness, metric/claim separation, and
  real-site deferral;
- privacy, prohibited inference, human review, and wording boundaries;
- cost uncertainty and external-action absence;
- cross-document status, phase ownership, and Phase 0–2 historical integrity;
  and
- repository content for accidental dataset media, copied third-party material,
  secrets, private terms, personal data, model artifacts, or unrelated changes.

Correct only approved documentation defects that remain within Phase 3. A
material product, rights, or founder-decision change returns to P3-007 instead
of being silently resolved in closeout.

Create the closeout report with commit/evidence mapping, decisions, qualified
inputs, exclusions, limitations, unresolved non-blocking issues, authorization
boundary, and Phase 4 planning prerequisites. Obtain founder closeout approval.

**Acceptance:**

- Every P3 ticket and decision has traceable evidence and commit provenance.
- No unresolved Critical/High commercial-rights, privacy, security,
  product-integrity, or false-claim finding remains.
- The exact ten, model path, dataset shortlist, evaluation protocol, and
  planning/spend boundary have founder-approved dispositions.
- No dataset/model content, private agreement, secret, personal data, external
  mutation, spend, training, code, or infrastructure change occurred.
- Documentation and repository safety checks pass.
- Phase 3 is marked complete only after founder approval; Phase 4 is authorized
  for detailed planning only.

## 6. Required evidence and review gates

| Risk or requirement | Primary owner | Final verification |
|---|---|---|
| Existing capability truth and no regression-by-documentation | P3-001 | P3-008 repository/contract review |
| Ten useful, objective, distinct presets | P3-002, P3-007 | Founder approval and P3-008 scoring audit |
| Reusable VPD/model/UI/evidence capability mapping | P3-003 | P3-007 portfolio check and P3-008 fork audit |
| Commercial model-stack rights and technical fit | P3-004 | Founder/legal disposition and P3-008 source audit |
| Dataset media/annotation rights and provenance | P3-005 | Founder/legal disposition and P3-008 rights audit |
| Leakage-resistant honest offline evaluation | P3-006 | Founder approval and P3-008 protocol audit |
| No external mutation, purchase, download, training, or deployment | Every ticket | Ticket diff/status evidence and P3-008 inventory |
| No secret, personal data, third-party dataset/media, weights, or private term | Every ticket | Candidate-content/secret scan and P3-008 review |
| Future-industry core remains reusable | P3-003, P3-007 | P3-008 architecture-boundary review |
| Real-site/capacity/activation claims remain deferred | P3-006, P3-007 | P3-008 claim-boundary review |

## 7. Progress ledger

The plan and backlog were approved for P3-001–P3-006 on 2026-08-30, and the
founder approved P3-007 on 2026-08-31. `Blocked` requires a named external or
founder dependency, not merely uncertainty or difficult research.

| Ticket | Wave | Status | Depends on |
|---|---|---|---|
| P3-001 | A — entry controls | Complete | Founder approval of plan/backlog |
| P3-002 | B — preset research | Complete | P3-001 |
| P3-003 | B — capability mapping | Complete | P3-002 |
| P3-004 | B — model-stack research | Complete | P3-001 |
| P3-005 | C — dataset rights | Complete | P3-003, P3-004 |
| P3-006 | D — evaluation protocol | Complete | P3-003, P3-004, P3-005 |
| P3-007 | E — founder decisions | Complete | P3-002–P3-006 |
| P3-008 | E — independent closeout | Pending authorization | Approved P3-007 decisions |

## 8. Approval record

- Founder approval of parent plan: **Approved 2026-08-30 for P3-001–P3-006**
- Founder approval of this ticket backlog: **Approved 2026-08-30 for
  P3-001–P3-006**
- Completed authorized tickets: **P3-001–P3-007, in dependency order**
- Research execution authority: **Read-only research, one focused local commit
  per ticket, no push**
- P3-007 founder decisions: **Approved 2026-08-31**
- P3-008 closeout authority: **Not yet granted**
- External action, spend, acquisition, training, deployment, camera, or hardware
  authority: **Not granted**
