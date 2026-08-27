# P2-026 Deployable AWS Assembly

**Status:** Implemented and verified locally; no AWS resource created
**Environment:** Development only, `us-east-1`
**Next gate:** P2-027 controlled deploy, verification, and teardown

## Purpose

P2-026 turns the locally verified Phase 2 system into one immutable,
reviewable AWS deployment without treating deployment itself as a build step.
It adds the missing deployment identity, private data plane, production Lambda
composition, modern-TLS administration delivery, IoT-certificate-scoped device
credential delivery, immutable packaging, and fail-closed operator commands. P2-027 remains
the only ticket allowed to mutate the designated AWS account.

## Locally verified composition

- One repository/branch-scoped GitHub OIDC role and one exact signed-in operator
  path; direct IAM users require MFA, while browser-federated operators are
  bound to their exact underlying role. Neither path creates or accepts a
  permanent access key.
- A permissions boundary that denies NAT gateways, non-S3 VPC endpoints,
  long-lived IAM credentials, public database creation, and unbounded role
  names. CloudFormation may create only named development runtime roles with
  the same boundary; the deploy guard rejects every CloudFormation resource
  type outside the reviewed inventory and rejects any non-gateway/non-S3
  endpoint shape.
- A private two-AZ dual-stack VPC with no internet gateway, no NAT gateway, one
  egress-only IPv6 gateway, and one no-hourly-charge S3 gateway endpoint.
- One private Aurora PostgreSQL Serverless v2 writer at zero minimum ACUs, a
  ten-minute auto-pause window, maximum two ACUs, and an explicit forward-only
  migration Lambda serialized by the database advisory lock.
- Separate bounded Lambdas for the human API, broker-enriched device ingress,
  API Gateway IAM credential delivery, first-tenant bootstrap, and migrations.
- Invite-only Cognito, a broker-authenticated AWS IoT ingress boundary, Secrets Manager camera
  credential scope, KMS-encrypted/versioned evidence, bounded logs/alarms, and
  private versioned static assets behind CloudFront.
- A parameterized owned administration DNS name with a reviewed ACM certificate and
  `TLSv1.2_2021`; an independent agent DNS name exposes only the two approved
  AWS-IAM-signed credential routes, with its default execute-api
  endpoint disabled.

The static login shell is internet-reachable by design, but its bucket is not.
All application data remains behind Cognito plus PostgreSQL authorization. The
agent credential domain accepts only the 15-minute role assumed through AWS
IoT by an active device certificate. IAM binds the certificate ID into the
exact API path and the application independently validates that exact paired
certificate against PostgreSQL.

## External inputs for P2-027

The deployment is fully parameterized, but AWS cannot manufacture trustworthy
DNS ownership. Before P2-027, the accountable operator privately supplies:

1. the existing Route 53 public hosted-zone ID and name;
2. distinct administration and agent names inside that zone;
3. one issued `us-east-1` ACM certificate covering both names.

The guarded deployment command independently resolves and validates the
account-specific AWS IoT data and credential-provider endpoints.

These are deployment inputs, not repository values. A domain purchase, new
hosted-zone recurring charge, or certificate/DNS authority change remains an
explicit owner decision. Replacing the HTTPS credential route with MQTT is not a
shortcut: it would contradict the approved secret-delivery boundary.

## Commands and mutation boundary

Credential-free local commands:

```text
make phase2-aws-policy
make phase2-aws-package
```

Packaging requires a clean reviewed commit, installs only the exact ARM64 cloud
dependency closure, builds the Next.js static export, creates deterministic
ZIPs, and records SHA-256 digests. It cannot run from the current uncommitted
review state.

P2-027 account commands:

```text
make phase2-aws-preflight
make phase2-aws-bootstrap CONFIRM=bootstrap-warehouse-vpc-development
make phase2-aws-deploy CONFIRM=deploy-warehouse-vpc-development
make phase2-aws-verify
make phase2-aws-teardown CONFIRM=delete-warehouse-vpc-development
```

Every account command resolves the exact private account and `us-east-1`,
rejects root, and prints only safe aggregate results. Bootstrap and deploy have
different confirmation phrases. Deploy assumes the short-lived bounded role,
uploads versioned commit-namespaced artifacts, creates and reviews a change set,
runs the serialized migration, publishes the web export, and invalidates only
the exact distribution. Verification proves the stack/tags, S3-gateway-only
endpoint inventory, authenticated human boundary, and unsigned-agent
rejection. Teardown
empties only the three exact development data buckets and deletes only the
named development stack.

## Claim boundary

P2-026 proves local deployability and policy shape. It does not prove AWS quota,
DNS propagation, AWS IoT credential-provider behavior, service dual-stack
behavior, Aurora resume time, real Cognito login, real signed device access,
real cost, or teardown.
P2-027 must prove those facts against the audited commit and then tear the
environment down. No RTSP connection or camera media is part of either ticket.
