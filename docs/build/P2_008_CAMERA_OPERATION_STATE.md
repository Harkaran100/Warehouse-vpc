# P2-008 — Camera Operation and Coverage State

**Ticket:** P2-008 — Project bounded camera operation and coverage state in cloud
**Status:** Implemented locally; P2-016 owns authenticated live edge reporting.

## Purpose

This ticket gives the cloud a bounded, truthful projection of one camera's
last known Phase 2 operation facts. It stores the requested and acknowledged
live state, exact selected configuration/profile identity, observed source
state, active stream-session identity, and explicit intervals where coverage
was not observed. It does not connect to a camera, accept a browser command,
or make the cloud a video system.

## Durable constraints

- The current row is bound to exactly one organization, facility, paired agent
  installation, camera, and currently selected P2-007 live configuration. A
  report with a substituted scope, configuration ID/digest, or profile cannot
  advance it.
- A report operation is digest-bound for retry convergence. A conflicting reuse
  fails closed, and an equal or older observation cannot move the current state
  or last-observed time backward. Routine newer reports refresh one current row;
  only material state/configuration/session/error changes append a transition.
- Camera-source facts use the closed P2-004 observed-state vocabulary. This
  keeps source unavailability, source-authentication failure, decoder failure,
  configuration block, explicit pause, recovered monitoring, and agent-offline
  observation distinct. It does not reinterpret a missing report as an edge
  assertion about platform health.
- Freshness is calculated only by the cloud from receipt time: current, stale
  after two minutes, and offline after five minutes at most. Thus a previously
  reporting disconnected camera becomes visible within the Phase 2 bound
  without allowing the edge to self-label customer-facing health.
- Coverage gaps are explicit, scoped records with a start, optional end,
  reason, and prior stream-session identity. There can be one open gap per
  camera; the same operation may close its own gap but cannot rewrite its
  original provenance.
- Persistence, audit payloads, and human read responses contain only opaque
  IDs, safe enum/reason/error-code facts, timestamps, and profile references.
  They contain no RTSP value, credential/provider reference, frame/media data,
  source URL, or high-cardinality telemetry.

## Ownership boundary

The human API provides scoped, audited `GET` projections for current operation
state and coverage-gap history only. The service's write methods are a trusted
internal boundary, not an HTTP endpoint. P2-016 will authenticate live edge
reports through the established outbound transport and call that boundary;
P2-021 will render these safe states in the operations UI. P1 agent health
remains a separate platform-health projection.

## Verification

`tests/phase2/cloud/test_camera_operations.py` uses the P2-003 disposable
Docker PostgreSQL environment. It proves scope/configuration binding, exact
retry behavior, out-of-order monotonicity, material-only transition history,
server-derived stale/offline status, explicit idempotent non-overlapping gaps,
audited human reads, and secret-free GET-only API surface. The Phase 1
migration tests advance through the `p2_008_001` forward-only head and compare
that schema with canonical SQLAlchemy metadata.
