# Phase 1 — Bounded edge heartbeat observations

**Owner:** P1-033

## Purpose

P1-033 lets a paired edge installation produce a small, versioned, secret-free
observation of its own operational facts. It does not decide that the agent is
`HEALTHY`, `STALE`, or `OFFLINE`: P1-034 authenticates, ingests, and projects
those cloud-visible states from trusted observations and server time.

This boundary keeps routine telemetry bounded while ensuring a local restart or
cloud outage cannot silently lose the facts required to explain degraded edge
operation.

## Contract and contents

`health.heartbeat` version 2 is an edge-to-cloud, agent-installation-scoped
contract with operation kind `heartbeat`. Its immutable payload contains:

- a random observation/message identity, a monotonic local buffer sequence,
  UTC observation time, correlation identity, and capability advertisement;
- active configuration ID and **content digest** when one is applied, or a
  bounded configuration result (`NONE`, `REJECTED`, or `UNAVAILABLE`);
- last successful control-contact time when the transport has measured one;
- aggregate pending event/evidence/configuration outbox count and oldest age,
  unreleased quarantine count, and the latest durable successful-sync time;
- free and total state-volume capacity, plus local process state;
- selected accelerator fact, execution availability, and bounded reason codes;
- an externally measured clock-offset estimate when available; and
- sorted bounded issue codes.

It never contains a UI health label, RTSP URL, credential, certificate,
customer input, filesystem path, video frame, or media bytes. CPU is not an
allowed “available” accelerator representation: Phase 1 must not report a
silent CPU fallback as healthy. The future Linux/CUDA deployment can report
`CUDA`; unavailable hardware is explicit.

The trust catalogue accepts both representation 2 and the prior representation
1 while paired agents upgrade. New observations use version 2. Retained
version-1 SQLite observations remain canonical and are delivered as version 1;
the cloud/API represent the two newer synchronization facts as unavailable for
those snapshots instead of guessing.

## Local durability and scheduling

`EdgeHeartbeatService` first compares the canonical facts with the one durable
`heartbeat_publication_state` row for the installation. It writes a new
observation when either:

- no observation has been retained yet;
- the approximately 60-second, deployment-configurable cadence has elapsed; or
- material facts changed.

The service appends the canonical typed payload to P1-016's `health_buffer` and
updates that publication state in **the same SQLite transaction**. A restart
therefore preserves both the cadence decision and the next sequence. The
existing lower-priority buffer limits remain authoritative: at most 240
undelivered observations or 1 MiB by default. At capacity, the operation fails
with a stable error and retains every existing observation; it never evicts
event/evidence/outbox work or rewrites an undelivered heartbeat.

P1-034 will consume and mark these rows delivered only after authenticated cloud
acceptance. It owns remote retry semantics, AWS IoT Device Shadow updates,
out-of-order handling, server-side stale/offline thresholds, and PostgreSQL
transition persistence. P1-033 intentionally creates no speculative HTTP/MQTT
endpoint or Device Shadow implementation.

## Local collection boundary

`collect_local_heartbeat_facts` reads only local aggregate state. The control
transport and clock synchronizer supply their own measured timestamps; the
collector does not invent contact or offset from a local write. Active
configuration is read through P1-024's existing local pointer so the real
immutable content digest is retained, not an enclosing-wire digest.

The current development host’s unavailable MPS runtime is reportable as
`MPS` with `execution_available=false` and a stable `mps_unavailable` reason.
This produces an explicit operational fact; it neither enables CPU inference
nor prevents the contract and buffering logic from being tested.

## Verification

Focused tests cover typed golden fixtures, contract registration, forbidden
extra fields, inconsistent disk/outbox/configuration facts, unavailable
accelerator reporting, first/cadenced/material publication, restart continuity,
canonical SQLite payload recovery, and bounded-buffer retention. Full Phase 0
and Phase 1 regressions remain the ticket gate.

## Operational follow-up

Before pilot use, P1-034's deployed AWS IoT mTLS/Device Shadow path must be
validated with a real paired agent. The deployment must verify that contact
timestamps, server-side threshold evaluation, current Shadow fields, and the
no-SMS health policy work together. That is intentionally later cloud-ingest
work, not a missing P1-033 local recovery behavior.
