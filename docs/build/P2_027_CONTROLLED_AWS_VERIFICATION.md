# P2-027 Controlled AWS Verification

**Status:** Complete; temporary application stack deleted
**Environment:** Designated development account, `us-east-1`
**Verified application SHA-256:** `a65cc527fcfe834c5bc0e4666408c0e40e84c71a2d88dc450024c9eeef3d39e1`
**Verified web SHA-256:** `21787500024e0d255da83227753f5fd4ab4dd907dde32bc45eb709eb7462871f`
**Date:** 2026-08-26

## Outcome

The complete Phase 2 AWS composition was deployed from an immutable reviewed
commit, migrated, exercised with synthetic data, independently reviewed, and
verified in the designated development account. The final stack reached
`UPDATE_COMPLETE`; the repository verifier accepted all 92 expected resources.
No RTSP source, camera credential, customer identifier, footage, or customer
environment was used.

Live verification was performed on the final runtime contents before the
ticket's unpushed development history was consolidated. The consolidation
changed Git history only; it did not change the verified application,
infrastructure, or web contents. The artifact hashes above retain an
independent identity for the exact deployed packages.

## Live checks

- The administration site loaded over modern TLS. An unauthenticated API call
  was rejected, while a temporary invite-only Cognito user completed the same
  SRP login path as the web client and reached the authenticated session API.
- The original agent API rejected a client without a certificate during TLS.
  Its isolated synthetic truststore canary completed mTLS and reached the
  application authorization boundary. That check proved API Gateway's generic
  mTLS composition, but it did not prove that the certificate issued by the
  real pairing workflow exposed the complete client chain API Gateway needed.
- IAM simulation allowed the exact migration operation and denied another
  Lambda. It also confirmed the final human and agent camera-secret permissions.
  Explicit boundary denies blocked NAT creation and long-lived access keys.
- The IoT topic rule and Lambda source policy matched the exact broker path.
  Evidence storage accepted one exact synthetic KMS-encrypted object, returned
  identical bytes and version metadata, and deleted that exact version.
- All three buckets blocked public access. Evidence and web storage were
  versioned; evidence, log, and Lambda-log retention were bounded. All five
  functions used the managed 14-day log groups, with no legacy unbounded Lambda
  log groups remaining.
- The Aurora writer was encrypted, private, single-writer, and configured for
  zero-minimum capacity. KMS rotation, three actionable alarms, the active
  budget, service DNS, issued certificate, and mTLS domain status were verified.
- The temporary Cognito user, IoT certificate, S3 canary, and obsolete synthetic
  log groups were removed immediately after their checks.

The current-month unblended cost observation was USD 0 at verification time.
AWS could not produce a forecast because the account had insufficient billing
history. Billing data can lag and credits do not make a resource intrinsically
free, so this is an observation rather than a zero-cost guarantee.

## Review findings resolved

Live deployment exposed new-account and service constraints that synthesis
could not prove: the available Aurora patch version, the account's initial
Lambda concurrency quota, Lambda ARN separators, ARM64 dependency closure,
dual-stack Lambda egress, packaged Alembic paths, mTLS no-certificate behavior,
and log-group retention/collision behavior. Each was fixed with a focused
regression test or verifier check.

The final independent permission review found that camera-secret policies used
a slash-style Secrets Manager ARN. That path was not exercised by this
cloud-only ticket and would have failed during the camera workflow. It now uses
the required colon-style ARN, is asserted in the synthesized policy, and was
confirmed by live IAM simulation.

P2-028's first real paired credential delivery reached this previously untested
provider seam: the installed AWS IoT certificate authenticated to MQTT but API
Gateway returned `403` before invoking the credential Lambda. AWS documents
its generated device certificates for AWS IoT services; their client-issuing
chain is not a supported independent API Gateway truststore input. P2-028
therefore replaced that assumption with AWS IoT's documented 15-minute
credential-provider flow, certificate-ID-scoped SigV4 API resources, and the
unchanged active-pairing application gate. This correction does not weaken the
P2-027 synthetic cloud checks, but it narrows their original mTLS claim.

## Regression evidence

- `make check` passed, including lint, cross-platform type checking, generated
  contracts, builds, synthesis, dependency audits, secret scans, and all Phase
  0/1 gates.
- `make test-phase2-security` passed the Phase 2 cloud, edge, shared, web,
  browser, and infrastructure suites and reran the durable earlier-phase gates.
- `make test-phase2-e2e` passed the complete Phase 2 vertical slice and all
  Phase 0/1 regression suites. The final permission change then passed all 23
  infrastructure tests and TypeScript compilation.

Only known non-blocking dependency/tooling warnings remained: upstream
Starlette/httpx and Mangum deprecations, Node module-type/color notices, and
unconfigured CDK feature-flag notices. None changed runtime behavior or the
accepted security boundary.

## Cleanup and retained inputs

The two exact local Docker test environments were removed. The guarded teardown
emptied the three exact application buckets and deleted the temporary AWS
application stack. A separate read-only check confirmed that the stack is
absent and that no temporary `app` or `agent` service record remains.

The registered `warehouseproof.com` domain, its public hosted zone, the issued
certificate, and the reusable deployment-bootstrap stack are intentionally
outside the temporary application stack. They remain available for P2-028 and
later controlled deployments. The `app` and `agent` service records belong to
the temporary stack and were removed during teardown. A separate preservation
check confirmed that the bootstrap is healthy and the certificate remains
issued.
