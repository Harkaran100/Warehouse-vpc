# Phase 1 Evidence Storage and Retention Foundation

**Ticket:** P1-011  
**Status:** Implemented and verified  
**Last updated:** 2026-08-15  
**Depends on:** P1-007 cloud schema, P1-008 scoped repositories, and P1-010 RBAC/audit

## 1. Purpose and boundary

P1-011 establishes the cloud boundary for triggered evidence bytes. It provides
private encrypted object storage, immutable tenant-scoped manifests, exact
upload verification, authorized playback grants, fixed retention authority, and
a forward-only deletion lifecycle. It does not upload continuous footage.

Only two object kinds exist in Phase 1:

- `EVENT_CLIP`: a bounded `video/mp4` clip produced because a rule triggered;
- `SETUP_SNAPSHOT`: a bounded JPEG or PNG explicitly requested for camera and
  zone setup.

There is no generic filename upload or continuous-video object kind. The object
foundation is independent of whether the source was a recorded test clip or a
future continuous RTSP session: future live operation still uploads only the
bounded evidence created by a trigger.

P1-011 intentionally does not add an agent-facing HTTP endpoint, agent
credentials, outbox delivery, or a retention-policy editor. P1-021 owns agent
authentication, P1-029 through P1-031 own idempotent edge/cloud delivery and
acknowledgement, and P1-039 owns due-deletion execution and reconciliation.

## 2. Storage topology

Each environment receives one Amazon S3 Standard bucket and one customer-
managed symmetric KMS key. Phase 1 does not multiply buckets or keys per
customer.

The CDK construct enforces:

- every S3 public-access block;
- bucket-owner-enforced object ownership;
- TLS-only S3 access;
- S3 Versioning;
- SSE-KMS with S3 Bucket Keys;
- annual KMS key rotation;
- 30-day current and noncurrent evidence lifecycle rules;
- expired delete-marker removal; and
- incomplete multipart-upload abortion after one day.

Pilot resources are retained if the stack is removed. Development and test
resources use destructive removal policies, but a nonempty versioned bucket
must still be emptied by the controlled environment-cleanup process before
stack destruction. The construct exposes its bucket and key to later
ticket-owned service roles without coupling domain code to CDK.

S3 lifecycle is a defense-in-depth cleanup mechanism and runs asynchronously.
The PostgreSQL manifest is the application authority: playback stops at the
30-day object deadline, and P1-039 will delete and confirm the exact S3 version.
The lifecycle rules also clean up current versions, noncurrent versions, delete
markers, and interrupted multipart uploads that could otherwise survive an
application failure.

## 3. Immutable identity and manifest authority

The server generates an opaque evidence ID and derives the only valid object
key shape:

```text
evidence/v1/{organization_id}/{facility_id}/{camera_id}/{evidence_id}
```

Customer names, filenames, URLs, and free text never enter the key. Both the
PostgreSQL constraints and low-level S3 signer validate this namespace. A
future caller error therefore cannot mint a signed grant for an arbitrary key.

An evidence manifest records:

- exact organization, facility, and camera ownership;
- object kind, opaque key, media type, byte size, and lowercase SHA-256;
- `PENDING`, `VERIFIED`, or explicit P1-031 `FAILED` verification state;
- the one verified S3 version ID and verification timestamp;
- the 30-day object and 12-calendar-month metadata deadlines; and
- forward-only deletion state and bounded failure code.

Composite foreign keys reject a camera from another facility or tenant. Object
identity, ownership, expected bytes, retention deadlines, and verified version
are immutable. PostgreSQL rejects deletion of a manifest before its metadata
deadline or before its object lifecycle is `DELETED`.

Each organization receives the same immutable `FIXED_PHASE_1` policy: event
clips and setup snapshots remain application-accessible for 30 days and their
metadata remains for 12 calendar months. There is no repository method or API
for customer overrides.

## 4. Upload and exact-version verification

The internal evidence service creates the manifest before returning a
presigned upload. The grant defaults to five minutes and configuration is
bounded to 60–900 seconds. It is valid only for `PUT` to the exact opaque key
and signs all of the following:

- content length and media type;
- SHA-256 checksum;
- evidence identity and expected-size/checksum metadata; and
- SSE-KMS mode and the environment key ARN.

The URL is never stored in PostgreSQL, included in object representations, or
placed in audit payloads. Custom object endpoints are accepted only as explicit
loopback-IP HTTP seams for local tests; deployed AWS clients use normal TLS S3
endpoints and SigV4.

After upload, the service inspects the caller-supplied exact S3 version with
checksum mode enabled. PostgreSQL changes from `PENDING` to `VERIFIED` only if
the returned version, content length, media type, independently verified S3
checksum, immutable metadata, SSE mode, and KMS key all match. Any mismatch
leaves the manifest pending. Re-verifying the same version is idempotent;
attempting to substitute another version conflicts.

The service currently receives an already-derived `FacilityScope` and is not
published as an unauthenticated endpoint. P1-021 and the synchronization lane
must derive that scope from the authenticated installation before calling it;
browser, agent, or request-body scope is never authoritative.

## 5. Authorized playback

Playback composes the P1-010 protected-action executor with `evidence.read`.
The service rechecks the current internal user, membership, role, exact
facility, manifest state, and retention deadline in one transaction. It returns
a short-lived `GET` grant only for the immutable verified S3 version.

An allowed grant and its secret-safe audit record commit atomically. If audit
persistence fails, no URL is returned. The audit contains only the opaque
evidence ID and never the presigned URL. Foreign-tenant, missing, unverified,
expired, deleting, or deleted evidence receives a bounded non-disclosing
failure.

## 6. Deletion lifecycle

The durable object lifecycle is:

```text
RETAINED -> DUE -> DELETING -> DELETED
                         \-> FAILED -> DELETING
```

PostgreSQL rejects skipped or backward transitions and refuses `DUE` before the
object retention deadline. Failure state stores only a bounded machine code,
not provider responses or credentials. Metadata cannot be purged until 12
months have elapsed and the object is confirmed `DELETED`.

P1-011 defines and enforces this state machine; it does not schedule deletion.
P1-039 will claim due records, delete the exact S3 version, retry bounded
failures, reconcile S3/PostgreSQL disagreement, and finally remove expired
metadata. That separation avoids embedding a partial worker in the storage
foundation while preserving the final lifecycle contract now.

## 7. Failure behavior

Provider exceptions are translated to bounded object-storage errors without
bucket names, keys, signatures, or AWS response bodies. A missing exact version
is distinct from temporary provider unavailability. Malformed configuration,
unsafe endpoints, region/KMS partition mismatch, unsafe object keys, unknown
media, oversized objects, and noncanonical checksums fail before signing.

Manifest registration and grant creation share one database transaction. A
signing failure rolls registration back, and a database commit failure prevents
the grant from being returned. S3 verification happens before the short
transaction that marks the exact version verified, avoiding a network call
while holding a database connection.

## 8. Verification evidence

Automated checks cover:

- synthesized CDK properties for public blocks, ownership, TLS, versioning,
  KMS, Bucket Keys, and every required lifecycle case;
- fresh and stepwise PostgreSQL migration, migration concurrency/rollback, and
  canonical SQLAlchemy metadata parity;
- exact tenant/camera ownership and opaque object keys;
- unknown/continuous kinds and malformed media, size, checksum, endpoint, and
  KMS configuration;
- mismatch matrices for version, size, media type, checksum, metadata,
  encryption, and KMS key;
- same-version idempotency and conflicting-version refusal;
- current-state authorized, exact-version, audited playback and cross-tenant
  denial;
- fixed-policy immutability, forward-only deletion, and premature metadata
  deletion refusal; and
- a real local-emulator cycle from presigned PUT through exact-version
  verification and playback, plus unauthenticated object denial.

Moto does not return S3's checksum field on `HEAD` even when a signed upload
contains the checksum. The provider-bound test uses a test-only adapter that
computes this one missing value from the same exact emulated object version.
Production remains fail-closed and requires S3's `ChecksumSHA256` response.
