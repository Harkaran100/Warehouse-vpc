# Phase 1 Edge Supervisor and Recorded-Execution Boundary

**Ticket:** P1-013
**Status:** Implemented
**References:** NFR-040–NFR-043, NFR-048; Phase 1 Sections 6.2 and P1-07

## 1. Purpose and scope

P1-013 separates the persistent edge-service lifecycle from the Phase 0
recorded-video computer-vision loop. `EdgeSupervisor` owns service state,
shutdown requests, the shutdown deadline, and execution-boundary failures.
`RecordedVideoExecutionAdapter` owns creation, use, and closure of the existing
Layer 9 `SiteAgent`.

This ticket does not add RTSP access, cloud calls, pairing, configuration
download, outbox delivery, automatic restart, single-instance locking, or
resource-pressure recovery. Those remain with P1-014 onward and Phase 2. It
also adds no network dependency to ingestion, inference, tracking, VPD
evaluation, or evidence capture.

## 2. Ownership boundary

```text
OS signal / operator request
           │
           ▼
EdgeSupervisor
  state + first shutdown request + deadline + terminal result
           │ ExecutionAdapter protocol
           ▼
RecordedVideoExecutionAdapter              future RTSP adapter (Phase 2)
  creates/closes one SiteAgent              owns reconnect/session loop
  loops finite upload jobs                  resets tracker per new session
           │
           ▼
Phase 0 SiteAgent → detector/tracker → VPD → evidence → review store
```

The adapter, not the supervisor, owns execution resources. This avoids a
competing thread closing a database or evidence writer while it may still be
committing a durable boundary. An adapter must close its resources before its
`execute()` method returns.

The edge operational schema created by P1-012 is intentionally not written by
this adapter yet. Transactional event/outbox adaptation belongs to P1-015; P1-013
must not guess those lifecycle transitions.

## 3. Lifecycle contract

`EdgeSupervisor` instances are one-use. A fresh instance represents a fresh
service attempt and prevents an implicit in-process restart from concealing a
stream-session, identity, or recovery boundary.

| State | Meaning | Normal next states |
|---|---|---|
| `NEW` | Constructed; adapter has not started | `STARTING`, `STOPPING` |
| `STARTING` | Worker was accepted and execution is beginning | `RUNNING`, `STOPPING`, `FAILED` |
| `RUNNING` | Adapter owns the active execution workload | `STOPPING`, `STOPPED`, `FAILED` |
| `STOPPING` | First shutdown request is recorded and delivered | `STOPPED`, `FAILED` |
| `STOPPED` | Adapter completed or cooperatively stopped | terminal |
| `FAILED` | Adapter, lifecycle, or deadline failed | terminal |

Normal finite recorded EOF produces adapter status `COMPLETED` and supervisor
state `STOPPED`. It is not encoded as the only possible service behavior. A
future RTSP adapter may remain inside `execute()` for the life of one continuous
camera assignment. A transient disconnect ends one stream session, resets its
session-scoped tracker state, and reconnects within that adapter; it does not
stop the persistent supervisor. The adapter returns only for shutdown, camera
replacement/configuration activation that requires a controlled restart, or an
explicit unrecoverable/blocking failure.

An adapter returns one typed `AdapterResult`: `COMPLETED`, `INTERRUPTED`, or
`FAILED`. Failed results require a stable failure code and diagnostic message.
The supervisor converts an uncaught adapter exception into an explicit
`adapter_exception` failure rather than leaving service state ambiguous.

## 4. Bounded shutdown

The first shutdown request wins. It records a bounded cause, optional original
signal number, monotonic request time, and monotonic deadline. Repeated requests
do not replace that identity or extend the deadline.

The supervisor delivers the request through the adapter's thread-safe
`request_shutdown()` method. The recorded adapter forwards the signal to
`SiteAgent.request_shutdown()`, which already stops at a frame boundary and
flushes/persists in-flight evidence. A request received during model/agent
startup is retained and forwarded immediately after construction.

Adapter execution runs in a daemon worker so the control loop can stop waiting
at the deadline. If the adapter has not returned, the supervisor reaches
`FAILED` with code `shutdown_timeout`; it does not force-close resources from a
second thread. The hosting process must then exit and allow P1-016 recovery to
inspect the last durable boundary on restart. Forcefully killing Python work or
claiming a clean stop while it still owns storage would be less safe.

The current default shutdown bound is 30 seconds. This is a service-lifecycle
bound, not a camera heartbeat interval and not an inference timeout.

## 5. Recorded adapter behavior

The adapter preserves Layer 9 semantics:

- the YOLO model and database are created once per batch through the existing
  `SiteAgent.from_config()` path;
- jobs are processed sequentially through unchanged `run_upload()` calls;
- camera/profile rejection remains a recoverable rejected job;
- corrupt/source failures returned as `ClipResult.error` remain failed jobs;
- a Layer 9 fatal error stops the batch and fails the supervisor;
- cooperative interruption stops the batch after Layer 9 flushes evidence; and
- the agent is closed exactly once on success, recoverable failures, fatal
  execution failures, and shutdown-handoff failures.

The CLI now installs signal handlers against the supervisor and renders the
typed recorded summary. Its input contract, exit codes, per-clip outcomes,
aggregate counts, and Phase 0 processing path remain intact.

## 6. Future live-camera boundary

P1-013 defines an interface that can host a continuous adapter but does not
pretend to implement it. In Phase 2, tracker state should persist while one
camera stream session remains continuous. Disconnect/reconnect, camera
replacement, or another explicit stream-session boundary must reset
session-scoped tracking state. Ordinary disconnect/reconnect handling remains
inside the long-running adapter so the supervisor can stay `RUNNING` through a
bounded reconnect attempt. Recorded-file EOF remains only a fixture-adapter
completion condition.

Device selection, video source, persistence, and transport remain behind their
existing/narrow boundaries so replacing the initial macOS/MPS host with a
Linux/CUDA server does not change supervisor or VPD domain logic.

## 7. Verification ownership

P1-013 tests cover:

- fake-adapter lifecycle and terminal state;
- future continuous-style cooperative shutdown;
- first-request-wins behavior and signal forwarding;
- stop-before-run behavior;
- non-cooperative adapter deadline enforcement;
- adapter exception, startup, fatal execution, and close failures;
- recorded success, rejection, recoverable failure, interruption, and counts;
- the existing Layer 9 unit/CLI suite; and
- a real recorded-video end-to-end run through the supervisor adapter.

P1-014 owns concurrent-process/single-instance protection. P1-015 owns atomic
event/outbox persistence. P1-016 owns crash restart, database/resource
diagnostics, and recovery after an enforced shutdown timeout.
