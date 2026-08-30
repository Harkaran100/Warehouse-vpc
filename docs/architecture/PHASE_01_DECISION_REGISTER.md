# Phase 1 Architecture Decision Register

**Ticket:** P1-001 — Decide and document the Phase 1 architecture
**Version:** 0.5
**Date:** 2026-08-13
**Status:** Approved — P1-001 complete
**Parent plan:** [`../build/PHASE_01_PLATFORM_FOUNDATION.md`](../build/PHASE_01_PLATFORM_FOUNDATION.md)
**Execution backlog:** [`../build/PHASE_01_EXECUTION_TICKETS.md`](../build/PHASE_01_EXECUTION_TICKETS.md)
**Required identity contract:** [`IDENTITY_AND_DELIVERY_RETRY.md`](IDENTITY_AND_DELIVERY_RETRY.md)

## 1. Purpose and authority

This register is the authoritative record of founder-approved P1-001 business,
operating, provider, and framework choices. It prevents later tickets from
silently selecting incompatible identity, trust, persistence, storage, or
deployment foundations.

The founding product documents remain higher authority for product scope and
semantics. A confirmed decision here is binding for Phase 1 unless an amended
ADR records the reason, migration impact, cost, and founder approval. This
register does not authorize Phase 2 live RTSP processing or current Roadmap
Phases 6–10 portability, qualification, procurement, or pilot work.

All P1-001 decisions are resolved. The final cross-document consistency and
cost review passed, and the founder approved this register for the P1-001
ticket commit.

## 2. Confirmed founder-level decisions

### HD-001 — AWS is the initial cloud provider

**Decision:** Use Amazon Web Services for the Phase 1 control plane. Prefer
AWS-native managed services where they reduce integration and operational work,
but keep domain, VPD, evidence, and edge/cloud contracts independent of AWS SDK
types.

**Alternatives considered:** Begin cloud-neutral across multiple providers, or
start on another provider. Both add work before customer evidence demonstrates
a need.

**Impact:** Phase 1 may use Cognito, IoT Core, Secrets Manager, Aurora, S3,
Lambda, API Gateway, and KMS. Provider-specific code stays behind narrow auth,
transport, persistence, object-storage, and secret-store interfaces.

**Reversal:** Moderate. Infrastructure and adapters change; canonical domain and
wire contracts must not.

**Validation:** An isolated AWS test environment passes tenant, trust, secret,
storage, retry, and teardown tests without placing AWS objects in core VPD
models.

### HD-002 — Start in US East (N. Virginia), with region portability

**Decision:** Use `us-east-1` initially. The region does not restrict which US
or Canadian companies can use the product; it determines where the initial
cloud data and services reside. Region names and ARNs must come from deployment
configuration, never domain records or core logic.

**Alternatives considered:** `ca-central-1` for Canadian residency, or active
multi-region deployment. Neither is justified before a pilot supplies a
residency or availability requirement.

**Impact:** Before accepting a customer commitment that requires Canadian data
residency, legal review, or contractual locality, reassess `ca-central-1` and
record the migration/placement decision. Phase 1 does not claim multi-region
availability.

**Reversal:** Low to moderate if infrastructure is reproducible and object,
secret, identity, and database resources do not embed the region into public
contracts.

**Validation:** Deploy the same isolated stack configuration with region as an
input; scan persisted payloads and generated clients for hard-coded
`us-east-1` identifiers.

### HD-003 — Use a lean shared environment and explicit cost gates

**Decision:** Build the smallest secure environment needed to prove Phase 1.
Provision one shared non-production platform for development/integration and
ephemeral isolated test resources where practical. Do not run an always-on
staging fleet or duplicate the whole stack for each customer. A separate pilot
environment is created only when pilot data is ready to enter the platform.

The founder-approved target is no more than **CAD 50/month** for the idle or
light-use baseline. A projected or actual baseline above **CAD 75/month**
requires review before expansion. These are review gates, not runtime shutdown
limits and not promises of per-customer cost. Variable evidence storage,
internet egress, SMS, and customer workload are measured separately.

**Alternatives considered:** Full dev/staging/production environments from day
one, or dedicated infrastructure per customer. Both spend money without
improving the Phase 1 gate.

**Impact:** Some charges remain without customers, including retained storage,
KMS keys, secrets, logs, and any database time that does not auto-pause. Tenants
share the service while application and storage policy enforce isolation.

**Reversal:** Low. Add environments or dedicated tenant resources when risk,
scale, or a contract justifies them.

**Validation:** Enable AWS budget alerts; tag resources by environment and
owner; publish a pre-commit estimate and compare actual spend before the first
pilot.

### HD-004 — Human accounts are invite-only

**Decision:** Disable public self-registration. An authorized administrator
invites or creates every Phase 1 user and assigns their organization membership
and role through the application.

**Alternatives considered:** Public self-service signup. It adds abuse,
organization-claim, and onboarding complexity before there is a self-serve
sales motion.

**Impact:** Cognito proves identity, while the application controls invitations,
organization membership, roles, activation, and revocation in PostgreSQL.

**Reversal:** Low. Public signup can be introduced later behind explicit
organization-claim and abuse controls.

**Validation:** Public signup APIs are unavailable; expired/reused invitations,
wrong-organization claims, revoked users, and concurrent acceptance are tested.

### HD-004a — First organizations use controlled internal provisioning

**Decision:** The first organization and its first Organization Administrator
are created by a controlled internal onboarding operation. A customer-facing
user never creates an arbitrary organization, and an administrator of one
organization never gains authority to create another. Once provisioned, the
first Organization Administrator signs in through the ordinary application and
creates facilities, invites users, and administers that organization.

**Alternatives considered:** Public organization creation conflicts with the
approved invite-only model. Allowing any existing Organization Administrator to
create a new organization would cross the tenant boundary. A global platform
administrator role would add a new broad authority model before pilot evidence
requires it.

**Impact:** Cognito remains an invite-only identity provider and PostgreSQL
remains the source of tenant authority. The onboarding operation is internal,
auditable, and separate from customer administration UI. It must create the
organization, map the initial Cognito identity, activate its membership, and
grant exactly the initial Organization Administrator role through durable
operation state and safe provider/database recovery; direct database edits are
not an onboarding mechanism.

**Reversal:** Moderate. Self-service tenant creation or a platform role requires
an explicit future abuse, organization-claim, authorization, and audit design.

**Validation:** P1-036a proves that one controlled request creates exactly one
organization/initial administrator relationship, retries converge safely, and
ordinary users or tenant administrators cannot invoke it. P1-036 proves the
provisioned administrator can then create a facility through the normal UI.

### HD-005 — Password authentication for the first pilot; MFA follows

**Decision:** The initial invited-user flow uses Cognito password
authentication. Mandatory MFA is deferred until after the first pilot rather
than included in Phase 1.

**Alternatives considered:** Require MFA immediately, or use passwordless login.
MFA is stronger and remains the intended next authentication hardening step, but
the founder accepted password-only pilot access to minimize initial onboarding
work.

**Impact and accepted risk:** Compensating controls include strong password
policy, verified invitations, rate/abuse protections, short and revocable
sessions, server-side authorization, and authentication audit events. This
decision does not allow shared accounts or weaken agent authentication.

**Reversal:** Low because Cognito supports adding MFA without replacing internal
user IDs, memberships, or roles.

**Validation:** Password reset, session expiry, user disable/revocation, brute
force controls, and audit coverage pass before pilot access. Add mandatory MFA
as a post-first-pilot security gate before broader commercial rollout.

### HD-006 — Pairing requires explicit administrator confirmation

**Decision:** Use confirmed pairing. An administrator creates a short-lived,
single-use enrollment challenge. The unpaired installation presents the
challenge and its pending identity; an authorized administrator explicitly
confirms the facility/installation binding before durable device credentials are
issued.

**Alternatives considered:** Complete enrollment immediately when a code is
submitted. That has less UI friction but gives a stolen or misdirected code too
much authority.

**Impact:** Pairing remains outbound-only and distinguishes the durable logical
site agent from a particular installation. Reinstall, revocation, certificate
rotation, expiration, reuse, races, and interruption between cloud commit and
agent receipt require explicit behavior.

**P1-019 implementation policy:** Challenges and pending confirmations each
last 15 minutes. Five invalid CSR submissions lock only that challenge; locked,
expired, and consumed challenges are never reopened. An authorized
administrator creates a fresh challenge when another attempt is warranted.
There is no permanent account, facility, or installation ban and no developer
unlock path. The cloud derives facility authority from the stored challenge;
the unpaired installation supplies neither tenant scope nor camera authority.

**Reversal:** Low at the workflow layer; weakening the confirmation requirement
would require a security ADR.

**Validation:** Tests cover expiration, reuse, concurrent consume, wrong
facility, wrong installation, rejected confirmation, restart, rotation,
revocation, and ambiguous network outcomes.

### HD-007 — Retain RTSP credentials securely on the site agent

**Decision:** Credentials are entered and replaced only through the authenticated
cloud UI, stored in AWS Secrets Manager, and delivered only to the confirmed,
paired installation. The current macOS agent retains the received credential in
macOS Keychain so restart and cloud outage do not prevent local monitoring.

**Alternatives considered:** Keep credentials only in memory and require the
cloud after every restart. That reduces local persistence but makes monitoring
availability depend on cloud connectivity.

**Impact:** Plaintext RTSP secrets never enter SQLite, configuration bundles,
logs, metrics, audit payloads, diagnostics, support exports, or UI readback.
Rotation/revocation replaces or removes the local item. A `LocalSecretStore`
boundary must support a future Linux secure-storage implementation without
changing camera or configuration contracts.

**Reversal:** Moderate operationally because an in-memory-only policy would
change offline/restart behavior, but the secret-store interface contains the
code change.

**Validation:** Restart/offline retrieval, wrong-installation denial,
replacement, revocation/removal, filesystem inspection, and canary-secret scans
pass on the current supported host.

### HD-008 — One-camera development host before production hardware

**Decision:** Use the existing Apple Silicon macOS/MPS machine for Phase 1 and
the first one-camera Phase 2 live slice. Phase 1 does not open RTSP streams.
Do not purchase or select the production pilot server until live one-camera
decode, inference, encoding, latency, memory, thermal, and storage measurements
exist.

**Alternatives considered:** Buy a roughly CAD 5,000 GPU server now, or design
for six cameras before measuring one. Neither provides sufficient current value.

**Impact:** Phase 1 keeps video source, inference runtime/device, persistence,
cloud transport, object storage, and local secret storage behind narrow
boundaries. MPS remains explicitly required on the current path; no silent CPU
fallback is enabled. Current Roadmap Phase 6 owns portability, Phase 8 owns
temporary-hardware/multi-camera qualification, and Phase 9 owns permanent
procurement.

**Reversal:** Expected and low if the boundaries hold: switching to a measured
Linux/CUDA server changes deployment adapters and configuration, not VPD,
evidence, domain, or synchronization contracts.

**Validation:** Reproducible macOS packaging and capability checks pass in Phase
1; the carried fixed-camera measurement is now a Phase 8 gate, with portability
in Phase 6 and permanent hardware selection/procurement in Phase 9.

## 3. Confirmed technical decisions

### TD-001 — Python modular API and statically exported TypeScript UI

**Decision:** Build the cloud control plane as a Python modular monolith using
FastAPI and Pydantic. Build the web application using Next.js and TypeScript as
a static export. FastAPI's OpenAPI document is the canonical HTTP API
description and generates the typed TypeScript client; the UI must not maintain
a hand-written duplicate wire schema.

**Alternatives considered:** A TypeScript backend, Django, or a runtime Next.js
backend. They either split the existing Python domain expertise, add framework
weight, or duplicate API ownership without a Phase 1 need.

**Impact:** Static export means Phase 1 UI behavior cannot depend on Next.js
server actions, runtime route handlers, or another Node server. Server-side
authorization remains in FastAPI regardless of what the UI displays.

**Reversal:** Moderate for frameworks, low for hosting. OpenAPI and domain
boundaries reduce client migration cost.

**Validation:** OpenAPI generation is deterministic; generated-client drift
fails CI; the static build contains no server-runtime dependency; all protected
operations fail correctly when called outside the UI.

### TD-002 — API Gateway and Lambda for the initial cloud API

**Decision:** Expose the FastAPI modular monolith through Amazon API Gateway and
AWS Lambda proxy integration. Keep HTTP/framework and deployment adapters thin
so the same application can move to a container service if measured traffic,
long-running work, or connection behavior later justifies it.

**Alternatives considered:** Always-on ECS/EC2 containers or Kubernetes. They
add baseline cost and operations before a customer workload exists.

**Impact:** Lambda handlers remain stateless. Long video upload does not pass
through Lambda. Database connection handling must tolerate frozen/reused
execution environments without leaving Aurora permanently awake. TD-012 fixes
the IaC, static-site hosting, networking, and deployment-promotion approach.

**Reversal:** Low to moderate because FastAPI and repository/service boundaries
remain independent of the Lambda event envelope.

**Validation:** Cold/warm requests, authorization context, timeouts, concurrency,
payload limits, database cold resume, and a container-adapter smoke test or
equivalent portability check are covered before pilot scale.

### TD-003 — Cognito authenticates humans; PostgreSQL authorizes them

**Decision:** Use an Amazon Cognito user pool as the human identity provider.
Cognito owns password authentication, account status, and identity tokens. The
application PostgreSQL database is the source of truth for organizations,
memberships, roles, invitations, and authorization.

Map the Cognito issuer and immutable subject to a stable opaque internal
`user_id`. Never use email address, display name, or a Cognito group as the durable
application identity or sole tenant-authorization decision.

**Alternatives considered:** Auth0. Auth0 has strong B2B SaaS features, but
Cognito integrates more directly with the selected AWS stack and initial cost
posture. A custom password system is rejected.

**Impact:** Two stores have distinct authority rather than competing authority:
Cognito answers “who authenticated?” and PostgreSQL answers “what may this user
do in this organization?” Every API enforces the latter server-side.

**Reversal:** Manageable. A future Auth0 or enterprise OIDC migration maps the
new issuer/subject to the same internal UUIDs; domain ownership and audit history
remain unchanged.

**Validation:** Token issuer/audience/signature/expiry checks, invite-only
creation, disabled-user behavior, cross-tenant denial, role changes, stale
sessions, and identity-provider remapping fixtures pass.

### TD-004 — AWS IoT Core and one X.509 identity per installation

**Decision:** Use AWS IoT Core for the outbound agent control/health transport.
Every `agent_installation_id` receives its own X.509 client certificate only
after confirmed pairing. Certificates and policies are least-privilege scoped,
rotatable, and independently revocable; installations never share one fleet
credential.

**Alternatives considered:** Custom WebSockets, long polling, or shared API
keys. They require more connection/fleet machinery or weaken installation-level
revocation.

**Impact:** The current macOS private key/certificate use Keychain-backed local
secret storage. MQTT topics and policies use opaque installation/facility scope.
IoT messages and shadows never carry RTSP secrets, continuous video, or general
tenant authorization state. Large data transfer uses bounded HTTPS operations,
not MQTT payloads.

**Reversal:** Moderate. The cloud-transport interface and versioned wire
contracts must allow replacement without changing supervisor/domain logic.

**Validation:** Mutual TLS, topic isolation, wrong-tenant publish/subscribe,
revocation, rotation, reconnect, duplicate/out-of-order delivery, and key-leak
scans pass.

**P2-028 AWS composition correction (2026-08-27):** An AWS IoT-generated
certificate is valid at AWS IoT services but does not expose a reusable issuing
chain for API Gateway's independent native mTLS truststore. The installation
certificate therefore authenticates the agent to the AWS IoT credential
provider, which returns a 15-minute IAM session. That session can invoke only
the two HTTPS credential operations whose resource path contains its immutable
`credentials-iot:AwsCertificateId`. API Gateway verifies SigV4; the application
then maps that same certificate ID through the existing paired/active
certificate, scope, freshness, replay, rotation, and revocation gate. This
retains one X.509 identity per installation, outbound-only control, and the
prohibition on MQTT secrets without introducing a second CA or a permanent AWS
key on the agent.

### TD-005 — AWS Secrets Manager holds cloud RTSP secrets

**Decision:** Store each current RTSP credential/version in AWS Secrets Manager.
PostgreSQL and immutable configuration bundles store only an opaque
`credential_id`, safe metadata, and version references. The UI never reads an
existing secret back.

**Alternatives considered:** Encrypted columns in PostgreSQL or configuration
payloads. Both expand plaintext exposure and application key-management scope.

**Impact:** Only authorized cloud roles and the intended paired installation's
delivery path may retrieve a secret. Camera credentials are generally rotated by
administrator replacement unless a future camera integration can safely support
automatic rotation; choosing Secrets Manager does not claim that cameras expose
a rotation API.

**Reversal:** Low through the cloud `SecretStore` and edge `LocalSecretStore`
interfaces.

**Validation:** Create, replace, revoke, deliver, and remove a canary credential;
prove it is absent from ordinary database exports and every log/error/metric/
audit/diagnostic path.

### TD-006 — Device Shadow stores current health; PostgreSQL stores transitions

**Decision:** The agent publishes a compact, versioned health observation on an
approximately 60-second configurable cadence and immediately on material
change. AWS IoT Device Shadow stores the latest reported snapshot, per-field
timestamps, and version. The cloud derives the customer-visible health state;
the agent does not label itself `HEALTHY` or `OFFLINE`.

Persist only meaningful health transitions, configuration rejection/recovery,
and Phase 2 camera coverage gaps in PostgreSQL. Do not store every routine
heartbeat in PostgreSQL and do not add DynamoDB. IoT connect/disconnect lifecycle
events are advisory acceleration because delivery may be duplicated or out of
order; snapshot age and server thresholds remain authoritative.

**Alternatives considered:** One PostgreSQL row per heartbeat, five-minute-only
heartbeats, or DynamoDB telemetry history. They either grow needless history,
delay visibility, or add a second database without a Phase 1 query need.

**Impact:** Missing heartbeats appear in the UI and never send SMS. Thresholds
remain configurable while preserving the requirement to expose disconnection
within five minutes.

**Reversal:** Low. Historical telemetry can be introduced later for a proven
operational question without changing the versioned health observation.

**Validation:** Late observations never move last-seen backward; routine healthy
updates do not grow relational history; material transitions persist exactly
once; stale/offline projection and no-SMS behavior pass.

### TD-007 — Aurora PostgreSQL with SQLAlchemy and Alembic

**Decision:** Use Aurora Serverless v2 with a supported PostgreSQL-compatible
engine, Aurora Standard storage, one writer, no readers, minimum capacity zero,
and auto-pause. PostgreSQL is the cloud system of record. Do not add DynamoDB.

Use SQLAlchemy for cloud database access and Alembic as the single ordered,
reviewed cloud migration chain.

**Alternatives considered:** Provisioned PostgreSQL, continuously active minimum
Aurora capacity, DynamoDB, or raw SQL plus custom cloud migrations. They add
idle cost, an unnecessary database model, or avoid useful migration tooling for
the growing relational cloud domain.

**Impact:** Auto-pause lowers compute charges during inactivity but storage and
other resources still cost money. Open client connections prevent pause; an RDS
Proxy is therefore not part of the zero-ACU Phase 1 design. SQLAlchemy pooling,
timeouts, retries, and Lambda lifecycle handling must preserve pause eligibility.
Typical resume latency and the deeper sleep case require explicit client
timeouts and user-safe retry behavior.

**Reversal:** Moderate for the database service; lower for the access layer
because repositories isolate persistence. Standard PostgreSQL semantics and
Alembic migrations reduce migration cost.

**Validation:** Fresh and upgrade migrations, tenant constraints, cold resume,
ambiguous commit, concurrent requests, connection cleanup, auto-pause
observation, and actual monthly cost are tested before the pilot.

### TD-008 — Direct SQLite and explicit migrations on the edge

**Decision:** Retain SQLite through Python's direct `sqlite3` interface for the
edge operational store. Keep and harden the existing explicit numbered,
transactional migration system rather than introducing SQLAlchemy/Alembic into
the agent.

**Alternatives considered:** SQLAlchemy/Alembic on the edge or a local database
service. They rewrite proven Phase 0 persistence, add dependencies, and do not
remove SQLite-specific migration constraints.

**Impact:** Extract one ordered migration registry; require exact one-version
steps; test fresh creation and every supported upgrade; refuse newer schemas;
retain foreign-key/integrity checks; and add recoverable backup/swap behavior for
complex migrations. Use controlled writers, bounded transactions, busy timeout,
and WAL only after workload tests justify/configure them safely.

**Reversal:** Moderate if measured concurrent writes outgrow SQLite. The edge
persistence interface and cloud contracts must prevent that change from
affecting VPD or evidence semantics.

**Validation:** Fresh, upgrade, failure rollback, corruption, newer-schema
refusal, restart, and concurrent operational-store tests leave a complete old or
complete new recoverable state.

### TD-009 — Private, versioned S3 evidence storage

**Decision:** Use one private Amazon S3 Standard evidence bucket per environment
in the selected region, not one bucket per customer. Enable all public-access
blocks and S3 Versioning. Encrypt with one customer-managed symmetric KMS key
per environment and enable S3 Bucket Keys. Per-customer buckets/keys are deferred
unless a contract or compliance requirement justifies them.

The edge obtains a short-lived, operation-specific presigned upload only after
authorization. Authenticated playback also uses short-lived access. Object keys
contain immutable internal UUIDs, never customer-controlled names or filenames.
The cloud verifies key, scope, media type, byte size, and checksum before
PostgreSQL marks the exact S3 version verified.

**Alternatives considered:** Default SSE-S3 without versioning, third-party
object storage, per-customer buckets/keys, or clips in PostgreSQL. The approved
choice provides stronger key policy, recovery, and AWS integration for modest
initial cost without multiplying resources per tenant.

**Impact:** S3 Standard matches clips likely reviewed and deleted within 30
days; Intelligent-Tiering has little opportunity to tier them first. Lifecycle
rules expire current and noncurrent versions, remove expired delete markers,
and abort incomplete multipart uploads. Event-clip retention is fixed at 30
days and event metadata at 12 months in Phase 1. Continuous footage is rejected.

**Reversal:** Low behind the object-store interface. Object identities and
digests are provider-neutral; migrating stored bytes would be an operational
job.

**Validation:** Public/cross-tenant access, wrong-scope/expired presigns,
overwrite/conflicting digest, interrupted upload, checksum/size/type mismatch,
version recovery, and lifecycle deletion of all versions are tested. The edge
retains local evidence until cloud verification and durable acknowledgement.

### TD-010 — Explicit API versions and edge/cloud compatibility negotiation

**Decision:** Expose the human control API under the major-version path
`/api/v1`. FastAPI's checked-in/generated OpenAPI artifact defines that API and
generates the TypeScript client. CI fails when the client or compatibility
fixtures drift from the approved contract.

Every agent/cloud message uses a stable envelope containing a contract name,
integer schema version, message/operation identity, and applicable scope. On
connection, the agent reports its software version, supported schema versions,
and explicit capabilities. The cloud sends only a representation and feature
set that installation supports.

Within one major API/contract version, changes must be backward-compatible:
optional response fields and explicitly capability-gated optional behavior may
be added, but fields cannot be removed, renamed, made required, or assigned new
meaning. Human API request bodies are strict so typos do not silently pass.
Configuration and command payloads are also strict: an unknown field or missing
capability that could affect execution causes a structured
`UNSUPPORTED_SCHEMA` or `UNSUPPORTED_CAPABILITY` rejection, leaves the prior
valid configuration active, and produces a visible `UPGRADE_REQUIRED` state.

The cloud supports the current and immediately previous approved agent contract.
Because Phase 1 has no automatic agent updater, previous support is not removed
until every affected pilot installation is manually upgraded and confirmed. A
breaking human API change uses `/api/v2`; v1 and v2 coexist only for a recorded
migration window rather than indefinitely.

**Alternatives considered:** One unversioned, lockstep contract, or independent
hand-written UI/agent payloads. Both are initially smaller but make a cloud
deployment capable of breaking an offline or slower-updated site installation.

**Impact:** API/contract schema version, immutable configuration version, agent
software version, model version, and AWS Device Shadow state version remain
separate fields with separate meanings. This decision adds negotiation and
compatibility tests, not Phase 7 pilot-update or Phase 12 fleet-update/OTA
functionality.

**Reversal:** Low for the exact URL or generator and high for removing explicit
compatibility after agents are deployed. Stable envelopes and generated/golden
fixtures preserve the future migration path.

**Validation:** Test the current cloud against current and immediately previous
agent fixtures; current agents against compatible older cloud responses where
applicable; additive response evolution; strict request/config rejection;
capability-gated publication; cached/generated UI-client compatibility; safe
major-version migration; and preservation of the prior active bundle on every
incompatibility.

### TD-011 — Lean AWS-native observability with bounded local edge diagnostics

**Decision:** Use Amazon CloudWatch Logs, metrics, dashboards, and a small set of
actionable alarms for Phase 1 cloud observability. Cloud application and Lambda
logs are structured JSON. Development/test log groups retain data for 14 days;
a future pilot environment uses 30 days. No log group may inherit indefinite
retention by default.

The edge writes the same safe structured event vocabulary to rotating local
logs, bounded to the earlier of 14 days or 100 MB per installation. Routine edge
logs are not continuously uploaded. A local support command may create an
explicitly requested, bounded, sanitized diagnostic package; frames, clips,
credentials, presigned URLs, and raw customer input are excluded.

Every request and asynchronous operation propagates a correlation ID across the
UI/API, cloud service, outbox, object operation, and acknowledgement where
applicable. A correlation ID is diagnostic context, never a durable event,
evidence, or idempotency identity.

Use AWS service metrics plus a small, low-cardinality custom set for API
error/latency, Lambda errors/throttling, database availability/resume,
pairing/authentication system failures, outbox retry/quarantine, evidence
verification failure, and configuration rejection. Customer, camera, request,
event, evidence, and outbox identifiers must not become CloudWatch metric
dimensions. Per-camera cost accounting uses bounded application usage records
and evidence manifests rather than high-cardinality CloudWatch series.

Actionable cloud-service alarms notify the founder/developer through operational
email, initially using SNS. They are separate from customer event notifications:
agent/camera health never invokes the product SMS path.

User-facing errors contain a stable safe code, bounded message, and correlation
ID. They never expose stack traces, SQL/AWS internals, secret references, URLs,
tokens, or another tenant's existence. Developer logs may include a sanitized
stack trace without local variables or unsafe exception contents.

Telemetry uses allowlisted structured fields first and centralized redaction as
defense in depth. Canary-secret tests cover logs, error bodies, metrics, audit
payloads, diagnostics, database exports, and test snapshots. Unsafe fields fail
serialization tests instead of relying only on best-effort string replacement.

**Alternatives considered:** Add Sentry plus sampled OpenTelemetry/AWS X-Ray
distributed tracing now, or stream routine edge logs to the cloud. These improve
browser exception grouping and cross-service performance analysis, but add a
data processor, telemetry volume, privacy configuration, cost, and operational
components before the Phase 1 modular monolith has demonstrated that need.

**Impact:** Phase 1 does not deploy Sentry, Datadog, a hosted OpenTelemetry
collector, X-Ray distributed tracing, browser session replay, or continuous
edge-log shipping. Structured fields and correlation propagation remain
compatible with adding an OpenTelemetry exporter or error service after pilot
evidence justifies it. PostgreSQL audit records and customer-visible health are
not replaced by temporary developer telemetry.

**Reversal:** Low. A future exporter/backend can consume the stable structured
events and correlations. Adding frontend error capture requires a separate
privacy/redaction review before browser data leaves the application.

**Validation:** Verify retention and log-level configuration through IaC; inject
canary credentials into every implemented output path; bound edge disk usage;
prove correlation across an interrupted evidence upload; reject high-cardinality
metric definitions in tests/review; exercise every alarm; and verify operational
alarms neither contain customer evidence nor invoke customer SMS.

### TD-012 — AWS CDK deployment with a no-NAT initial network

**Decision:** Define the Phase 1 AWS infrastructure in AWS CDK v2 using
TypeScript and deploy the synthesized CloudFormation stacks through GitHub
Actions. CI authenticates to AWS with repository- and environment-scoped OIDC
roles and short-lived credentials; long-lived AWS access keys are not stored in
GitHub.

Host the statically exported web application in a dedicated private S3 bucket
behind CloudFront Origin Access Control. Keep web assets separate from customer
evidence storage. Build and identify deployable artifacts by Git commit SHA.
The shared development environment may deploy automatically after required
checks pass; a future pilot environment requires explicit approval. Use one CDK
application with environment-specific configuration rather than hand-maintained
environment copies.

Run reviewed Alembic migrations as an explicit, serialized deployment step from
a migration runner that can reach Aurora. Do not run migrations during normal
Lambda startup or from a CloudFormation custom resource. Phase 1 migrations are
additive and backward-compatible with the previously deployed application.
After a successful migration, application and UI artifacts may roll back while
the schema remains forward-compatible; failed or incompatible data migrations
are repaired forward rather than automatically downgraded. Stateful database,
evidence, and key resources receive retention/deletion safeguards; explicitly
scoped ephemeral test resources remain disposable.

The initial VPC has dual-stack private subnets. Database-facing Lambda functions
reach Aurora privately and have no NAT gateway by default. They use outbound-only
IPv6 through an egress-only internet gateway for supported dual-stack service
endpoints and a no-hourly-charge S3 gateway endpoint where appropriate. Add a
paid interface endpoint only after a deployed connectivity test proves it is
needed. CI/IaC policy fails an unapproved NAT gateway or paid endpoint addition.
Maintain an inventory and deployed integration test for every service a
VPC-connected function must reach.

The no-NAT posture is a cost optimization, not a permanent product limitation.
Reassess it when a required dependency is IPv4-only, a vendor requires a stable
outbound IPv4 address, the number of paid endpoints approaches the NAT cost
crossover, or reliability/security requirements justify broader egress. Adding
NAT later is a routing/deployment change and must not require domain, VPD,
evidence, or synchronization logic changes.

**Alternatives considered:** Terraform/OpenTofu would improve infrastructure-tool
and multi-cloud portability but introduces remote-state, locking, and provider
operations without a current multi-cloud requirement. A NAT gateway is simpler
for arbitrary IPv4 egress but introduces material fixed and per-GB charges. An
interface endpoint for every service preserves private AWS routing but its
per-service, per-AZ fixed charges can exceed NAT. RDS Data API would avoid VPC
database connectivity but would replace the approved direct PostgreSQL,
SQLAlchemy, and Alembic path.

**Impact:** CDK and CloudFormation add no ordinary recurring tool charge; the
created AWS resources determine the bill. The deployment is AWS-specific but
reviewable and reproducible. The no-NAT route keeps the lean baseline viable but
requires explicit dual-stack SDK configuration, dependency inventory, and
connectivity testing. CloudFormation rollback never substitutes for a database
rollback plan.

**Reversal:** Low for adding NAT or a scoped endpoint; moderate for replacing
CDK because the infrastructure definitions and CI pipeline change while the
application contracts remain stable. Static hosting can be replaced without
changing the generated UI/API contract.

**Validation:** CI runs application tests, type/lint/contract checks, static UI
build, `cdk synth`, policy checks, and a reviewed infrastructure diff. A deployed
smoke test reaches Aurora and every declared AWS dependency from the applicable
Lambda network. Verify that no NAT gateway or unapproved paid endpoint exists,
OIDC trust is branch/environment scoped, the S3 origins are private, stateful
teardown is guarded, migrations serialize and fail before incompatible code is
promoted, the prior artifact can be restored, and cost alarms detect an
unexpected fixed-cost network resource.

### TD-013 — At-least-once delivery with idempotent effects

**Decision:** Ratify
[`IDENTITY_AND_DELIVERY_RETRY.md`](IDENTITY_AND_DELIVERY_RETRY.md) as the
mandatory Phase 1 identity and retry contract. Each logical edge/cloud
synchronization effect is created with one durable, tenant-scoped
`outbox_item_id`, canonical payload digest, operation kind, schema version, and
resource scope in the same local transaction as the referenced state. Every
transport retry reuses that identity and payload.

The cloud atomically stores the first valid effect and its durable
acknowledgement under a database uniqueness constraint. An exact replay returns
the original acknowledgement without repeating the effect. Reuse of the key
with a different digest, operation, schema, or scope is a permanent integrity
conflict and is rejected and quarantined without disclosing cross-tenant state.
Network/server failures use bounded exponential backoff with jitter; an agent
restart resumes the original durable outbox rows and IDs.

Separate logical effects use separate outbox items. Event lifecycle snapshots
carry a monotonic transition version so duplicate, delayed, and out-of-order
delivery cannot move an event backward. Evidence is complete only after the
authorized immutable object key, byte size, media type, and digest are verified
and its manifest state and acknowledgement are committed. Independent inference
runs remain separate auditable results and are never semantically merged merely
because their source/configuration appears similar.

Phase 1 does not enable SMS. The contract reserves separate future
`notification_intent_id` and `notification_attempt_id` boundaries: retry or
provider-callback replay converges on one logical intent, while provider attempts
remain auditable. Future delivery uses provider idempotency or reconciliation
where available and must explicitly handle an ambiguous provider result rather
than promise exactly-once SMS. Agent/camera health never creates a customer
notification intent.

Idempotency receipts, or compact equivalent tombstones, cannot expire while the
original operation can legitimately retry. Phase 1 may select concrete tables,
backoff intervals, and safe retention/compaction mechanics only if they preserve
this invariant.

**Alternatives considered:** Best-effort duplicate detection using event times,
tracker IDs, filenames, or payload similarity can either duplicate one real
effect or merge distinct occurrences. Read-before-write checks race under
concurrent retries. Exactly-once transport cannot be guaranteed across an edge
database, network, PostgreSQL, S3, and a future external SMS provider.

**Impact:** The edge needs a durable transactional outbox, canonical
serialization, retry/quarantine state, and durable acknowledgement handling.
The cloud needs indexed idempotency receipts and database-enforced uniqueness.
This adds modest storage and implementation work but makes outages, ambiguous
responses, concurrent delivery, and process restarts safe without content-based
event merging.

**Reversal:** High after deployment because weakening or changing durable
identity semantics would risk duplicate effects, incompatible agents, and lost
audit continuity. Concrete retry timing, storage layout, and receipt compaction
remain adjustable behind the ratified contract.

**Validation:** Exercise timeout after commit, concurrent duplicate delivery,
restart with pending outbox state, exact replay, changed-digest conflict,
scope/schema/operation conflict, delayed and backward lifecycle transitions,
partial evidence upload, acknowledgement loss, independent reprocessing, and an
RTSP session boundary. Contract-only future-notification fixtures verify one
intent under retry/callback replay and prohibit health-triggered intents without
sending SMS in Phase 1.

## 4. Confirmed stack summary

```text
People
  Invite-only Cognito password login
          │ identity token
          ▼
CloudFront OAC → private S3-hosted static Next.js/TypeScript UI
          │ generated OpenAPI client
          ▼
API Gateway → Lambda → FastAPI/Pydantic modular monolith
                           │
                           ├─ SQLAlchemy → Aurora PostgreSQL
                           │                 └─ Alembic migrations
                           ├─ Secrets Manager → RTSP credential versions
                           └─ S3 Standard/KMS → triggered evidence only

Site agent
  macOS/MPS development host; one future Phase 2 RTSP camera
          │ outbound mTLS, unique installation certificate
          ▼
  AWS IoT Core → Device Shadow current health
          │
          └─ meaningful transitions → Aurora PostgreSQL

  SQLite + direct sqlite3 → config/event/evidence/outbox/retry state
  macOS Keychain          → device key/certificate and RTSP credential

Edge/cloud delivery
  Durable outbox → stable operation ID/digest → idempotent cloud effect
  Exact replay   → original durable acknowledgement
  Conflict       → reject and quarantine
```

## 5. P1-001 decision closeout

No founder-level or technical architecture decision remains open. TD-013
ratifies the stable keys, canonical digests, durable acknowledgement,
conflict/quarantine, lifecycle ordering, and future notification identity
semantics from `IDENTITY_AND_DELIVERY_RETRY.md`. The final consistency and cost
review passed and the founder approved the complete decision set; P1-001 is
complete at this commit boundary.

## 6. Current cost posture

The cost numbers are founder-approved planning estimates, not a bill or
customer price:

- Infrastructure is shared across tenants; a new customer does not create a new
  Aurora cluster, bucket, or KMS key by default.
- The expected light-use Phase 1 development baseline is **CAD 15–35/month**,
  excluding taxes and domain registration and without relying on introductory
  AWS credits. It assumes one shared development environment, one
  customer/facility/camera fixture, a few users, Aurora active about 2–6 hours
  per day at 0.5 ACU and paused otherwise, approximately 5–10 GB of evidence,
  fewer than 100,000 monthly API requests, CloudWatch within about 10 custom
  metrics and alarms, two Secrets Manager secrets, one customer-managed KMS
  key, and no NAT gateway or paid interface endpoint. CAD conversions use a
  rounded planning rate of CAD 1.40 per USD and must be refreshed when actual
  billing is reviewed.
- **CAD 50/month** is the target ceiling for the idle/light-use baseline.
  **CAD 75/month** is the mandatory founder-review threshold for projected or
  actual baseline spend.
- The initial network contains no NAT gateway. Paid interface endpoints require
  a demonstrated connectivity need, founder approval, and a refreshed comparison
  against NAT cost. A two-AZ interface endpoint is expected to add roughly CAD
  20/month at the planning exchange rate and can make the CAD 50 target
  borderline. Any NAT gateway also requires founder approval and a refreshed
  estimate. An unapproved fixed-cost network resource fails IaC policy.
- Aurora compute, S3 bytes/requests/egress, KMS requests, Secrets Manager secret
  count, IoT messages, logs, and SMS must be measured separately so one usage
  category cannot hide another.
- Aurora zero-ACU behavior, database active hours, log retention, evidence
  volume, and egress are verified against the first complete deployed monthly
  bill and again before the first pilot. Material divergence from the approved
  assumptions triggers a refreshed estimate rather than being hidden by AWS
  credits.

## 7. Primary implementation references

- [Amazon Cognito user pools](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools.html)
- [AWS IoT X.509 client certificates](https://docs.aws.amazon.com/iot/latest/developerguide/x509-client-certs.html)
- [AWS IoT Device Shadow service](https://docs.aws.amazon.com/iot/latest/developerguide/iot-device-shadows.html)
- [AWS Secrets Manager](https://docs.aws.amazon.com/secretsmanager/latest/userguide/intro.html)
- [Aurora Serverless v2 auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- [SQLAlchemy 2.0 documentation](https://docs.sqlalchemy.org/en/20/)
- [Alembic documentation](https://alembic.sqlalchemy.org/en/latest/)
- [S3 default encryption](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-encryption.html)
- [S3 Bucket Keys](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucket-key.html)
- [S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html)
- [S3 Lifecycle rules](https://docs.aws.amazon.com/AmazonS3/latest/userguide/intro-lifecycle-rules.html)
- [AWS CDK v2](https://docs.aws.amazon.com/cdk/v2/guide/home.html)
- [GitHub Actions OIDC for AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
- [CloudFront Origin Access Control](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html)
- [Lambda VPC internet access](https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc-internet.html)
- [VPC egress-only internet gateways](https://docs.aws.amazon.com/vpc/latest/userguide/egress-only-internet-gateway.html)
- [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/)
- [AWS KMS pricing](https://aws.amazon.com/kms/pricing/)
- [AWS Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/)
- [Amazon VPC and NAT gateway pricing](https://aws.amazon.com/vpc/pricing/)
- [AWS PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/)
- [Next.js static exports](https://nextjs.org/docs/app/guides/static-exports)
- [FastAPI features and OpenAPI](https://fastapi.tiangolo.com/features/)
- [API Gateway Lambda proxy integration](https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-lambda-proxy-integrations.html)
- [Apple Keychain Services](https://developer.apple.com/documentation/Security/keychain-services)

## 8. Change rule

An implementation ticket may choose routine library configuration that
preserves these decisions. It must stop and request founder approval before
changing provider, region posture, cost gate, onboarding mode, authentication
factor policy, pairing confirmation, secret-retention policy, durable identity,
database, storage provider, public-access posture, encryption ownership, or a
future migration boundary recorded here.
