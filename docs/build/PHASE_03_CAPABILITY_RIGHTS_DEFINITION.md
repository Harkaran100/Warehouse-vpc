# Phase 3 — Warehouse Capability and Rights Definition

**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)
**Version:** 1.2
**Date:** 2026-09-01
**Status:** P3-001–P3-008 complete; founder closeout approved 2026-09-01
**Execution backlog:**
[`PHASE_03_EXECUTION_TICKETS.md`](PHASE_03_EXECUTION_TICKETS.md)
**Entry baseline:** Phase 2 qualified functional closeout at `311ef07`, followed
by the approved high-level roadmap amendment at `5a31e76`

## 1. Purpose

Phase 3 decides which warehouse capabilities the product will build before the
company acquires training data, trains a model, commits to a commercial model
license, or purchases infrastructure. It converts the founder-approved target
of ten selectable warehouse presets into an evidence-backed capability, rights,
model-path, and evaluation decision package.

This is a research and product-definition phase. Its execution tickets perform
the actual research. This plan defines how that research remains bounded,
reviewable, commercially responsible, and honest about what has and has not
been proven.

Phase 3 continues the existing product rather than replacing it. The Phase 0–2
camera, VPD, evidence, review, edge/cloud, identity, security, retention, and
audit contracts remain the implementation baseline. Warehouse-specific models,
entity vocabulary, presets, and onboarding guidance must remain above those
reusable contracts.

## 2. Outcome and exit gate

**Outcome:** An approved decision package identifies:

- the exact ten initial warehouse presets;
- the warehouse and reusable core capabilities each preset requires;
- the entities, model outputs, VPD primitives, configuration, evidence, review,
  and reporting semantics for each preset;
- a commercially acceptable model/training-stack path;
- a qualified shortlist of external datasets and annotations, including known
  rights and coverage gaps;
- an offline evaluation protocol for Phase 4 model development and Phase 5
  recorded-video product validation; and
- the unresolved real-site questions that remain deferred to the controlled
  pilot path.

**Gate:** The founder approves the ten-preset catalogue, capability matrix,
model-stack path, dataset shortlist, evaluation protocol, planning/spend
boundary, and Phase 4 handoff. P3-007 satisfied that decision gate on
2026-08-31. P3-008 then independently found no unresolved Critical or High
commercial-rights, privacy, security, product-integrity, or false-claim issue
capable of silently entering a later gate. The founder approved the closeout on
2026-09-01.

Passing Phase 3 authorizes Phase 4 detailed planning only. It does not itself
authorize dataset acquisition, accepting external terms, paid licensing,
training, temporary compute, an AWS deployment, an RTSP connection, permanent
hardware purchase, customer use, or a release.

## 3. Authority and entry condition

The following documents govern Phase 3 in descending authority when they
conflict:

1. [`../01_PRODUCT_FOUNDATION.md`](../01_PRODUCT_FOUNDATION.md)
2. [`../02_PRODUCT_SPEC.md`](../02_PRODUCT_SPEC.md)
3. [`../ROADMAP.md`](../ROADMAP.md)
4. This plan after founder approval
5. [`PHASE_03_EXECUTION_TICKETS.md`](PHASE_03_EXECUTION_TICKETS.md) after founder
   approval

The entry condition is the approved high-level Phase 3–13 roadmap. P2-029 is
not a Phase 3 entry dependency under ED2-003; it remains an unpassed and
unwaived Phase 8 pre-pilot qualification. Phase 3 may not reinterpret that
reassignment as fixed-camera, hardware, capacity, or pilot evidence.

Before any Phase 3 execution ticket starts:

- this plan and the execution backlog must receive founder approval;
- the working tree and intended ticket boundary must be reviewed;
- no external purchase, agreement acceptance, download, communication, or
  account mutation may be implied by repository text; and
- the ticket must identify its evidence sources, expected decision output, and
  stop conditions.

## 4. Approved inputs and decisions not reopened here

The following are approved inputs:

- The initial product is warehouse-specific while the core execution platform
  remains suitable for later industry packages.
- The catalogue target is ten useful selectable presets, not ten superficial
  variations of the same rule.
- One camera should eventually run several selected procedures from shared
  source/inference outputs while keeping procedure state and evidence separate.
- Commercial rights must be established before using external datasets,
  annotations, model weights, frameworks, or training tools commercially.
- The founder will not personally create or label the training corpus. Phase 3
  may identify reputable external datasets and, if gaps remain, later paid data
  or labelling options for separate approval.
- Phase 3 does not purchase the permanent site server. Temporary compute is a
  later separately authorized action.
- The product remains human-reviewed and evidence-backed. It does not perform
  facial recognition, identity recognition, employee productivity scoring,
  automatic discipline, or safety-critical machine control.
- Phase 2 remains closed under its qualified boundary. This phase builds on,
  and does not rewrite, its implementation evidence.

## 5. Founder decisions produced by this phase

Phase 3 research must produce recommendations rather than silently making these
decisions:

| Decision | Required evidence | Founder action |
|---|---|---|
| Exact ten presets | Candidate comparison, customer value, observability, capability reuse, data readiness, operational risk, and honest limitations | Approve, reject, or request a revised catalogue |
| Model/training stack | Commercial terms, technical fit, portability, maintenance, export/deployment path, costs, and alternatives | Approve one path or direct more research |
| Dataset shortlist | Rights record, entity/scene coverage, label quality, provenance, privacy concerns, exclusions, and gaps | Approve sources for later acquisition or exclude them |
| Offline evaluation protocol | Data-split controls, metrics, baselines, failure analysis, rule/system evaluation, and claim boundaries | Approve Phase 4/5 gates |
| Phase 4 planning/spend boundary | Local feasibility, actions that would incur cost, and later escalation points | Approve local-first/no-spend planning or a later separately bounded budget |

An unresolved decision remains visibly open. Engineering convenience, a free
download button, popularity, or an existing dependency does not substitute for
founder approval or commercial permission.

## 6. In scope

### 6.1 Current capability inventory

- Record what the existing detector adapter, tracker, zone engine, VPD
  operators, evidence system, review flow, and reporting baseline actually
  support.
- Separate verified implementation facts from roadmap intentions.
- Identify reusable core capability, warehouse-package capability, and
  candidate-specific needs without implementing any of them.

### 6.2 Preset candidate research

- Research a sufficiently broad set of materially distinct warehouse problems
  to make a reasoned selection of ten.
- Describe each candidate in plain language and as an observable camera result.
- Identify expected buyer/operator value without presenting an unverified market
  hypothesis as fact.
- Classify safety-observable, compliance-observable, efficiency, flow, dock,
  inventory, and equipment candidates where appropriate.
- Reject or reframe rules requiring identity, intent, causation, invisible
  state, productivity scoring, or safety-critical control.

### 6.3 Capability mapping

- Map candidates to visible entities and attributes, model outputs, VPD
  primitives, zones, schedules, durations, counts, relationships, sequences,
  exceptions, evidence, review labels, actions, and report fields.
- Mark every capability as existing, extension of an existing abstraction, new
  reusable capability, warehouse-package capability, or unsupported.
- Identify which presets can share one detector/tracker pass and which may
  require genuinely different model outputs.
- Prevent a missing capability from being hidden as “configuration only.”

### 6.4 Commercial model-stack research

- Evaluate the current Ultralytics path and credible alternatives using current
  first-party license and technical sources.
- Evaluate code, architecture, pretrained-weight, trained-output, export,
  deployment, modification, redistribution, support, and private/commercial-use
  implications separately where their terms differ.
- Compare runtime/training fit for the existing abstraction boundaries, macOS
  development, later Linux/CUDA portability, tracking needs, reproducibility,
  maintenance, vendor dependency, and expected cost.
- Escalate unresolved legal interpretation instead of treating an engineering
  opinion as legal clearance.

### 6.5 Dataset and annotation rights research

- Identify candidate external datasets for the required Phase 3 entities and
  scenes without acquiring the dataset contents.
- Record dataset, image/video, annotation, and any included model/weight rights
  separately.
- Inspect stated commercial-use, modification, redistribution, attribution,
  share-alike/copyleft, field-of-use, privacy/publicity, withdrawal, and
  downstream trained-model conditions.
- Record version/date, publisher, canonical source, stated owner/licensor,
  geographic/scene coverage, class ontology, label format, quality evidence,
  and known limitations.
- Exclude no-license, noncommercial, unclear-provenance, or conflicting sources
  from the recommended commercial shortlist unless written permission or legal
  review is explicitly obtained later.
- Identify coverage gaps and later options such as paid datasets or an external
  labelling provider without purchasing them.

### 6.6 Evaluation definition

- Define separate training, validation, and untouched final-test data and
  controls against duplicate or near-duplicate leakage.
- Define model/entity evaluation separately from temporal rule/event evaluation.
- Compare the future warehouse model to the existing base model on the same
  approved test boundary.
- Require scenario, camera/view, lighting, occlusion, scale, and negative-example
  coverage appropriate to the selected presets.
- Define error analysis, abstention/uncertainty, class-level limitations,
  repeatability, artifact provenance, and regression requirements.
- Preserve real-site per-camera shadow validation for Phase 10. Offline metrics
  cannot establish activation readiness or a customer accuracy claim.

## 7. Explicitly out of scope

- Downloading, copying, mirroring, or transforming full dataset contents.
- Accepting click-through or negotiated terms on behalf of the founder/company.
- Contacting dataset, model, vendor, customer, or legal representatives without
  separate authorization.
- Purchasing a license, dataset, labelling service, training service, cloud
  resource, camera, or server.
- Training, fine-tuning, distilling, exporting, quantizing, or benchmarking a
  new model.
- Adding model classes, VPD primitives, presets, database tables, API routes,
  UI flows, migrations, infrastructure, or runtime behavior.
- Connecting to RTSP, deploying AWS resources, using customer footage, or
  collecting new real-world pixels.
- Choosing thresholds for customer activation or claiming model accuracy,
  procedure reliability, six-camera capacity, safety compliance, or pilot
  readiness.
- Writing the Phase 4 implementation plan or tickets beyond the minimum handoff
  facts required to show that Phase 3 decisions are actionable.
- Cross-industry catalogue design, natural-language compilation, integrations,
  billing, or permanent infrastructure selection.

## 8. Research evidence standard

Phase 3 decisions must be reproducible enough for an independent reviewer to
reach the same conclusion from the recorded sources.

### 8.1 Source hierarchy

Use, in order of preference:

1. binding license text, contract terms supplied for review, official product
   documentation, official dataset cards, official repositories, and original
   research publications;
2. regulator, standards-body, or recognized technical guidance;
3. reputable secondary analysis only to discover primary sources or identify a
   question that still requires verification.

Search snippets, copied licence labels, community comments, generated summaries,
or reseller descriptions are not sufficient evidence for commercial rights.
Current online terms must be checked during ticket execution because they may
change.

### 8.2 Citation and snapshot record

For every material external fact, record:

- canonical URL or document identifier;
- publisher/owner;
- title and applicable version;
- access date;
- the specific conclusion supported;
- whether the source is binding, official guidance, technical evidence, or
  secondary context; and
- unresolved ambiguity.

Do not copy excessive third-party content into the repository. Record concise
paraphrases and short necessary excerpts within applicable copyright limits.
Private quotes, account terms, or commercial proposals remain outside the public
repository and are represented only by a safe decision reference.

### 8.3 Honest status vocabulary

- `CANDIDATE`: identified but not yet evaluated.
- `UNDER_REVIEW`: evidence is incomplete.
- `QUALIFIED_FOR_DECISION`: evidence is sufficient for a founder choice but no
  permission or spend has been exercised.
- `APPROVED_FOR_LATER_ACQUISITION`: founder approved the source/path for a later
  separately authorized phase.
- `SELECTED`: founder-selected technical starting input; acquisition and all
  admission gates remain separate.
- `OPTIONAL`: technically useful only for a named later gap or comparison.
- `HOLD`: researched but not part of the starting stack.
- `EXCLUDED`: known terms, quality, coverage, or product constraints make it
  unsuitable.
- `LEGAL_REVIEW_REQUIRED`: engineering review cannot safely resolve the issue.

No item becomes “commercially approved” merely because it is publicly
accessible, technically downloadable, or unlikely to be detected.

## 9. Preset selection rubric

The candidate assessment must use the same declared dimensions for every rule:

| Dimension | Required question |
|---|---|
| Customer value | Which operational decision or response could the observation support, and what evidence currently supports that value hypothesis? |
| Fixed-camera observability | Can the requested fact be seen objectively without identity, intent, causation, or hidden-state inference? |
| Model feasibility | Are required entities/attributes supported, plausibly trainable from qualified data, or missing? |
| Data readiness | Are commercially usable data and labels plausibly available for the needed scenes and negatives? |
| Capability reuse | Does the rule strengthen shared VPD/model/UI capability or create isolated special-case behavior? |
| Configuration burden | Can a site administrator understand and configure zones, timing, exceptions, and evidence without engineering? |
| Evaluation feasibility | Can correct, incorrect, missed, uncertain, and not-observable outcomes be labelled and measured? |
| Operational risk | What harm could arise from a false positive, false negative, misleading wording, or inappropriate activation? |
| Compute implications | Does it reuse shared inference outputs, or require another model/task with material runtime cost? |
| Industry portability | Is the core primitive reusable while warehouse vocabulary remains in a separate package? |

The final ten should form a coherent product and capability progression. Closely
related presets are allowed when they represent distinct customer workflows,
but simple renaming or threshold changes do not count as distinct presets.
Rejected candidates and their reasons remain recorded so later planning does
not repeat failed analysis.

## 10. Capability matrix requirements

Every viable candidate row must identify at least:

- stable/provisional preset identifier and plain-language name;
- category and intended operator/owner;
- observable event or procedure outcome;
- required entity classes and attributes;
- required model task/output;
- required existing and missing VPD primitives;
- zone, schedule, duration, count, relationship, sequence, exception, and
  uncertainty requirements;
- setup questions and required camera view;
- evidence window/content and review labels;
- allowed lifecycle/action modes;
- report fields and denominator/coverage treatment;
- shared inference and multi-rule interaction;
- dataset availability/right status;
- offline evaluation approach;
- real-site validation dependency; and
- known unsupported claims.

The matrix is a product contract input, not an implementation design. It must
not prescribe a template-specific code path or couple the canonical VPD to one
model vendor.

## 11. Model-stack decision requirements

The model-stack comparison must include at least the current path and one
credible alternative path where available. It must compare:

- commercial/private use and source-disclosure obligations;
- terms for code, architecture, pretrained weights, training pipeline, exports,
  fine-tuned weights, and deployment artifacts;
- modification, redistribution, attribution, audit, renewal, termination, and
  support terms;
- required warehouse detection tasks and class extensibility;
- training reproducibility and export/runtime formats;
- compatibility with the existing detector interface and current MPS baseline;
- later Linux/CUDA support without selecting hardware;
- tracker and multi-rule output compatibility;
- security/supply-chain maintenance and release cadence;
- expected one-time and recurring costs; and
- migration/lock-in risk if the chosen path changes later.

If a path requires negotiated commercial terms, the public repository records
only the safe decision and applicable product boundary. Price quotes, account
details, contact information, and confidential terms remain in a private
founder record.

## 12. Dataset qualification record

Each candidate dataset receives a separate record. Combining several datasets
does not combine or erase their individual obligations. The minimum record is:

- canonical dataset name, publisher, version, and source;
- stated owner/licensor and license for media, annotations, metadata, code, and
  bundled weights separately;
- commercial use, adaptation, redistribution, attribution, share-alike,
  field-of-use, and trained-output implications;
- privacy, publicity, consent, sensitive-location, or personal-data concerns;
- entities/classes, annotation task/format, scene/geography/viewpoint coverage,
  negative examples, and known label-quality evidence;
- duplicate/source-overlap risk with other candidate datasets;
- access method and whether terms require account acceptance;
- recommended status, rationale, unresolved questions, and legal-review need;
  and
- intended future use: training, validation, final test, gap analysis, or
  excluded.

A dataset with a suitable annotation license but unclear image/video rights is
not qualified. A permissive software license attached to a repository does not
automatically license the dataset contents. Phase 3 records these distinctions;
it does not cure missing permission by attribution or notification.

## 13. Evaluation protocol boundary

The Phase 3 protocol must define three distinct evidence layers:

1. **Entity/model evidence (Phase 4):** Whether required objects/attributes are
   detected on untouched, representative offline examples, with class-level and
   scenario-level error analysis.
2. **Rule/system evidence (Phase 5):** Whether tracking, zones, timing, counts,
   relationships, VPD state, evidence capture, and multiple simultaneous rules
   produce the expected recorded-video outcomes.
3. **Real-site evidence (Phase 10):** Whether a particular camera-procedure pair
   reaches the approved precision/recall/false-alert/coverage criteria in shadow
   operation. This layer cannot be satisfied in Phase 3–5.

The protocol must prevent:

- training/test duplicate or scene leakage;
- tuning repeatedly against the final test set;
- aggregating classes or scenarios in a way that hides a critical failure;
- treating model confidence as calibrated probability or measured accuracy;
- treating object-detection metrics as procedure reliability;
- excluding difficult negatives after seeing results;
- reporting only a best run without reproducibility evidence; and
- converting offline evidence into a safety, compliance, capacity, or pilot
  claim.

P3-006 and P3-007 approved the evidence gates and formulas. Numeric Phase 4/5
tolerances remain deliberately deferred until the exact data and error costs
are characterized, and they must be frozen before blind final-test access.

## 14. Security, privacy, and ethical boundaries

Phase 3 introduces external research and supply-chain decisions even though it
does not process dataset contents. The plan therefore requires:

- no secrets, access tokens, private quotes, account identifiers, personal
  contacts, or accepted terms in repository artifacts;
- no external dataset/media in Git, fixtures, generated artifacts, caches, or
  ignored project data during this phase;
- no customer footage or Phase 2 test footage in a training/data proposal;
- separate analysis of footage rights and personal-data/privacy implications;
- explicit rejection of facial recognition, re-identification, protected-trait,
  emotion, intent, honesty, and individual productivity uses;
- wording that describes observable events rather than certifying safety or
  compliance; and
- dependency/supply-chain consideration for the recommended model stack.

A Critical/High rights or privacy ambiguity blocks admission of the affected
source/path to acquisition, training, evaluation, or release. A founder may
still record a technical selection while those downstream gates remain closed.

## 15. Work packages

| Package | Goal | Primary tickets | Exit evidence |
|---|---|---|---|
| A — entry and evidence controls | Establish current capability truth, decision IDs, research rules, and safe artifact boundaries. | P3-001 | Approved inventory/evidence templates and no hidden external action |
| B — product candidates | Research candidate rules and map their reusable/missing capabilities. | P3-002–P3-003 | Candidate assessment and complete capability matrix |
| C — commercial inputs | Compare model-stack rights/technical paths and qualify candidate dataset rights. | P3-004–P3-005 | Model decision packet and dataset rights inventory |
| D — evaluation | Define leakage-resistant model and rule evaluation with honest claim boundaries. | P3-006 | Approved-ready offline evaluation protocol |
| E — decision and closeout | Integrate recommendations, obtain founder decisions, independently review, and close the phase. | P3-007–P3-008 | Approved decision register and Phase 3 closeout report |

## 16. Dependencies and permitted parallelism

```text
P3-001 entry/evidence controls
   ├──→ P3-002 preset-candidate assessment → P3-003 capability matrix
   └──→ P3-004 model-stack and commercial-license assessment

P3-003 + P3-004 ──→ P3-005 dataset/annotation rights inventory

P3-003 + P3-004 + P3-005 ──→ P3-006 offline evaluation protocol

P3-002 through P3-006 ──→ P3-007 integrated founder decision package

Founder approval of P3-007 ──→ P3-008 independent closeout review
```

P3-002 and P3-004 may proceed in parallel after P3-001 because neither may
select the final catalogue or model path independently. P3-005 waits for the
capability and model-task boundaries so dataset research is targeted rather
than an unbounded search. P3-006 waits for the qualified input shapes so it does
not define metrics disconnected from the intended data/model task.

No parallel ticket may edit another ticket's decision artifact, assign a final
founder decision, or create external state. One integration owner resolves
cross-document terminology and decision-ID conflicts.

## 17. Stop and escalation conditions

Pause the affected ticket and surface the evidence when:

- a license or term is unavailable, contradictory, noncommercial, or ambiguous
  for the intended proprietary/commercial use;
- image/video rights differ from annotation or repository rights;
- terms appear to require source disclosure, redistribution, payment,
  attribution, renewal, audit, deletion, or field-of-use restrictions not yet
  considered;
- a candidate rule requires an unsupported or prohibited inference;
- ten useful presets cannot be supported without filler, unreasonable data,
  separate one-off models, or excessive configuration burden;
- candidate datasets do not cover important scenes, negatives, viewpoints, or
  classes;
- a decision would require accepting terms, contacting an outside party,
  spending money, downloading data, or changing external state;
- legal interpretation is necessary;
- a new fact materially changes the approved roadmap or product boundary; or
- an unrelated code/product defect is discovered.

The ticket may document a blocker and alternatives. It must not bypass the
condition or broaden its own scope to fix unrelated implementation.

## 18. Artifact and commit policy

Phase 3 repository artifacts contain concise research results, citations,
decision records, matrices, and the local-first/no-spend boundary only. They exclude dataset
contents, model weights, private agreements, credentials, personal data, raw
commercial proposals, and copied third-party documents.

Each completed execution ticket produces one reviewable commit containing its
research artifact, decision-register updates where applicable, relevant
cross-document synchronization, and validation evidence. Tickets do not stage,
commit, or push unrelated work. A ticket that reaches a founder decision is not
complete until the decision is explicitly recorded.

Recommended future Phase 3 artifacts are created by their owning tickets, not
by the planning ticket:

- `docs/architecture/PHASE_03_DECISION_REGISTER.md`
- `docs/product/PHASE_03_PRESET_CANDIDATES.md`
- `docs/product/PHASE_03_CAPABILITY_MATRIX.md`
- `docs/research/PHASE_03_MODEL_STACK_ASSESSMENT.md`
- `docs/research/PHASE_03_DATASET_RIGHTS_INVENTORY.md`
- `docs/architecture/PHASE_03_OFFLINE_EVALUATION_PROTOCOL.md`
- `docs/audits/PHASE_03_CLOSEOUT_REPORT.md`

The ticket executing an artifact may adjust its path only if it updates the
index and avoids duplicating an existing authority.

## 19. Verification and definition of done

Phase 3 is complete only when:

1. P3-001 through P3-008 are complete in the approved order.
2. Every selected preset has a complete capability-matrix row and objective
   observable wording.
3. The ten-preset selection has no hidden template-specific execution fork or
   unsupported inference.
4. Model-stack options have current first-party technical evidence and one
   founder-approved technical path; unresolved component rights remain gated
   from acquisition, training, evaluation, and release.
5. Every recommended dataset has separate media/annotation rights records;
   unresolved rights issues remain gated from acquisition, training,
   evaluation, and release.
6. The evaluation protocol separates model, recorded-rule, and real-site
   evidence and defines leakage controls and claim boundaries.
7. Known data, model, capability, privacy, cost, and evaluation gaps are
   explicit.
8. No dataset content, model artifact, private term, secret, personal data, or
   unauthorized external state is introduced.
9. Repository documentation is internally consistent with the current roadmap
   and completed Phase 0–2 history.
10. An independent review finds no unresolved Critical/High issue and the
    founder approves the Phase 3 closeout and Phase 4 planning handoff.

Planning documents, tickets, citations, or recommendations alone do not satisfy
these conditions before their execution evidence and decisions exist.

## 20. Approval record

- Founder approval of this plan: **Approved 2026-08-30 for P3-001–P3-006**
- Founder approval of the execution backlog: **Approved 2026-08-30 for
  P3-001–P3-006**
- Phase 3 read-only research execution authority: **Granted for P3-001–P3-006,
  ticket-by-ticket, with one local commit per ticket and no push**
- P3-007 founder decisions: **Approved 2026-08-31**
- P3-008 closeout: **Founder-approved 2026-09-01; Phase 3 complete**
- Phase 4 detailed-planning authority: **Granted**
- Dataset acquisition/training/spend authority: **Not granted**
- Camera/AWS/hardware/customer authority: **Not granted**
