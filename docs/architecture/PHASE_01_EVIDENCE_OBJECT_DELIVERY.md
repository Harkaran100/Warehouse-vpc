# Phase 1 Bounded Evidence Object Delivery

**Implements:** P1-031
**Depends on:** P1-011, P1-029, and P1-030
**Governing decisions:** TD-004, TD-005, TD-013, and the identity and delivery-retry contract

## Boundary

P1-031 delivers one already-finalized Phase 1 evidence artifact to cloud object
storage. It accepts neither continuous video nor arbitrary filenames, paths,
keys, content types, sizes, or bucket credentials. It does not run the durable
edge dispatcher, backoff schedule, local quarantine, or retention deletion;
those remain P1-032 and P1-039 responsibilities.

The only agent-facing sequence is:

```text
authenticated evidence.manifest → durable PENDING manifest + receipt
                              → newly minted short-lived exact PUT grant
edge PUT to the one opaque S3 key
authenticated evidence.upload_completion → exact S3 version verification
                                         → VERIFIED or visible FAILED state
```

An event accepted by P1-030 starts `AWAITING_EVIDENCE`. It becomes `VERIFIED`
only after the expected object version is checked and committed. A permanent
object mismatch makes the artifact and its event evidence state `FAILED`; a
missing/partial object remains `PENDING` and retryable. A later, regenerated
artifact has a new evidence identity and may provide verified replacement
evidence without modifying an earlier failed or verified artifact.

## Authority, identity, and grants

The existing AWS IoT mTLS request gate derives the complete installation scope
from the paired certificate and broker topic. Payload scope is validated, never
trusted as authority. The manifest must match the existing event's immutable
installation, facility, camera, processing run, configuration, and source or
stream provenance.

The manifest's stable `outbox_item_id` is required to equal the envelope
operation identity. In one facility-scoped transaction P1-031 writes:

1. the camera-scoped shared idempotency receipt;
2. the complete immutable evidence manifest, using the edge-provided immutable
   evidence ID and cloud-derived opaque key; and
3. an append-only `evidence_delivery_receipts` entry holding the durable
   logical acknowledgement.

The key is always:

```text
evidence/v1/{organization_id}/{facility_id}/{camera_id}/{evidence_id}
```

The S3 adapter signs only this one PUT with the manifest's exact content
length, media type, SHA-256 checksum, bounded metadata, SSE-KMS key, and a
60–900 second expiry. It never gives the agent bucket credentials. Presigned
URLs are sensitive and expiry-bound, so they are neither logged nor stored in
PostgreSQL. An exact manifest replay returns the persisted PENDING
acknowledgement and a fresh grant for the same immutable key.

## Completion, state, and retries

`evidence.upload_completion` contains no bytes or object URL. It supplies the
stable completion outbox ID, evidence ID, and claimed object version. The cloud
performs an exact-version HEAD/metadata inspection and requires all of:

- expected opaque key and S3 version;
- declared byte size and allowlisted media type;
- SHA-256 checksum and the three signed metadata values;
- SSE-KMS with the environment's expected key; and
- the same authenticated installation/facility ownership as the manifest.

The successful transaction changes the manifest to `VERIFIED`, commits the
exact object version, advances the event evidence state, and creates the
append-only completion receipt. The completion result is emitted only after
that commit. An exact retry returns that durable result; changed operation,
scope, digest, camera, evidence, or version coordinates conflict safely.

A verification mismatch creates an immutable failed completion receipt and
changes the manifest/event evidence state to `FAILED`, but never emits a
success acknowledgement. A not-found object (including a wrong-key or partial
upload) does not create a completion receipt or failed state: it stays pending
for P1-032's retry policy. S3 unavailability is likewise retryable. Database
constraints and triggers prohibit modifying either verified or failed artifact
coordinates, changing an append-only delivery receipt, moving an event
lifecycle backwards, or regressing evidence status.

## Migration and verification

Forward-only revision `p1_031_001` adds the append-only delivery-receipt table,
extends evidence manifests with explicit failure coordinates, updates the
existing verification-transition guard, and extends the P1-030 event projection
to `AWAITING_EVIDENCE`, `VERIFIED`, and `FAILED` evidence states. It does not
alter event lifecycle identity or transition ordering.

Docker-backed PostgreSQL tests cover normal delivery, exact manifest and
completion retry, missing/wrong-key objects, wrong length/type/checksum/metadata,
camera and authenticated-scope substitution, receipt immutability, event-state
guards, fresh and stepwise migration, metadata parity, and the migration CLI.
P1-011's object-store tests continue to cover signed-header and AWS-emulator
composition. Real AWS S3/KMS/IAM wiring remains a documented pilot deployment
verification, not a local-code fallback.

On the current macOS host, use the repository's documented complete `chflags
nohidden` repair before local editable-environment work. Docker tests use the
isolated P1-006 environment and do not change the product's Linux/CUDA runtime
path.
