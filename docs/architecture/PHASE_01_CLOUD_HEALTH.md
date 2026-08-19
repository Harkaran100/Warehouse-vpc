# Phase 1 — Cloud health ingestion and projection

**Owner:** P1-034
**Status:** Implemented and verified
**Depends on:** P1-007, P1-008, P1-021, P1-033

## Purpose

P1-034 turns P1-033's bounded, local `health.heartbeat` observations into a safe cloud view of one paired agent's current operational condition. The edge reports facts; only the cloud derives `HEALTHY`, `DEGRADED`, `STALE`, `OFFLINE`, `UNPAIRED`, or `REVOKED` using server time and the authoritative pairing state.

This is operational visibility only. It does not inspect camera video, create SMS intents, deliver credentials, or claim a camera stream is healthy.

## Ingest, identity, and retry boundary

The AWS IoT Rule remains the P1-021 broker-enriched request path. Its feature adapter, `AwsIotHeartbeatIngress`, accepts only a typed `health.heartbeat` envelope, an AWS IoT-proven certificate principal, and the installation's request topic. `AgentRequestAuthenticator` derives the tenant scope from the active paired certificate and applies canonical-envelope, freshness, and scope controls before the health service acts.

P1-034 deliberately does **not** add an append-only PostgreSQL receipt per heartbeat, including the normally generic P1-021 request receipt. That would make the normal sixty-second observation cadence into an unbounded relational history, contrary to TD-006. The P1-021 exception is narrow and explicit: health still receives certificate, scope, canonical, topic, and freshness validation, while its feature-owned monotonic effect supplies the replay safety. The one locked `agent_health_current` row is that effect:

1. the service serializes by installation;
2. it accepts a newer observation only when both its local sequence and observation timestamp do not move backward;
3. exact retry or an older observation returns the same current projection; and
4. a changed payload under the current observation identity fails closed.

Therefore a crash after P1-021 writes its generic authentication receipt but before/while the feature completes is recoverable: the retry re-enters the idempotent comparison rather than trusting the generic receipt as proof that the health effect already happened. The edge independently freezes one operation ID for each SQLite `health_buffer` row before network work, emits a fresh envelope message ID and produced-at timestamp on every delivery attempt, and marks the row delivered only after the cloud adapter returns successfully. This preserves the P1-021 freshness window after an outage while retaining one logical operation and immutable observation payload.

## Current snapshot and AWS IoT Device Shadow

`AwsIotDeviceShadowStore` writes the latest bounded reported document to the AWS IoT Thing whose name is the opaque `agent_installation_id`. The reported document contains the typed observation plus the cloud receipt time; AWS IoT maintains its normal Shadow version and per-field timestamps. The returned Shadow version and synchronization time are retained on the one current row.

PostgreSQL retains that same one current projection so later authorized API queries do not need direct Shadow access. It is not a heartbeat archive. If a Shadow write fails after the database effect commits, the caller receives a bounded failure; retrying the unchanged operation re-synchronizes the current snapshot without adding a transition. This is an intentionally explicit, recoverable cross-service boundary rather than pretending Aurora and Device Shadow form one distributed transaction.

P1-035 consumes this scoped projection through the human API. It accepts both
heartbeat representations 1 and 2 during upgrade, but always returns one
current snapshot. The P1-035 diagnostic service adds no heartbeat table and
never reads Device Shadow or edge SQLite directly.

## Projection rules

The deployment-owned defaults are configurable but constrained to expose a disconnection within five minutes:

| Condition | Derived state |
| --- | --- |
| installation revoked | `REVOKED` |
| installation is not paired | `UNPAIRED` |
| no paired observation yet, or latest observation age ≥ 5 minutes | `OFFLINE` |
| latest observation age ≥ 2 minutes and < 5 minutes | `STALE` |
| recent observation reports blocked/degraded process, rejected/unavailable configuration, unavailable selected accelerator, or issue codes | `DEGRADED` |
| otherwise | `HEALTHY` |

Age is measured from the observation timestamp against cloud server time, not from an MQTT connect/disconnect notification. AWS IoT lifecycle events may accelerate a future reconciliation trigger, but cannot by themselves change the state. A scheduler or scoped current-health query evaluates this same function, so a quiet agent becomes stale/offline even when no new message arrives.

Only state changes, configuration rejection, and configuration recovery append to `agent_health_transitions`; routine healthy messages replace the one current snapshot. Phase 2 camera-coverage gaps are intentionally not invented here.

## Migration and operations

The forward-only cloud migration `p1_034_001` adds `agent_health_current` and append-only `agent_health_transitions`. The edge migration `011_edge_heartbeat_delivery_operations` adds only the frozen operation identity for each retained heartbeat row; delivered rows and their mappings are pruned by the existing bounded-buffer housekeeping path.

Before pilot use, deploy the ingress composition with an IAM role limited to the intended `iot:UpdateThingShadow` operation and validate it with a real paired mTLS agent. Confirm the AWS Thing/policy naming, Shadow version/field timestamps, reconnect behavior, stale/offline timing, and the no-SMS health policy. Docker tests exercise the PostgreSQL and typed-adapter behavior; they do not claim to prove a real AWS IoT connection.

## Verification

Focused cloud tests use Docker PostgreSQL to cover normal replacement without history growth, late delivery, stale/offline/revoked projection, configuration rejection/recovery, a lost Shadow response followed by retry, and broker-topic ingress. Focused edge tests cover frozen envelope identities and a failed send that leaves the original observation retained. Full Phase 0 and Phase 1 regressions remain the integration gate.
