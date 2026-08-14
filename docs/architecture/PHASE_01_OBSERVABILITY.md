# Phase 1 Secret-Safe Observability Baseline

**Ticket:** P1-017 — Add structured observability and redaction primitives
**Status:** Implemented
**Decision:** [TD-011](PHASE_01_DECISION_REGISTER.md#td-011--lean-aws-native-observability-with-bounded-local-edge-diagnostics)

## Boundary

`warehouse_vpc.observability` is the provider-neutral boundary for structured
events, request/operation correlation, safe errors, metrics, audits,
diagnostics, exports, and test snapshots. A later OpenTelemetry or error-service
exporter may consume these validated records; callers must not bypass field
classification or weaken durable event/evidence/outbox identities into a
correlation ID.

Every mapping key is classified in one central registry. Unknown keys, fields
used on an unapproved channel, non-finite values, excessive nesting, unbounded
strings, frames, clips, raw customer input, and stack locals fail closed.
Recognized secret fields are replaced with `[REDACTED]`; recognizable canaries,
credential-bearing URLs, bearer/basic authorization values, and private-key
blocks in any non-secret field reject the output. Public safe errors retain
only their fixed code/message/retry policy and correlation ID; exception text
and local variables never enter the response.

The implemented scan inventory is:

- cloud JSON logs;
- edge JSON logs;
- safe error bodies;
- captured CloudWatch EMF metrics;
- audit payloads;
- local diagnostic packages;
- ordinary safe exports; and
- test snapshots.

The runtime scanner requires every collected artifact to contain bytes and
fails if collection is incomplete or any run-unique synthetic canary remains.
Tests send each secret class through the real cloud and edge sinks, safe-error
boundary, diagnostic ZIP writer, and serializers. Metrics actively reject each
canary before a valid finite-catalogue point is captured.
P1-026–P1-028 extend the same inventory when credential persistence/delivery
outputs exist; P1-041 reruns it against the candidate commit.

## Retention and diagnostics

CDK provisions explicit CloudWatch log groups with 14-day retention in
`development` and `test`, and 30-day retention in future `pilot`. No environment
inherits indefinite retention.

`EdgeJsonLogSink` keeps JSON lines in private local files and prunes at both
limits: 14 days and 100 MiB per installation. Its 5 MiB segments are an
implementation detail inside that total. There is no edge-log uploader.
`create_diagnostic_package` produces a JSON-only, sanitized ZIP only when the
caller declares an explicit local request. Both uncompressed content and the
final archive are bounded to 5 MiB by default; media and raw customer fields are
structurally prohibited. Edge logs and packages require an explicit existing,
private approved root. Every existing path component is inspected before any
directory creation or write, and paths outside that root, parent traversal, and
symlinks fail without mutating their target. Packages use randomized,
exclusively-created temporary files before an atomic replacement.

## Metrics and alarms

The privately constructed, immutable custom metric catalogue contains API
errors/latency, pairing and authentication system failures, outbox
retry/quarantine, evidence verification failures, and configuration rejection.
Definitions require `environment` and
the exact service for that metric, and every dimension value comes from a
finite per-metric catalogue. Exporters revalidate points at their boundary.
Definitions permit only the metric-specific bounded dimensions
`operation_kind`, `outcome`, `error_code`, or `failure_class`. Customer,
organization, facility, agent, camera, request, correlation, event, evidence,
and outbox dimensions—and any new `*_id` dimension—are rejected. Per-camera
cost accounting remains a bounded domain usage-record concern.

Generic field serialization has no metric mode: only `MetricPoint` can create
EMF. A point with optional detail emits both the stable
`environment`/`service` dimension set used by alarms and the detailed finite
dimension set, so adding detail cannot make an actionable alarm blind.

The initial actionable alarm catalogue covers elevated API errors, any outbox
quarantine, and any evidence-verification failure. All alarms use the dedicated
operational SNS topic and treat missing data as non-breaching. Setting
`WAREHOUSE_VPC_OPERATIONAL_EMAIL` adds one email subscription; omitting it keeps
local/test synthesis recipient-free. No SMS subscription or customer
notification-intent integration exists. AWS service alarms are attached to
their real Lambda/API/Aurora resources by the tickets that introduce those
resources; P1-017 deliberately creates no account-wide phantom service alarm.

## Reproducible security baseline

Run:

```sh
make security-scan
```

This performs, without automatic fixes:

- `pip-audit` against the environment synchronized from the locked `uv.lock`;
- `npm audit` against `package-lock.json`, including build/development packages;
  and
- the pinned official Gitleaks CLI over materialized copies of every `HEAD`
  blob, staged index blob, and tracked/untracked non-ignored working-tree
  candidate;
- a bounded, fail-closed Gitleaks scan after tests, web build, and CDK synthesis
  over the required non-empty `.next`, static web export, `cdk.out`, and JUnit
  report outputs;
  and
- workflow validation covering step actions and job-level reusable workflows,
  including job-level permission blocks.

The scanner runs the official multi-architecture
`zricethezav/gitleaks:v8.29.1` image by immutable index digest
`sha256:aa036a2f4bdfe3cc3c55fa4326308efabb4a6be498c883c864fd1d0d5585438a`.
Its container has no network, no added capabilities, and a read-only root; the
input and reviewed configuration mounts are read-only. The policy extends the
built-in catalogue with one narrow bracket-qualified-password rule and scopes
the noisy built-in generic rule out of Next-generated `.next`/`out` chunks;
provider rules still scan those chunks and repository source is unaffected. The
same generic rule narrowly allowlists only P1-006's exact, fixed, nonfunctional
LocalStack credential placeholder; generated run credentials and every other
source value remain scanned.
Matching is still performed only by the official Gitleaks engine. Output is
captured and only the count is reported,
with matched values, paths, lines, and raw scanner output withheld. An actual
engine self-test verifies a camel-case AWS secret assignment and a
bracket-qualified password containing `~`. Git collection failure, a missing
or empty required output/marker, symlinks, tool failure, or exceeded
file/count/byte bounds returns `unavailable` rather than a clean result. The advisory-backed
dependency commands likewise fail when their service is unavailable. No scan
command invokes an automatic fix. CI validation requires every external step
action and reusable workflow to use an immutable commit SHA and rejects write
permissions at workflow or job scope; future deployment OIDC scope remains
with the deployment workflow that first introduces an AWS role.

Sentry, Datadog, X-Ray/distributed tracing, hosted OpenTelemetry collectors,
browser session replay, continuous edge-log shipping, fleet analytics, and
elaborate cost dimensions remain deferred under TD-011.
