# Phase 2 Controlled AWS Integration Account

**Ticket:** P2-002 — Establish the controlled AWS development-account posture
**Version:** 1.0
**Date:** 2026-08-23
**Status:** Complete — repository safeguards verified and the designated-account checklist privately evidenced by the account owner
**Parent plan:** [PHASE_02_LIVE_VERTICAL_SLICE.md](../build/PHASE_02_LIVE_VERTICAL_SLICE.md)
**Threat/control mapping:** [PHASE_02_THREAT_MODEL.md](PHASE_02_THREAT_MODEL.md) (`AWS2-01`) and [PHASE_02_SECURITY_VERIFICATION_MATRIX.md](PHASE_02_SECURITY_VERIFICATION_MATRIX.md)
**Prior authority:** [PHASE_01_DECISION_REGISTER.md](PHASE_01_DECISION_REGISTER.md), HD-001–HD-003 and TD-012

## 1. Purpose and boundary

This runbook establishes the operational posture for the one designated,
non-pilot AWS development account that P2-027 will later use for controlled
synthetic-cloud verification. Local Docker/PostgreSQL/AWS-emulator tests remain
the normal development and automated-test path. P2-002 neither deploys nor
connects a camera, stores an account identifier, creates a real secret, or
authorizes P2-027.

The account is a controlled engineering environment, not a customer, pilot, or
production environment. It must preserve the existing AWS/CDK, OIDC, private
object, KMS, Cognito, IoT, Secrets Manager, audit, retention, and no-NAT
posture. A real RTSP source remains prohibited until P2-028.

## 2. Public repository controls versus private account record

The repository can safely enforce stable infrastructure intent. It cannot safely
hold account credentials or account-specific operations facts.

| Location | Required information | Prohibited information |
|---|---|---|
| Repository | This runbook, CDK source, non-sensitive `warehouse-vpc:environment`, `warehouse-vpc:owner`, and `warehouse-vpc:phase` tags, tests, and aggregate cost posture | Account IDs/aliases, console URLs, email addresses, user names, root credentials, access keys, SSO start URLs, MFA details, billing exports, endpoints, camera facts, or screenshots |
| Private account-control record | Designated account identity/alias, root MFA/recovery confirmation, accountable operator, access assignments, alert recipients/thresholds, region confirmation, current cost review, and teardown evidence | Credentials, MFA recovery codes, camera credentials, footage, or any customer/private intake data |

The private record may be a founder-controlled password manager or encrypted
operations record. It is never copied into Git, a test fixture, issue, pull
request, chat transcript, build artifact, or diagnostic bundle.

## 3. Account selection and cost posture

Use one dedicated AWS account under founder control. A new standalone account is
preferable to a personal account that already contains unrelated workloads. The
approved initial region is `us-east-1`; a region change needs the recorded
placement/migration decision, not a casual console change.

The current account may remain on AWS's Free plan for P2-002 and local-first
development. Do not create or join an AWS Organization, Control Tower landing
zone, or IAM Identity Center organization instance while it is on that plan:
AWS treats that as a deliberate conversion to a paid account. Before P2-027,
the account owner makes an explicit cost/plan decision based on the synthesized
deployment and the then-current AWS terms; this ticket does not require an
upgrade or a real deployment.

The account must be capable of using the approved managed-service stack when
P2-027 arrives. The local emulator remains sufficient before that gate. Do not
assume introductory credits make the architecture free: the approved light-use
baseline is CAD 15–35/month, the target ceiling is CAD 50/month, and a
projected or actual recurring baseline above CAD 75/month requires founder
review. A NAT gateway or paid interface endpoint also requires founder approval
and a refreshed estimate.

AWS Budgets does not shut down resources automatically. It provides visibility
and notification; the accountable operator must investigate and stop/tear down
unneeded development resources. The private record must state the currency and
exchange-rate assumption used to translate the CAD thresholds into the account's
budget amounts, and must be refreshed when billing is reviewed.

## 4. Account-owner checklist

The founder/account owner completes these console/account actions before P2-002
can be marked complete. Record only a date, responsible role, and pass/fail
result in the private account-control record.

### 4.1 Root and recovery protection

1. Create or designate the dedicated account under founder control.
2. Enable root-user MFA and retain recovery codes only in the founder's secure
   credential store.
3. Confirm current root recovery contacts and billing/security/operations
   alternate contacts. Root is break-glass only: do not create a root access key
   and do not use root for day-to-day deployment.

### 4.2 Named human and deployment authority

1. Create or confirm one named human account-owner/administrator assignment for
   initial account guard and bootstrap, protected by MFA. Do not use a shared
   account. This authority is not the ordinary deployment identity.
2. On the current standalone Free-plan account, use a named IAM console user
   with MFA and AWS's `SignInLocalDevelopmentAccess` managed policy. This
   permits AWS CLI v2 browser-approved, short-lived local credentials through
   `aws login`; do not create an IAM access key. Do not enable an IAM Identity
   Center *account instance* for this purpose: account instances do not grant
   AWS-account access or support permission sets. The private record identifies
   the accountable person, not a reusable credential.
3. Before P2-027, create a separate narrowly scoped deployment role for the
   repository/environment and GitHub Actions OIDC. Its trust policy is limited
   to the intended repository, branch/environment, and deployment purpose.
   Long-lived AWS access keys are never GitHub secrets.
4. Separate billing visibility from ordinary development authority where the
   account setup permits it. The account owner remains responsible for budget
   notifications and teardown approval.

### 4.3 Billing, tags, and network posture

1. Enable billing visibility and create cost/forecast alerts before a real
   deployment. Include an early warning below the CAD 50 target and a forecast
   alert before the CAD 75 founder-review threshold; record the converted amount
   and recipient privately.
2. Confirm the selected region is `us-east-1` and tag deployed taggable
   resources with `warehouse-vpc:environment`, `warehouse-vpc:owner`, and
   `warehouse-vpc:phase`. The repository uses only stable non-sensitive values;
   the private record identifies the human owner.
3. Confirm no NAT gateway or paid interface endpoint is introduced. The initial
   dual-stack/no-NAT design and S3 gateway endpoint posture remain binding.
4. Confirm the environment remains development-only: no customer data, real
   camera endpoint, credential, footage, or pilot claim may be placed there.

### 4.4 Teardown and retention

1. Identify the exact development stack/resources before creating them and keep
   the generated resource inventory in the private record.
2. Use the CDK environment mode intended for disposable development/testing;
   never target an ambiguous account/region or a pilot environment by default.
3. Before teardown, review the synthesized diff and the exact stack/resource
   inventory, preserve only the approved audit/cost evidence, and apply the
   existing deletion/retention semantics deliberately. Do not use account-wide,
   prefix-wide, or wildcard cleanup commands.
4. After teardown, record the date, actor role, exact target, retained resource
   reason if any, and billing follow-up. A failed teardown is visible and
   repaired with another scoped operation; it is never hidden by broad cleanup.

## 5. Local authentication: never send credentials through chat

Do not paste an AWS password, root credential, access key, secret key, session
token, MFA code, recovery code, or account ID into chat or the repository.
An AWS CLI installation is local operator tooling, not a repository prerequisite
or a blocker for local tests.

When a controlled account operation becomes necessary, install AWS CLI v2
(version 2.32.0 or later) through its official installer/package manager. Sign
in locally as the MFA-protected named IAM user in the browser, then use the
temporary console-credential flow:

```text
aws login --profile warehouse-vpc-development
```

The browser-based sign-in keeps short-lived tokens in the operator's local AWS
configuration/cache outside this repository. It does not expose a reusable key
to this chat. An automated assistant may run scoped verification/deploy commands
only after the owner has completed local sign-in and explicitly authorized the
specific account operation; output must be redacted or reduced to a pass/fail
result when it could expose a private account fact.

Do not use `aws configure` to create a permanent developer access key merely to
make automation convenient. GitHub Actions uses its own later OIDC role rather
than any laptop credential.

## 6. P2-027 controlled-cloud preflight

P2-027—not P2-002—may perform a real deployment. Before it does, the accountable
operator confirms all of the following in the private record:

1. This checklist is complete and current; root MFA, recovery contacts, named
   access, budget alerts, and `us-east-1` are confirmed.
2. The local `aws login` session is for the designated development account only;
   no secret/account/camera fact will enter command output committed to Git.
3. The candidate commit passed local Phase 2 failure/security/E2E gates and a
   reviewed CDK synth/diff. No NAT gateway, paid interface endpoint, public
   camera path, or unapproved destructive change appears.
4. The deployment contains synthetic cloud effects only and has a scoped
   teardown plan. It does not require an RTSP source, a real camera credential,
   or customer footage.
5. The post-run evidence is safe aggregate evidence: commit, command class,
   result, cost disposition, and teardown result—not account/resource IDs,
   endpoints, credentials, or media.

## 7. Repository-side verification

`infra/lib/phase2-deployment-bootstrap-stack.ts` and
`infra/lib/phase2-deployment-stack.ts` define the bounded identity and complete
development composition. `infra/tests/phase2-account-controls.test.ts` and
`infra/tests/phase2-deployment-assembly.test.ts` assert the trust, permissions
boundary, tags, no-NAT/S3-gateway-only network, zero-minimum private database,
immutable functions, modern TLS, certificate-scoped signed credential route,
object controls, and teardown
shape without requiring account access. The existing Phase 1 tests continue to
prove the inherited domain and retention boundaries.

Run the local infrastructure gate with:

```text
npm run test --workspace @warehouse-vpc/infra
npm run lint --workspace @warehouse-vpc/infra
npm run typecheck --workspace @warehouse-vpc/infra
npm run synth --workspace @warehouse-vpc/infra
```

These commands synthesize locally; they do not authenticate to or deploy into
AWS. P2-027 owns real-cloud verification and P2-030 owns the final cost/evidence
disposition.

## 8. P2-002 completion note

On 2026-08-23, the account owner privately recorded the required designated
development-account controls: root recovery protection, a named MFA-protected
human account owner, no permanent access key, temporary local CLI authentication,
the approved region, and billing-alert posture. The repository adds stable
non-sensitive tags and a synthesis test for them. Local test, lint, typecheck,
and synthesis gates passed. No real AWS deployment, account-specific fact,
credential, camera connection, or footage was introduced. The temporary founder
bootstrap authority is not a deployment identity; P2-026 creates and locally
verifies its separate, narrowly scoped OIDC deployment role, and P2-027 assumes
that role before any real-cloud verification.
