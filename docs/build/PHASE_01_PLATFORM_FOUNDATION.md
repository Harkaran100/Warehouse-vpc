# Phase 1 — Production Platform Foundation

**Parent roadmap:** [`../ROADMAP.md`](../ROADMAP.md)
**Version:** 1.0
**Date:** 2026-08-13
**Status:** Complete — Phase 1 closeout formally approved 2026-08-22; Phase 2 planning authorized
**Entry gate:** [`PHASE_00_V1_CLOSEOUT.md`](PHASE_00_V1_CLOSEOUT.md)
**Governs:** Edge/cloud platform contracts and minimum administration foundation

**Required identity contract:**
[`../architecture/IDENTITY_AND_DELIVERY_RETRY.md`](../architecture/IDENTITY_AND_DELIVERY_RETRY.md)

**P1-001 decision register:**
[`../architecture/PHASE_01_DECISION_REGISTER.md`](../architecture/PHASE_01_DECISION_REGISTER.md)

**Phase 1 threat and verification policy:**
[`../architecture/PHASE_01_THREAT_MODEL.md`](../architecture/PHASE_01_THREAT_MODEL.md)
and
[`../architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md`](../architecture/PHASE_01_SECURITY_VERIFICATION_MATRIX.md)

**Commit-sized execution backlog:**
[`PHASE_01_EXECUTION_TICKETS.md`](PHASE_01_EXECUTION_TICKETS.md)

**Implemented cloud domain schema:**
[`../architecture/PHASE_01_CLOUD_DOMAIN_SCHEMA.md`](../architecture/PHASE_01_CLOUD_DOMAIN_SCHEMA.md)

**Implemented tenant-scoped cloud repositories:**
[`../architecture/PHASE_01_TENANT_REPOSITORIES.md`](../architecture/PHASE_01_TENANT_REPOSITORIES.md)

**Implemented cloud pairing challenges:**
[`../architecture/PHASE_01_PAIRING_CHALLENGES.md`](../architecture/PHASE_01_PAIRING_CHALLENGES.md)

**Implemented local edge installation boundary:**
[`../architecture/PHASE_01_EDGE_INSTALLATION.md`](../architecture/PHASE_01_EDGE_INSTALLATION.md)

**Implemented local edge outbox adaptation:**
[`../architecture/PHASE_01_EDGE_OUTBOX_ADAPTATION.md`](../architecture/PHASE_01_EDGE_OUTBOX_ADAPTATION.md)

**Implemented development-host runtime:**
[`../architecture/PHASE_01_DEVELOPMENT_HOST_RUNTIME.md`](../architecture/PHASE_01_DEVELOPMENT_HOST_RUNTIME.md)

**Implemented transactional edge configuration application:**
[`../architecture/PHASE_01_CONFIGURATION_APPLICATION.md`](../architecture/PHASE_01_CONFIGURATION_APPLICATION.md)

## 1. Purpose

Phase 1 creates the smallest secure production-platform boundary around the
verified v1 core. It establishes tenant identity, facility and camera metadata,
site-agent pairing, cloud-managed RTSP secrets, immutable configuration
delivery, local durable outbox semantics, cloud persistence, health exchange,
and the minimum authenticated administration UI needed to operate those
capabilities.

Phase 1 deliberately does not claim live monitoring. The edge may use recorded
fixtures and synthetic contract data to prove every control and synchronization
path. Production RTSP decode, reconnection, live zone setup, event review, and
the complete one-camera workflow belong to Phase 2. Phase 1 must not delay that
validation for premature server purchasing, fleet operations, or multi-camera
capacity work.

## 2. Outcome and gate

**Outcome:** A warehouse organization can create a facility, pair a standardized
site agent through an outbound-only connection, register camera metadata, enter
an RTSP credential without exposing it, publish a versioned non-live
configuration bundle, observe the agent's acknowledgement and health, and prove
idempotent event/evidence synchronization using recorded or synthetic fixtures.

**Phase gate:** A paired edge agent and cloud account exchange authenticated,
tenant-scoped, versioned configuration and health data; secret access is limited
to the intended agent; synchronization retries converge without duplicate
records or artifacts; and no continuous video leaves the site boundary.

## 3. Dependencies

Phase 1 starts only when:

- the Phase 0 closeout report is approved;
- no unresolved v1 data-integrity issue would be hidden by the new boundary;
- the v1 repository state and migration assumptions are reproducible;
- event, evidence, source, processing-run, and stream-session identity
  requirements are documented; and
- the founding product, specification, and roadmap documents remain the
  governing scope.

Phase 1 must consume the existing detector, VPD evaluator, evidence, review,
reporting, and local persistence logic through explicit interfaces. Replacing a
v1 component requires an architecture decision record (ADR) with evidence that
an adapter or migration is insufficient.

## 4. Scope

### 4.1 In scope

- Cloud organization, facility, user-role, site-agent, camera-metadata,
  credential-reference, and configuration-bundle records.
- A cloud API/control plane, PostgreSQL schema, object-storage namespace, secret
  storage integration, and minimal authenticated administration UI.
- User authentication and initial organization/facility-scoped authorization.
- A site-agent identity, secure pairing and revocation flow, and outbound-only
  control connection.
- Cloud entry, masking, rotation, revocation, and paired-agent-only delivery of
  RTSP credentials.
- Immutable, versioned configuration bundles with validation, signatures or
  authenticated integrity, acknowledgement, rejection, and rollback semantics.
- A durable local edge outbox and idempotent upload protocol for event metadata
  and evidence, proven with recorded-video or synthetic fixtures.
- Heartbeat and health-state exchange displayed in the UI without SMS.
- Audit records for administrative, credential, pairing, configuration, and
  evidence-access operations implemented in this phase.
- A fixed initial retention/deletion foundation for cloud objects and metadata;
  customer-configurable policy belongs to the pilot phase.
- Portable runtime boundaries and reproducible development-host packaging using
  the existing macOS/MPS machine, without selecting or purchasing pilot hardware.
- Automated contract, migration, security, failure, and end-to-end foundation
  tests.

### 4.2 Explicitly out of scope

- Reading or continuously processing a production RTSP stream.
- Camera reconnect, stale-frame, resolution-change, or live coverage-gap logic.
- Live inference, live event creation, or multi-camera scheduling.
- Zone drawing, setup snapshot workflow, full procedure authoring, shadow
  review, evidence playback, or reporting UI.
- `ACTIVE` procedures, SMS delivery, delayed-event messaging, email, or webhook.
- Additional templates, VPD primitives, custom language compilation, or model
  fine-tuning.
- Supporting six concurrent cameras; that is a Phase 8 candidate-capacity gate.
- Selecting or purchasing the production pilot server; Linux/CUDA portability
  belongs to Phase 6, operations/update/backup controls to Phase 7, temporary
  hardware and multi-camera qualification to Phase 8, and permanent procurement
  to Phase 9.
- A degraded CPU execution mode. Hardware fallback remains disabled unless later
  evidence proves it can meet a declared procedure requirement.
- Cross-industry product features.
- Automated billing or speculative third-party integrations.

The presence of an RTSP credential in Phase 1 proves secure management and
delivery only. The site agent must not open the camera stream until Phase 2.

## 5. Architecture principles

1. **Edge execution, cloud control.** Frames, decoding, inference, tracking, VPD
   execution, and initial evidence capture remain on the site server.
2. **Outbound-only site connection.** The cloud does not require an inbound port
   into the warehouse network.
3. **No continuous video upload.** Phase 1 tests only triggered fixture evidence
   and metadata. Setup snapshots are a Phase 2 workflow.
4. **Offline durability.** Loss of cloud connectivity cannot delete finalized
   local work or block future local monitoring.
5. **Immutable configuration.** Published configuration is never edited in
   place. A change creates a new bundle/version.
6. **Explicit acknowledgement.** Cloud intent is not shown as edge-active until
   that exact agent validates and acknowledges that exact bundle.
7. **At-least-once transport, idempotent effects.** Retries are expected; a
   stable idempotency key and content digest make repeated delivery converge.
8. **Tenant isolation by construction.** Every cloud query and object path is
   scoped through an authorized organization and facility, not filtered only in
   the UI.
9. **Secrets are not ordinary configuration.** Configuration contains secret
   references, never plaintext credentials.
10. **Existing v1 core behind adapters.** Cloud concerns do not enter the
    deterministic VPD engine or detector interfaces.
11. **Visible degradation.** Hardware fallback, stale configuration, rejected
    configuration, and lost connectivity are explicit health states.
12. **Warehouse scope, reusable contracts.** Core identifiers and APIs do not
    encode one template or warehouse-specific control flow.
13. **Portable where replacement is foreseeable.** Video sources, inference
    runtime/device selection, edge persistence, cloud transport, object storage,
    and secret management use narrow boundaries. Domain and VPD logic must not
    depend on macOS/MPS, a future Linux/CUDA server, or one cloud vendor. Do not
    manufacture abstractions for components with no foreseeable replacement.
14. **Bounded, secret-safe observability.** Developer telemetry is structured,
    correlated, explicitly retained, and cost-bounded. It never substitutes for
    customer-visible health or durable audit records.

## 6. Logical architecture

```text
Cloud
┌──────────────────────────────────────────────────────────────────────┐
│ Auth / RBAC ─ Admin UI ─ Control API ─ PostgreSQL                    │
│                              │           │                           │
│                    Secret manager     Audit log                      │
│                              │           │                           │
│                    Object storage ─ Sync/idempotency service         │
└──────────────────────────────┬───────────────────────────────────────┘
                               │ HTTPS, agent-initiated only
Site network                   │
┌──────────────────────────────▼───────────────────────────────────────┐
│ Site-agent supervisor                                                │
│  identity/pairing │ config client │ health │ outbox sync │ runtime   │
│          │                 │                    │                     │
│          └────────── local durable operational store ────────────────┤
│                                    │                                 │
│                     v1 execution adapter (recorded fixture in P1)    │
│                     live RTSP execution begins in Phase 2            │
└──────────────────────────────────────────────────────────────────────┘
```

### 6.1 Cloud control plane

Use a modular monolith for the initial control plane unless an approved ADR
demonstrates a concrete need for separate services. It owns:

- user identity integration and authorization;
- organization/facility/agent/camera metadata;
- pairing, credential references, and configuration publication;
- health ingestion and status projection;
- idempotent event/evidence ingestion;
- PostgreSQL transactions and object-storage coordination;
- audit and retention jobs; and
- the minimal Phase 1 administration UI/API.

Module boundaries must remain explicit so high-load evidence ingestion or fleet
operations can be separated later without changing public contracts.

### 6.2 Site-agent supervisor

The production agent process is distinct from the inference loop. In Phase 1 it
owns:

- device identity and pairing state;
- outbound authenticated control requests;
- configuration download, local validation, activation, acknowledgement, and
  rollback pointer;
- local secret receipt and protected storage/access;
- durable outbox upload and retry;
- health observation and heartbeat publication;
- runtime capability/version state and secret-safe diagnostics; and
- invocation of the existing recorded-video pipeline through an adapter for
  contract verification.

Phase 1 must not retrofit network calls into the pure VPD evaluator.

### 6.3 Persistence responsibilities

| Store | Responsibility | Must not contain |
|---|---|---|
| Edge embedded store | Applied config state, local agent/camera identity, processing runs, events, evidence manifest, durable outbox, retry state, health buffer | Cloud user sessions; unencrypted reusable cloud credentials |
| AWS IoT Device Shadow | Latest reported agent-health snapshot, per-field timestamps, and shadow version | Durable audit/transition history; authorization state; secrets; frames or continuous footage |
| Cloud PostgreSQL | Tenant/domain records, bundle metadata, acknowledgements, event metadata, evidence manifests, meaningful health transitions, audit, retention state | Routine unchanged heartbeat history; raw continuous video; plaintext RTSP passwords |
| Cloud object storage | Triggered evidence objects and their immutable versions/digests | Continuous camera footage; plaintext credentials |
| Secret manager | Encrypted camera credential material and rotation metadata | Event/evidence payloads; authorization rules |

PostgreSQL is the cloud system of record. It does not replace the edge database
needed for offline execution and retry.

## 7. Domain and identity model

### 7.1 Ownership hierarchy

```text
Organization
└── Facility
    ├── SiteAgent
    ├── Camera
    │   └── LocationProfile versions (Phase 2 authoring)
    └── Procedure assignments (Phase 2 lifecycle)
```

A camera belongs to one facility. A site agent belongs to one facility in Phase
1 and may be reassigned only through an audited revoke-and-pair workflow. An
authorized administrator may create, replace, or revoke a camera credential but
cannot read it back. Plaintext retrieval is limited to the currently paired site
agent for that facility.

### 7.2 Stable identifiers

All identifiers are opaque, globally unique, immutable strings; display names
are mutable and never used as keys.

| Identifier | Scope and invariant |
|---|---|
| `organization_id` | Tenant boundary for all cloud authorization and storage |
| `facility_id` | Warehouse site within one organization |
| `site_agent_id` | Durable logical installation identity, not hostname or IP |
| `agent_installation_id` | One installed instance; changes on deliberate re-enrollment |
| `camera_id` | Logical fixed camera, independent of RTSP URL or credential rotation |
| `credential_id` | Secret reference/version; never secret material |
| `configuration_bundle_id` | Immutable published bundle identity |
| `configuration_version` | Monotonic version within its declared scope |
| `processing_run_id` | Unique attempt to process one source/session under fixed versions |
| `source_asset_id` | Stable recorded-upload identity; Phase 2 adds live-source semantics |
| `stream_session_id` | One future continuous observable connection interval |
| `occurrence_id` | One logical rule occurrence within a source/session, independent of tracker ID |
| `event_id` | Durable occurrence identity independent of tracker ID |
| `evidence_id` | Immutable evidence artifact identity with digest |
| `outbox_item_id` | Stable retry/idempotency identity for one sync operation |
| `notification_intent_id` | Reserved future identity for one logical eligible event/action/destination notification; health never creates one |
| `notification_attempt_id` | Reserved future identity for one auditable provider attempt under an intent |

Every mutable record also carries creation/update timestamps and a schema
version. Every edge-produced record carries the producing agent installation,
camera, configuration bundle, VPD, location profile, model, pipeline, processing
run, and source/session identities applicable to it.

### 7.3 Delivery-retry idempotency

Phase 1 must implement these externally observable rules:

- Retrying the same outbox operation returns the original logical result.
- If the same idempotency key arrives with a different digest or tenant scope,
  ingestion rejects it as an integrity/security error.
- Retrying event metadata, evidence upload, or acknowledgement delivery
  converges on the already-created operation rather than duplicating its effect.
- Independent inference/reprocessing runs remain distinct results and are not
  semantically merged by Phase 1.
- The cloud stores the original acknowledgement atomically with the first
  effect under a database uniqueness constraint; application-level
  read-before-write is not sufficient.
- An idempotency receipt or compact tombstone is retained while the original
  operation can legitimately retry.
- Phase 1 contract fixtures reserve one future notification intent and
  auditable provider-attempt identities. They do not send SMS. A later provider
  integration must use idempotency/reconciliation where possible and explicitly
  handle ambiguous submissions rather than promise exactly-once SMS.

## 8. State machines

### 8.1 Site-agent lifecycle

```text
UNPAIRED → PAIRING_PENDING → PAIRED → REVOKED
                 │              │
                 └→ EXPIRED     └→ ROTATION_REQUIRED
```

- Pairing uses a short-lived, single-use enrollment challenge.
- Pairing completion binds the agent installation to one facility and a durable
  device identity.
- Expired or reused challenges fail without revealing whether another tenant
  owns an identifier.
- Revocation prevents future control, secret, and upload access.
- Device credential rotation does not change the logical `site_agent_id`.

### 8.2 Configuration lifecycle

```text
DRAFT → PUBLISHED → AVAILABLE_TO_AGENT → APPLIED
                    │                    │
                    └→ EXPIRED           └→ REJECTED
                                           │
                               corrected new version → PUBLISHED
```

- A published bundle is immutable and content-addressed by a canonical digest.
- The agent validates schema, scope, compatibility, references, and integrity
  before making the bundle active.
- Applying the bundle and updating the local active pointer are transactional.
- The acknowledgement reports `APPLIED` or a structured `REJECTED` reason with
  no secret values.
- The UI distinguishes cloud-published, delivered, edge-applied, rejected, and
  stale states.
- Rollback means publishing or selecting a previously valid immutable bundle;
  history is never rewritten.

### 8.3 Outbox lifecycle

```text
PENDING → IN_FLIGHT → ACKNOWLEDGED
   ↑          │
   └──────── RETRYABLE_FAILURE
              │
              └→ PERMANENT_FAILURE / QUARANTINED
```

- The event and its first outbox row commit in one local transaction.
- Retry uses exponential backoff with jitter and a configured ceiling.
- Network timeout after cloud commit is expected: retry returns the original
  acknowledgement through the idempotency key.
- Permanent schema, authorization, scope, or digest failures are quarantined and
  visible; they are not retried forever.
- Evidence upload is not considered complete until the cloud verifies its size
  and digest and commits the manifest state.

### 8.4 Health lifecycle

Minimum states are `HEALTHY`, `DEGRADED`, `STALE`, `OFFLINE`, `UNPAIRED`, and
`REVOKED`. Phase 1 health covers the agent/control connection, config status,
outbox backlog, storage capacity, service version, accelerator availability, and
clock offset. Camera-stream health starts in Phase 2.

Health state appears in the UI. It never sends SMS in the first pilot design.

## 9. Control and synchronization contracts

The detailed API may use REST/JSON over HTTPS unless an approved ADR selects an
equivalent transport. Regardless of transport, the following semantic contracts
are mandatory.

### 9.1 Pairing contract

- An authenticated administrator creates a short-lived enrollment challenge for
  a specific facility.
- The unpaired agent submits the challenge and proves possession of its generated
  device key.
- The cloud atomically consumes the challenge and returns the agent identity,
  tenant/facility scope, trust material, and control endpoint metadata.
- Secrets and camera configuration are unavailable until pairing completes.
- Pair, revoke, and rotate operations are audit logged.

### 9.2 Configuration contract

- Agent request includes agent installation, current bundle ID/digest, supported
  schema range, software/pipeline version, and request nonce/time.
- Response is `NO_CHANGE` or one immutable bundle plus integrity metadata.
- Bundle contains references to secrets, not secret values.
- Agent acknowledgement includes bundle ID/digest, result, applied time, active
  prior bundle, and structured rejection details.
- Repeated acknowledgement is idempotent.

### 9.3 Credential contract

- Only an authorized cloud administrator can create, replace, or revoke a camera
  secret.
- The UI never reads an existing password back; it displays only masked metadata
  such as username hint and last rotation time.
- General PostgreSQL rows contain a secret reference and non-sensitive metadata.
- Delivery requires a paired, authorized agent and is protected specifically for
  that agent/session using the ADR-selected mechanism.
- The agent acknowledges only secret version receipt/status, never content.
- Every implemented output channel—including logs, exception messages, metrics,
  audit payloads, test snapshots, database exports, and support diagnostics—is
  scanned for secret leakage.
- Revocation or camera reassignment prevents further retrieval and causes local
  removal according to the approved offline/rotation policy.

### 9.4 Event and evidence synchronization contract

- Metadata and evidence manifest upload use a stable outbox idempotency key.
- Cloud authorization derives tenant/facility from the authenticated agent and
  rejects conflicting payload scope.
- Metadata is validated before object upload is authorized.
- Object upload uses a bounded, expiring authorization scoped to one object key,
  size range, and content type.
- Edge computes a digest; cloud verifies size and digest before marking evidence
  available.
- Database state distinguishes metadata received, object pending, verified,
  failed, and deleted.
- Retried metadata or completion calls return the original record when key and
  digest agree.
- Object keys are generated from trusted identifiers, never raw filenames.
- Phase 1 uses recorded/synthetic triggered evidence only.

### 9.5 Heartbeat contract

- Heartbeat includes agent/software version, active bundle ID/digest, last
  successful control contact, pending/oldest-age/quarantine outbox aggregates,
  last successful sync, disk capacity, process health, accelerator state, and
  clock offset estimate.
- The default periodic cadence is approximately 60 seconds, and a material
  health change is published immediately. Cadence and stale/offline thresholds
  are configuration constants, not protocol assumptions; they may be tuned
  after live-camera measurement while preserving the five-minute visibility
  requirement.
- AWS IoT Device Shadow stores the latest reported snapshot, field timestamps,
  and version. Routine unchanged observations overwrite current state and are
  not copied into permanent history.
- PostgreSQL records meaningful health-state transitions, configuration
  rejection/recovery, and (from Phase 2) camera coverage gaps. It does not store
  an unbounded row for each normal heartbeat.
- Cloud derives current state from the latest trusted observation timestamp and
  contents; the agent does not choose its own UI status label.
- Repeated/out-of-order heartbeats are accepted idempotently but do not move the
  last-seen time backward.
- AWS IoT connect/disconnect lifecycle events may accelerate state detection but
  are advisory because they can be duplicated or delivered out of order; the
  latest reported snapshot and elapsed-time thresholds remain authoritative.
- Heartbeats never include RTSP URLs with credentials, secret values, frames, or
  continuous footage.

## 10. Security and privacy baseline

Security is part of every work package and a Phase 1 gate condition.

### 10.1 User authorization

- All UI/API access requires authentication.
- Minimum roles are Organization Administrator and Site Administrator for Phase
  1. Permissions are enforced server-side per action and resource scope.
- Tenant/facility ownership is included in database uniqueness constraints and
  object-storage path authorization where applicable.
- Administrative authorization failures do not reveal another tenant's data.

### 10.2 Agent trust

- Each installation generates or receives a unique device credential through
  the approved pairing design.
- Device credentials are individually revocable and rotatable.
- Requests are authenticated, replay-resistant within the defined window, and
  bound to the agent's facility scope.
- A revoked agent cannot obtain configuration, credentials, upload grants, or
  accepted heartbeats.

### 10.3 Secrets

- TLS protects all network transport.
- RTSP credentials are encrypted at rest in an approved secret-management
  system and protected locally using the selected OS/hardware facility.
- Plaintext exists only for the minimum time required to submit, deliver, store
  locally, and use the credential.
- No API returns stored plaintext to a browser.
- Automated redaction tests use canary secret values across every implemented
  output channel, including logs, error bodies, metrics, audit rows, database
  exports, and diagnostic archives.

### 10.4 Evidence and retention

- Continuous video upload is technically absent, not merely hidden in UI.
- Triggered evidence is stored in a private, versioned Amazon S3 Standard bucket
  for each environment in the selected AWS Region. All public access is blocked.
- Evidence is encrypted with a customer-managed KMS key per environment and S3
  Bucket Keys. Phase 1 does not create a bucket or KMS key for each customer.
- Agent upload and authenticated playback use short-lived, operation-specific
  presigned URLs and are audit logged; no durable public object URL exists.
- The cloud verifies the authorized opaque object key, size, media type, and
  checksum before committing the object version as verified in PostgreSQL.
- Phase 1 uses fixed defaults of 30 days for event clips and 12 months for event
  metadata. Customer-configurable overrides belong to Phase 7.
- Deletion uses explicit states, retry, and final confirmation across metadata
  and object storage. Lifecycle rules cover current versions, noncurrent
  versions, expired delete markers, and incomplete multipart uploads so S3
  Versioning cannot retain evidence past the intended deletion workflow.
- Training use remains disabled by default and requires explicit administrator
  opt-in; Phase 1 does not build a training pipeline.

### 10.5 Observability and safe errors

- Cloud application/Lambda logs use structured JSON in CloudWatch Logs with
  explicit retention: 14 days in development/test and 30 days in a future pilot
  environment. Indefinite default retention is prohibited.
- Edge logs use the same safe structured vocabulary and rotate at the earlier of
  14 days or 100 MB per installation. They are not continuously uploaded.
- A correlation ID follows requests and asynchronous operations where
  applicable but never replaces an event, evidence, outbox, or idempotency ID.
- Custom CloudWatch metrics use only low-cardinality dimensions. Customer,
  camera, request, event, evidence, and outbox IDs are prohibited dimensions;
  per-camera cost accounting uses bounded domain usage records instead.
- Actionable platform alarms notify the founder/developer by operational email
  and never use the customer SMS event path.
- User-facing errors expose only a stable safe code, bounded message, and
  correlation ID. Stack traces, SQL/AWS internals, secret references, tokens,
  credential-bearing URLs, and cross-tenant information are prohibited.
- Logs, metrics, errors, audits, diagnostics, exports, and test snapshots use
  allowlisted fields plus centralized redaction and canary-leak tests.
- Phase 1 does not add Sentry, Datadog, distributed tracing/X-Ray, a hosted
  OpenTelemetry collector, browser session replay, or continuous edge-log
  shipping. Correlation and structured-event boundaries preserve a later
  exporter path.

### 10.6 Required threat analysis

Before the gate, review at minimum:

- tenant ID substitution and insecure direct object references;
- pairing-code theft, reuse, brute force, and race conditions;
- stolen/revoked device credentials;
- replayed configuration, acknowledgement, heartbeat, and outbox requests;
- config downgrade and tampering;
- malicious filenames, object keys, MIME types, or oversized uploads;
- SQL/object authorization mismatch;
- SSRF through camera metadata or RTSP test endpoints—the latter are not enabled
  in Phase 1;
- credential leakage through all observability channels;
- clock skew and forged timestamps;
- local database corruption and disk exhaustion; and
- compromised agent attempting cross-facility access.

## 11. Work packages

### P1-00 — Architecture decisions and repository shape

**Goal:** Resolve choices that affect every later package before implementation
spreads them implicitly.

The authoritative confirmed decision inventory is maintained in
[`PHASE_01_DECISION_REGISTER.md`](../architecture/PHASE_01_DECISION_REGISTER.md).
Implementation summaries below repeat only constraints needed by later work
packages; they do not replace that register.

Create and approve ADRs for:

1. Cloud provider, initial region, and environment separation.
2. Cloud API/web framework and monorepo/module layout.
3. Managed user identity/authentication versus a justified alternative.
4. PostgreSQL, object storage, and secret-manager deployment choices.
5. Agent authentication, pairing, and credential-delivery mechanism.
6. Edge embedded database and migration mechanism.
7. Development-host runtime and portability boundaries: use the existing
   macOS/MPS machine for Phase 1 and the first one-camera development slice;
   define configuration and capability checks that permit a later Linux/CUDA
   host without changing domain, VPD, evidence, or edge/cloud contracts.
8. API style/versioning and generated or shared contract types.
9. Observability and error-reporting stack with explicit data-redaction rules.
10. Infrastructure-as-code, static hosting, CI identity, network egress,
    migration, promotion, rollback, and teardown policy.
11. Stable outbox, event/evidence delivery, acknowledgement, and notification
    retry-idempotency keys and conflict behavior.

Confirmed P1-001 database constraints:

- The cloud system of record is Aurora Serverless v2 with a supported
  PostgreSQL-compatible engine version, one writer, no read replicas, Aurora
  Standard storage, a minimum capacity of zero ACUs, and auto-pause enabled.
  Phase 1 must preserve auto-pause eligibility: application connection handling
  must not keep the database awake indefinitely, and cold-resume timeout/retry
  behavior must be tested. Cost and resume latency are reviewed again before the
  first pilot.
- The Python cloud API uses SQLAlchemy for database access and Alembic for the
  ordered, reviewed cloud schema-migration chain.
- The edge agent retains SQLite through Python's direct `sqlite3` interface and
  the existing explicit numbered migration approach. Phase 1 hardens and
  separates that migration registry, tests every supported upgrade path, and
  adds recovery around complex migrations instead of replacing the proven edge
  persistence layer with a cloud ORM.

Confirmed P1-001 object-storage constraints:

- Triggered evidence uses private Amazon S3 Standard storage in the selected
  AWS Region, with one bucket per environment rather than one bucket per
  customer. Continuous footage is never uploaded.
- All S3 public-access blocks are enabled. A customer-managed symmetric KMS key
  is used per environment with S3 Bucket Keys enabled; per-customer keys are
  deferred unless a later contractual or compliance requirement justifies them.
- S3 Versioning is enabled. Fixed lifecycle rules expire current and noncurrent
  evidence versions, remove expired delete markers, and abort incomplete
  multipart uploads so versioning cannot silently defeat retention.
- The agent uploads only through short-lived, operation-specific presigned URLs
  after cloud authorization. The cloud verifies the expected opaque object key,
  size, media type, and checksum before marking evidence verified. Authenticated
  UI playback also uses short-lived authorization; no durable public URL exists.
- Object keys use immutable internal UUIDs, never customer-controlled names or
  filenames. PostgreSQL stores the object key, S3 version ID, digest, size,
  media type, verification state, and lifecycle state.

Confirmed P1-001 deployment constraints:

- AWS CDK v2 in TypeScript defines the AWS infrastructure and synthesizes
  CloudFormation. GitHub Actions deploys through narrowly scoped OIDC roles;
  long-lived AWS access keys are not CI secrets.
- The static UI uses a dedicated private S3 origin behind CloudFront Origin
  Access Control. Artifacts are identified by Git commit SHA. Development may
  promote automatically after required checks; a future pilot requires manual
  approval.
- Alembic runs as an explicit serialized deployment job, not during API Lambda
  startup or as a CloudFormation custom resource. Migrations remain additive
  and backward-compatible; application artifacts can roll back against the
  forward-compatible schema, while schema/data failures are repaired forward.
- The initial dual-stack VPC has no NAT gateway. VPC-connected Lambdas use
  private Aurora access, outbound-only IPv6 for supported dual-stack endpoints,
  and a no-hourly-charge S3 gateway endpoint where appropriate. Add a paid
  interface endpoint only after deployed testing proves it necessary.
- CI/IaC policy rejects an unapproved NAT gateway or paid endpoint. Reconsider
  NAT when IPv4-only or static-egress requirements appear or when the count of
  paid endpoints approaches the NAT cost crossover. This remains a deployment
  change, not a change to portable application contracts.
- The founder-approved expected light-use development baseline is CAD
  15–35/month without relying on introductory credits, under the detailed
  assumptions in the P1-001 decision register. CAD 50/month is the target
  ceiling and CAD 75/month requires founder review. Any NAT gateway or paid
  interface endpoint requires founder approval and a refreshed estimate.

Each ADR states context, constraints, options, decision, security/cost/operations
impact, reversal cost, and validation plan. Provider selection is not a roadmap
decision; it becomes authorized only through these reviewed ADRs. Hardware
purchase and final pilot-server selection are explicitly deferred until live
one-camera measurements exist.

**Acceptance:** No unresolved decision would force incompatible schemas,
identity, trust, or deployment patterns in P1-01 through P1-11.

### P1-01 — Contract policy and trust-spine schemas

**Goal:** Define the common versioning rules and trust-spine messages needed to
build cloud and edge safely without specifying every later feature up front.

**Actions:**

- Expose the human control API under `/api/v1`, generate its TypeScript client
  from the approved FastAPI OpenAPI artifact, and fail CI on contract/client
  drift.
- Specify pairing/enrollment, authenticated agent request, replay protection,
  and structured-error schemas.
- Define required/optional fields, enum evolution, canonical serialization,
  timestamps/time zones, size limits, digests, and idempotency keys.
- Put a contract name and schema version in each agent/cloud envelope. Have the
  agent advertise supported schema versions and capabilities; publish only a
  compatible representation.
- Support the current and immediately previous approved agent contract. Do not
  remove previous support until affected pilot installations are manually
  upgraded and confirmed while Phase 1 lacks automatic updates.
- Permit only backward-compatible additions within one major version. Validate
  requests, configuration, and commands strictly; unsupported execution
  semantics reject visibly as `UNSUPPORTED_SCHEMA`,
  `UNSUPPORTED_CAPABILITY`/`UPGRADE_REQUIRED`, and preserve the prior active
  bundle.
- Generate or validate shared contract fixtures without coupling cloud internals
  to edge storage models.
- Maintain golden valid/invalid payloads and redact all fixture secrets.

P1-003 and P1-004 implement the common edge/cloud envelope, identity,
canonicalization, safe errors, trust catalogue, enrollment boundary,
compatibility negotiation, and replay classifiers. The human `/api/v1` OpenAPI
artifact is created when P1-009 first introduces the FastAPI surface; P1-036
generates its TypeScript client before UI consumption. This sequencing preserves
the approved API authority and drift gates without generating an empty client.

Configuration, acknowledgement, credential, event, evidence, upload-completion,
heartbeat, and health messages are added and fixture-tested in their consuming
Phase 1 work packages. Phase 1 must not guess Phase 2/3 payloads merely to make
an up-front catalogue appear complete.

**Acceptance:** Cloud and edge contract tests independently agree on the common
policy and trust-spine fixtures; current cloud accepts current and immediately
previous supported agent contracts; generated UI-client drift fails CI;
invalid/incompatible versions and capabilities reject with the same structured
reason and preserve the prior active bundle; and a feature contract can be added
without changing the shared envelope.

### P1-02 — Cloud domain schema and migrations

**Goal:** Establish tenant-scoped PostgreSQL records and safe evolution.

**Actions:**

- Model organizations, facilities, users/role assignments, site agents,
  installations, cameras, and shared audit/idempotency primitives first.
- Add credential, configuration, acknowledgement, processing-run, event,
  evidence, health, and deletion records through the work package that first
  consumes each concept.
- Enforce ownership, immutability, uniqueness, and idempotency invariants in
  database constraints as well as application code.
- Use forward migrations, transactional deployment where supported, and tested
  rollback/roll-forward procedures.
- Seed development/test tenants without real secrets or footage.

Create the tenant and identity foundation first. Feature-specific tables and
constraints may arrive in their owning work package through additive migrations;
do not prebuild speculative Phase 2/3 schema.

**Acceptance:** Fresh creation and upgrade from every supported prior schema
pass; cross-tenant foreign keys fail atomically; each feature migration adds its
own constraints before use; and no speculative Phase 2/3 table is introduced.

### P1-03 — Authentication, RBAC, and audit foundation

**Goal:** Ensure every control-plane operation has a verified actor and scope.

**Actions:**

- Integrate the approved authentication mechanism.
- Implement organization and site administrator permissions required by Phase 1.
- Centralize server-side authorization checks and tenant-scoped repository/query
  helpers.
- Record append-only audit events for login-sensitive administration, pairing,
  revocation, role changes, camera/credential changes, configuration publication,
  and evidence access.
- Prevent secrets and sensitive tokens from entering audit payloads.

**Acceptance:** Authorization matrix tests cover allowed, denied, cross-tenant,
revoked-user, and stale-session cases for every Phase 1 endpoint.

### P1-04 — Site-agent pairing and device identity

**Goal:** Pair one installed agent to one facility without inbound warehouse
network access.

**Actions:**

- Implement local key/identity bootstrap and protected storage.
- Implement single-use, expiring pairing challenge creation and consumption.
- Bind the installation to a facility and issue the approved device credential.
- Implement credential rotation, agent revocation, re-enrollment, and factory
  reset semantics without silently retaining old tenant access.
- Make all agent traffic originate outbound over TLS.

**Acceptance:** Automated tests cover normal pair, expiry, reuse, concurrent
consume, wrong facility, revoked agent, rotation, reinstall, and network
interruption between cloud commit and agent receipt.

### P1-05 — Immutable configuration publication

**Goal:** Deliver versioned configuration intent with exact edge status.

**Actions:**

- Define a canonical bundle containing schema metadata, scope, camera metadata,
  safe credential references, procedure/profile references or placeholders,
  pipeline compatibility, and content digest.
- Implement draft-to-publish authorization and immutability.
- Implement agent polling/download, validation, transactional local application,
  acknowledgement, structured rejection, and retained prior active bundle.
- Display published, delivered, applied, rejected, and stale state separately.
- Test rollback to a prior compatible bundle without rewriting history.

**Acceptance:** A paired agent applies a valid bundle exactly once; rejects a
tampered, wrong-scope, or incompatible bundle; survives a crash during apply;
and reports the exact active digest after restart.

### P1-06 — Cloud-managed RTSP credential lifecycle

**Goal:** Enter a camera secret in the cloud and deliver it only to its paired
site agent without exposing it elsewhere.

**Actions:**

- Build authenticated camera metadata and credential-entry API/UI.
- Store secret material in the approved secret manager and only a reference in
  ordinary domain records and bundles.
- Mask after submission; never implement password readback.
- Deliver the current secret version only to the authorized paired agent.
- Implement replacement, rotation metadata, revocation, local protected storage,
  and removal rules.
- Add structured redaction and canary-leak tests to all observability paths.
- Do not connect to the RTSP endpoint in this phase.

**Acceptance:** An authorized administrator can set and replace a canary
credential; only the correct agent can retrieve it; unauthorized users/agents
cannot distinguish or access it; and the canary appears nowhere in any
implemented log, error, metric, audit payload, database export, or diagnostic.

### P1-07 — Edge runtime separation and local durable store

**Goal:** Add production agent responsibilities without destabilizing the v1
execution core.

**Actions:**

- Separate supervisor/control concerns from the recorded-video execution adapter.
- Version and migrate the edge embedded store.
- Persist agent identity, active/previous bundle, config acknowledgement,
  processing-run identity, event/evidence manifest, outbox, health buffer, and
  retry state transactionally.
- Preserve existing v1 records through a documented migration/import strategy;
  do not destructively reinterpret tracker-based event IDs.
- Add bounded shutdown, restart recovery, single-instance protection, disk-space
  checks, and corruption diagnostics. P1-013/P1-014 provide shutdown and
  exclusive installation ownership; P1-016 adds the documented recovery and
  reserve diagnostics in
  [`PHASE_01_EDGE_RECOVERY.md`](../architecture/PHASE_01_EDGE_RECOVERY.md).

**Acceptance:** Restart at every transaction boundary preserves either the old
or new valid state, never a partially applied bundle or event without its
required outbox record.

### P1-08 — Idempotent event and evidence synchronization

**Goal:** Prove local finalized work reaches cloud storage once despite retries
and ambiguous network outcomes.

**Actions:**

- Create outbox rows in the same local transaction as sync-eligible records.
- Implement metadata registration, bounded evidence upload authorization,
  digest verification, completion, acknowledgement, retry/backoff, and
  quarantine.
- Use stable outbox, event, and evidence identities from the Phase 0/ADR
  decision.
- Keep local evidence until cloud verification and applicable retention policy.
- Reconcile local/cloud state after crash or timeout without blind re-upload.
- Use recorded v1 evidence and synthetic fixtures, never continuous video.

**Acceptance:** Repeated delivery of the same stable operation at every
network/database/object-store boundary converges on one cloud event and one
verified evidence object while exposing permanent failures.

### P1-09 — Heartbeat and health projection

**Goal:** Make platform status visible without alert fatigue.

**Actions:**

- Publish bounded periodic heartbeats with the fields in Section 9.5.
- Keep the latest reported snapshot in AWS IoT Device Shadow, derive current
  state server-side, and persist only meaningful transitions in PostgreSQL.
- Verify routine unchanged observations do not create an unbounded relational
  heartbeat history.
- Display agent identity, pairing, last seen, software/config version, storage,
  accelerator, clock offset, and outbox backlog in the admin UI.
- Distinguish never connected, stale, offline, degraded, revoked, and config
  rejected states.
- Confirm no health state invokes an SMS path.

**Acceptance:** Simulated clock skew, out-of-order heartbeat, missed heartbeat,
large backlog, low disk, missing accelerator, rejected config, and revoked agent
produce the documented UI state and no notification action. One-minute routine
healthy observations update current state without accumulating PostgreSQL rows;
material transitions are durably recorded once.

### P1-10 — Minimal administration UI

**Goal:** Operate the Phase 1 foundation without direct database edits or
developer-only scripts.

Minimum flows:

1. Sign in and select the authorized organization.
2. Create/view a facility.
3. Generate a site-agent enrollment challenge and view pairing state.
4. Register camera metadata without opening the stream.
5. Enter/replace/mask an RTSP credential.
6. Publish a non-live configuration bundle.
7. View bundle delivery/application/rejection status.
8. View agent health and audit history permitted to the role.
9. Revoke an agent or camera credential with explicit confirmation.

The internal creation of the first organization and its initial Organization
Administrator is not a customer administration UI flow. It is the controlled,
audited P1-036a onboarding operation required by FR-001 and HD-004a. Once that
initial authority exists, the ordinary P1-036 UI creates and administers
facilities without database edits or developer-only scripts.

Zone drawing, setup snapshots, procedure configuration, event review, reports,
and SMS settings are Phase 2/3 work.

**Acceptance:** A test user completes every minimum flow through the UI, and
server-side authorization tests prove the UI cannot bypass tenant boundaries.

### P1-11 — Development-host portability foundation

**Goal:** Keep the edge foundation reproducible on the existing macOS/MPS
development host while preserving a low-friction path to a future Linux/CUDA
pilot server.

**Actions:**

- Package and document one reproducible Phase 1 development-host runtime without
  source edits or machine-specific paths in core logic.
- Keep video source, inference runtime/device, operational store, cloud client,
  object storage, and secret storage behind the narrow boundaries defined in the
  approved ADRs.
- Select the accelerator through validated configuration and explicit capability
  detection. Phase 1 remains MPS-only in operation and never silently falls back.
- Define secure local paths, single-instance behavior, disk reserve, bounded
  logs, runtime version, and secret-safe diagnostics needed by the current host.
- Record the Linux/CUDA qualification checklist and deferred measurements without
  claiming support or purchasing hardware.
- Preserve manual, reproducible install/update procedures for development; do
  not build authenticated OTA, automatic rollback, or backup/restore automation.

**Acceptance:** A clean checkout on the existing supported development host can
be installed, paired, started, restarted, diagnosed, and revoked through
documented commands; platform-specific code does not enter domain, VPD,
evidence, or edge/cloud contracts; and all deferred production-host work has a
current Roadmap owner across Phases 6–9.

### P1-12 — Security, failure, and foundation gate verification

**Goal:** Verify the full Phase 1 outcome before Phase 2 introduces live video.

Run:

- unit tests for cloud and edge modules;
- schema and migration tests;
- generated/golden contract tests;
- authorization and cross-tenant isolation tests;
- pairing/revocation/rotation tests;
- config tamper, incompatibility, crash, and rollback tests;
- credential canary-leak tests;
- outbox network/database/object-store fault injection;
- agent restart and disk-pressure tests;
- health-state projection tests;
- proportionate dependency and secret scans selected in the approved security ADR;
- the complete Phase 0 v1 regression matrix; and
- one foundation end-to-end scenario on the existing supported development host.

On the current macOS development repository, apply the documented `chflags
nohidden` repair before invoking repository Python tests or scripts. CI and any
future Linux/CUDA environment must instead use reproducible installs that do not
depend on this macOS filesystem workaround.

**Acceptance:** The scenario in Section 15 succeeds and no open critical/high
security or data-integrity finding remains.

## 12. Required failure behaviour

| Failure | Required result |
|---|---|
| Cloud unavailable | Agent retains local state/outbox, backs off, reports locally, and resumes without losing finalized work |
| Agent loses response after cloud commit | Retry with same key returns the existing result; no duplicate row/object |
| Wrong-tenant or revoked agent request | Denied and audited without leaking target existence or data |
| Pairing challenge expired/reused | Denied; challenge cannot be revived |
| Bundle tampered or wrong scope | Rejected; prior active bundle remains active |
| Bundle incompatible with agent | Rejected with safe structured reason; no partial application |
| Crash during bundle apply | Restart resolves to complete old or complete new state |
| Secret manager unavailable | No plaintext fallback; operation fails safely and is visible |
| Credential delivery interrupted | Retry authorized for the same agent/version; no secret in error output |
| Evidence upload interrupted | Resume/retry under bounded authorization; verify digest before availability |
| Idempotency key reused with different digest | Integrity error and quarantine/audit; never overwrite |
| Edge disk low/full | Health degrades, new writes fail explicitly, retained records are not silently discarded |
| Edge DB corrupt | Monitoring/control start is blocked or degraded explicitly; diagnostic/recovery procedure applies |
| Clock skew excessive | Health degrades; cloud reception time is retained; security window follows approved policy |
| Accelerator missing | Explicit degraded/unavailable state; no silent CPU execution |

## 13. Testing strategy

### 13.1 Test layers

1. **Pure unit tests:** identity, authorization policy, state machines, canonical
   digest, retry classification, redaction, and health projection.
2. **Storage tests:** edge migrations/transactions, PostgreSQL constraints and
   migrations, object manifest lifecycle, retention/deletion.
3. **Contract tests:** independent edge/cloud use of shared golden payloads and
   compatibility ranges.
4. **Integration tests:** auth, pairing, secret manager, PostgreSQL, object
   storage, and agent control loop in isolated test environments.
5. **Fault-injection tests:** timeout/crash before and after every durable commit
   boundary.
6. **Security tests:** tenant isolation, replay, credential leakage, upload
   constraints, revocation, dependency/secret scanning.
7. **Regression tests:** all Phase 0 unit and real-model checks.
8. **Foundation end-to-end:** one paired agent on the existing supported
   development host and one isolated cloud test environment.

### 13.2 Test-data rules

- Never use a customer's real RTSP credential or footage in automated tests.
- Canary credentials must be obviously synthetic and unique enough for leakage
  scans.
- Evidence fixtures must be approved repository samples or generated synthetic
  artifacts.
- Tests isolate tenants, databases, buckets/prefixes, and agent identities.
- Cleanup is scoped to resources created by that test run and must never use a
  broad or unresolved destructive target.

## 14. Migration and compatibility

- Preserve the Phase 0 baseline and its local SQLite data model as an input,
  not as the final cloud schema.
- Introduce explicit adapters between v1 records and Phase 1 contract records.
- Never overwrite old evidence or reinterpret a tracker-based v1 event ID as a
  stable semantic ID without a recorded mapping.
- Assign schema versions to edge records, cloud records, and wire contracts.
- Support rolling compatibility between at least the currently deployed agent
  and the next approved cloud contract during update tests.
- A migration failure leaves the previous edge database and active bundle
  recoverable.
- Destructive migration or deletion of existing v1 data requires separate
  approval and backup verification.

## 15. Foundation end-to-end acceptance scenario

The Phase 1 gate demonstration must complete this sequence:

1. Create an authenticated test organization, facility, and authorized site
   administrator.
2. Install an unpaired agent on the existing supported development host.
3. Generate and consume a one-time facility pairing challenge.
4. Register camera metadata through the UI.
5. Enter a synthetic RTSP credential through the UI and confirm it is masked.
6. Deliver the credential only to the paired agent without opening the stream.
7. Publish a valid configuration bundle and observe the exact digest become
   `APPLIED` after agent validation.
8. Publish an invalid/incompatible bundle and observe `REJECTED` while the prior
   bundle remains active.
9. Run the recorded-video v1 adapter to create a fixture event/evidence/outbox
   record.
10. Interrupt cloud connectivity during synchronization, restore it, and verify
    one cloud event and one digest-verified evidence object.
11. Repeat the same event/evidence outbox delivery after an ambiguous timeout
    and confirm one cloud event, one verified object, and the original
    acknowledgement.
12. Stop heartbeats and verify the UI becomes stale/offline without SMS.
13. Rotate the agent credential and camera credential successfully.
14. Revoke the agent and verify config, secret, upload, and heartbeat access are
    denied.
15. Search every implemented output channel—including logs, errors, metrics,
    audit records, diagnostics, and ordinary database exports—for the canary
    secret and find no occurrence.

## 16. Requirement traceability

| Area | Primary specification references |
|---|---|
| Facility/camera metadata and credentials | FR-001–FR-005, FR-008, FR-003a |
| Immutable versions and traceability | FR-033–FR-034, FR-059, FR-074–FR-080 |
| Administration and audit | FR-105–FR-109, NFR-019–NFR-026 |
| Health and recovery | FR-085a, NFR-011–NFR-014 |
| Security and retention | NFR-023–NFR-031a |
| Edge/cloud deployment | NFR-040–NFR-043 |
| Runtime portability foundation | NFR-040–NFR-043, NFR-048 |
| Compatibility | NFR-032–NFR-036 |

Automated agent/model update, rollback, backup/restore, and production-server
qualification requirements in NFR-049–NFR-054 are divided across Roadmap
Phases 7–9; multi-site fleet rollout hardening remains Phase 12.

Requirements whose user-facing workflow belongs to Phase 2 or later phases remain
partially satisfied; Phase 1 must not report them complete merely because their
schema exists.

## 17. Execution order

```text
Phase 0 approved
   ↓
P1-00 ADRs and P1-01 contracts
   ↓
P1-02 domain schema + P1-03 auth/RBAC/audit
   ↓
P1-04 pairing
   ├──→ P1-05 configuration
   ├──→ P1-06 credential lifecycle
   └──→ P1-09 health
             ↓
P1-07 edge runtime/store → P1-08 outbox synchronization
             ↓
P1-10 admin UI + P1-11 development-host portability
             ↓
P1-12 gate verification
```

Parallel work is allowed only after contracts and ownership constraints are
fixed. No UI mock should become the authorization contract, and no edge payload
should become canonical merely because one implementation emitted it first.

## 18. Decision and approval points

Phase 1 intentionally requires user review at these points:

1. ADR set and estimated recurring/operational cost before implementation.
2. Runtime abstraction boundaries and the explicit decision to defer pilot-server
   selection/purchase until measured live-camera evidence exists.
3. User authentication approach and administrator onboarding experience.
4. Agent pairing/revocation experience and warehouse IT requirements.
5. Credential offline-storage/rotation policy.
6. Exact retry keys and conflict behavior for event/evidence synchronization
   and acknowledgements, plus the future notification identity boundary without
   implementing notification delivery in Phase 1.
7. Data retention defaults and test-environment region.
8. Phase 1 gate result before the Phase 2 one-camera live slice.

P1-001 and its approved decision register satisfy points 1–7. Point 8 remains a
later founder review at the Phase 1 gate. A later implementation finding that
invalidates an approved assumption must amend the applicable decision rather
than silently changing it in code.

## 19. Definition of done

Phase 1 is complete only when:

- all required ADRs and contract schemas are approved and committed;
- PostgreSQL, object storage, secret management, authentication, and tenant
  authorization operate in an isolated production-like environment;
- one site-agent installation on the existing supported development host can
  pair, rotate credentials, revoke, restart, and diagnose through documented
  procedures;
- RTSP credentials entered through the cloud UI are masked, protected, scoped,
  audited, delivered only to the correct agent, and absent from every tested
  observability/export path;
- immutable configuration delivery, validation, application, rejection,
  acknowledgement, and rollback pass fault tests;
- edge event/evidence/outbox creation is transactional and cloud synchronization
  is idempotent under retry, timeout, restart, and duplicate delivery;
- health status is accurate and visible without SMS;
- continuous video upload is absent by design and test;
- Phase 0 regressions still pass;
- the complete Section 15 scenario passes on the existing supported development
  host;
- no open critical/high security or data-integrity finding remains; and
- the Phase 1 closeout report is reviewed before Phase 2 begins.
