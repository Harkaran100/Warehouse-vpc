# Phase 1 — Authenticated agent requests

**Implements:** P1-021
**Depends on:** P1-019 and P1-020
**Governing decisions:** TD-004 and the trust contract policy

## Purpose

After enrollment, an installation communicates with AWS IoT Core over outbound
MQTT mutual TLS. This is the Phase 1 trust channel for control, configuration,
credential delivery, upload authorization, and heartbeat work. The enrollment
HTTPS route remains a narrow pre-pairing bootstrap exception; it is not a
second general agent API.

The edge connects with its installation certificate and uses its opaque
`inst_…` ID as MQTT client ID. AWS IoT Core verifies the X.509 identity before
an IoT rule passes a request to the cloud gate. The adapter passes the
broker-proven certificate principal and canonical `trust.agent_request`
envelope; it must never accept either from a request body or HTTP header.

## Certificate policy and scope

At pairing confirmation, the AWS IoT issuer first creates a certificate
inactive, records its public provider identity durably, creates/attaches a
dedicated policy, then activates it. Its policy permits only:

- connection as that installation ID;
- publishing `warehouse-vpc/v1/<installation>/requests`; and
- subscribing to and receiving `warehouse-vpc/v1/<installation>/responses`.

There is no wildcard tenant, facility, or other-installation topic permission.
The issuer derives the concrete AWS partition, Region, and account from the
certificate ARN returned by AWS IoT; it does not send CloudFormation
`${AWS::…}` placeholders to the runtime policy API. The enrollment CSR is
stored in canonical base64 DER for contracts, then converted to PEM only at
the AWS adapter boundary as required by `CreateCertificateFromCsr`.
The cloud retains the AWS certificate principal alongside the confirmed pairing.
On every request it finds that binding, requires the installation state to be
`PAIRED`, derives the full organization/facility/site-agent/installation scope,
and compares it with the envelope's claimed scope. A mismatch is a generic
`FORBIDDEN` response; the response does not disclose the other scope.

The forward migration preserves an older confirmed pairing that predates this
principal field, but it cannot authenticate that certificate by guesswork and
therefore fails it closed. A newly confirmed pairing always has the binding;
P1-022 owns the explicit rotation/re-enrollment lifecycle for an older one.

## Provisioning recovery

Certificate creation and PostgreSQL cannot share one distributed transaction.
The challenge therefore moves through durable transport states:

```text
READY_TO_ISSUE → ISSUING → ISSUED → CONFIRMED
```

`ISSUED` retains the inactive certificate PEM, public principal, ARN, and
endpoint before activation. A session-level PostgreSQL advisory lock serializes
one installation's external issuance without holding an application write
transaction open across AWS. If activation or final cloud finalization is
interrupted, a repeat confirmation resumes the same retained certificate. If a
process dies after AWS creates an inactive certificate but before persistence,
the stable CSR public key lets the AWS adapter locate and recover that
certificate on retry; normal persistence failures additionally delete the
inactive certificate as compensation. No certificate is activated until its
cloud binding is durable.

The active credential remains fail-closed unless the resulting confirmed
pairing and paired installation both exist. P1-022 uses the retained provider
identity for rotation and revocation; it does not need to rediscover a
certificate by a tenant label.

## Production ingress

The only deployed agent request path is an AWS IoT Topic Rule, not an HTTP
route. `AgentRequestTransport` in the CDK stack accepts the ARN of the
deployment-packaged Python ingress Lambda and creates this exact rule:

```sql
SELECT principal() AS certificate_principal, topic() AS mqtt_topic, *
FROM 'warehouse-vpc/v1/+/requests'
```

It also grants invocation only to that rule and AWS account. The Lambda adapter
accepts those two broker-generated fields, strips them before strict canonical
envelope parsing, and requires the topic to equal the scope-derived installation
request topic before it writes a replay receipt. It never takes a principal or
topic from an HTTP header or agent-defined envelope field. The deployment
pipeline supplies the packaged Lambda ARN through
`agentRequestIngressFunctionArn`; a stack without that artifact deliberately
does not create an incomplete rule.

AWS IoT exposes an X.509 client-certificate principal to its rules, and its
certificate API returns the persistent certificate ID used to bind the policy.
The implementation retains only this 64-character public identifier, never a
private key. [AWS IoT policy principal documentation](https://docs.aws.amazon.com/iot/latest/developerguide/iot-sql-functions.html)
and [certificate API](https://docs.aws.amazon.com/iot/latest/apireference/API_CreateCertificateFromCsr.html)
describe those provider values.

## Freshness, replay, and audit

`message_id` is the one-shot submission nonce; `operation.identity` is the
logical operation key. `AgentRequestPolicy` supplies the deployment's maximum
age and future-skew window rather than silently making a product-level timing
decision in the shared contract.

logical operation. Under a database transaction and row locks it classifies:
The cloud stores one immutable receipt for the first accepted message and
logical operation. PostgreSQL append-only triggers reject update or delete of
both receipts and denial records. Under a database transaction and row locks it
classifies:
logical operation. Under a database transaction and row locks it classifies:

- exact message duplicate — accepted but `should_execute` is false;
- same logical operation with new message ID and identical semantic bytes —
  accepted retry but `should_execute` is false;
- changed bytes, reused message, reused operation under another installation,
  old timestamp, or excessive future timestamp — safe denial.

Every denial writes a separate append-only security-audit row containing only
the public certificate principal, a locally known installation ID when one is
safe to retain, fixed error code, and time. It stores no payload, topic,
certificate PEM, challenge, secret, or cross-tenant scope. Unknown certificate
principals are therefore still auditable without giving them a tenant-owned
audit target.

Feature tickets call this gate before their scoped service. The gate supplies
the derived scope and whether a feature action may execute; it does not itself
invent configuration, secret, upload, or heartbeat payloads. P1-022 owns
credential rotation and revocation transitions; its `REVOKED` state already
fails closed here.

## Verification

Docker-backed PostgreSQL tests cover normal acceptance, exact duplicate,
legitimate retry, altered replay, unknown certificate, revoked certificate,
cross-facility claimed scope, wrong MQTT topic, expired request, future skew,
legacy confirmed-pairing migration, durable receipts, and append-only security
records. CDK tests synthesize the exact rule and source-restricted Lambda
permission. Docker intentionally does not emulate AWS IoT Core; before pilot,
the isolated AWS integration environment validates real mTLS, policy attachment,
rule delivery, and Lambda invocation.
