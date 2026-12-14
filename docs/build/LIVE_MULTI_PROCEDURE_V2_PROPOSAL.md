# Proposed live multi-procedure v2

**Status: proposal only.** This document does not authorize publication,
execution, pilot use, or a release, and does not change the current project
status. Live multi-procedure execution is not implemented. The current live
slice remains the confirmed single-procedure W-SAF-004 shadow flow.

## Existing path and constraints

- `contracts/live.py` defines the v1 `LiveShadowConfigurationBundle`, with one
  semantic procedure, threshold policy and confirmation. Its digests bind those
  facts to executable profile and threshold content.
- `cloud/live_configurations.py` confirms and publishes that single-procedure
  bundle. `cloud/live_configuration_polling.py` returns the same representation.
- `edge/live_state.py` validates and stages the v1 bundle;
  `edge/live_control.py` and `edge/lab_runtime.py` apply it and construct one
  `ConfirmedLiveShadowEvaluator` from it.
- `edge/live_evaluator.py` tracks presence state by zone and track for that
  procedure. `edge/live_evidence.py` verifies each candidate against the
  bundle's single procedure and confirmation before recording evidence.
- `cloud/event_ingest.py` independently verifies delivered event provenance
  against that bundle's procedure, confirmation, profile and model. A second
  evaluator's events cannot safely be attributed to the first procedure.

The development-only `MultiProcedureDevelopmentPlan` is a planning shape, not
a live bundle, confirmation, capability advertisement, or execution authority.

## Proposed deliverables, in order

1. **Versioned contract and negotiation.** Specify a distinct v2 live
   representation with a bounded, uniquely identified procedure collection and
   exact per-procedure semantic references, executable content, confirmation
   binding and threshold policy. Define the common camera, profile, source,
   model and evidence-policy bindings. Include all relevant fields in canonical
   digests. Negotiate an explicit multi-procedure capability; v1 remains the
   existing representation and incapable agents reject v2 rather than silently
   selecting one rule.
2. **Confirmation and publication.** Define whether shared changes invalidate
   all confirmations and how an individual procedure change invalidates its
   confirmation. Extend cloud confirmation, publication, persistence and
   polling with version-aware validation and migrations. Preserve the v1
   digest and confirmation semantics and existing v1 clients.
3. **Edge staging and session execution.** Extend edge persistence, staging,
   credential preflight, application, restart and rollback to accept the
   negotiated v2 representation. Decode and track each frame once, dispatch
   detections to independent per-procedure evaluator state, and reset every
   state at the stream or configuration boundary. Define how a failed
   procedure is isolated and surfaced without presenting unobserved coverage
   as healthy; shared source or inference failures affect the stream.
4. **Evidence and ingestion.** Bind every event and evidence package to the
   exact procedure version/hash and its confirmation as well as the shared
   bundle, profile, model, processing run and stream session. Isolate occurrence
   and capture state by procedure, not track ID alone. Extend local persistence,
   outbox/recovery, delivery and cloud ingestion validation to verify the
   corresponding v2 procedure and confirmation while retaining v1 handling.
5. **Review, operations and controlled qualification.** Expose per-procedure
   state, failures and event attribution through appropriate review and
   operational surfaces. Exercise the complete recorded and live-shadow paths
   on controlled inputs before any separate hardware or site qualification.

## Acceptance checks

- Existing v1 golden fixtures, confirmation digests, publication, edge
  application, event ingestion and recovery tests remain unchanged and pass.
- Capability negotiation sends v2 only to compatible agents; unsupported,
  malformed, duplicate, stale, tampered, cross-camera or unconfirmed procedure
  references fail closed, including after restart and rollback.
- One source/inference pass feeds at least two independently configured
  procedures; simultaneous and repeated track IDs do not collide across
  procedure state, evidence, event IDs or confirmation provenance.
- Changing shared semantic inputs or a procedure's inputs has the documented
  confirmation-invalidation effect; unchanged procedures retain only the
  confirmations that the approved v2 policy explicitly permits.
- Per-procedure failures, evidence-write failure, shared inference failure,
  interruption and restart produce truthful coverage and recoverable records;
  the cloud rejects wrong procedure, digest, confirmation, session or bundle
  bindings.
- Recorded-video and controlled live-shadow end-to-end tests demonstrate
  independent evidence and review attribution. These checks alone do not
  establish real-site accuracy or release approval.
