# Phase 1 Evidence Identities and Immutable Manifests

**Implements:** P1-029
**Depends on:** P1-003, P1-004, P1-011, P1-015, and P1-022
**Governing decisions:** TD-004, TD-005, and the identity and delivery-retry contract

## Boundary

P1-029 finalizes the immutable vocabulary used to synchronize a triggered
event and its evidence. It does not open an agent upload route, grant object
storage access, upload bytes, or acknowledge a completed object; those
boundaries remain P1-030 through P1-032.

The existing P1-015 adapter creates the durable edge `event_id`, `evidence_id`,
and `outbox_item_id` before transport. These IDs remain stable through every
retry. The cloud must validate and retain that identity, never substitute a
new one after an ambiguous response.

## Contracts and identity

The version-1 `event.lifecycle`, `evidence.manifest`, and
`evidence.upload_completion` contracts are authenticated agent contracts. They
use an installation-scoped envelope and a durable outbox operation identity.
They carry no file path, filename, object URL, credential, or evidence bytes.

An event lifecycle has exactly one source identity: a recorded-upload
`source_asset_id` in Phase 1 or a future `stream_session_id`, never both. Its
transition version is positive and P1-030 will use it to reject conflicting or
backward lifecycle updates.

An evidence manifest binds one immutable `evidence_id` and artifact version to
the event, producing processing run, configuration ID and canonical digest when
one was active, source/session identity, object kind, MIME type, bounded size,
SHA-256, capture result, and optional complete media timing. Changed bytes are
not a replacement: they receive a new evidence ID and artifact version while
the earlier manifest remains auditable.

Only two Phase 1 object kinds are eligible for cloud byte delivery:

- `EVENT_CLIP`: bounded `video/mp4` evidence produced by a trigger.
- `SETUP_SNAPSHOT`: bounded `image/jpeg` or `image/png` evidence explicitly
  requested for setup.

The P1-015 edge adapter also preserves overlay, procedure, and location-profile
snapshots as local traceability records. They do not create a generic object
upload capability and are not cloud byte kinds in Phase 1.

## Cloud persistence

The forward-only `p1_029_001` migration extends the P1-011
`evidence_manifests` table with immutable synchronization provenance:
event/install/run/configuration identities, source-or-session identity,
artifact version, capture state, and media timing. A database check permits
either a complete P1-029 traceability set or the all-null provenance used by
pre-existing P1-011 internal-only manifests; mixed partial rows are rejected.
The paired installation reference, object identity, and all provenance fields
are immutable. An event-scope index supports the later event projection and
review paths.

This compatibility shape is intentional: P1-011 supplied an internal
server-created manifest service before an agent synchronization route existed.
P1-031 will require the complete P1-029 contract before it grants an agent
upload or accepts completion; it will not use the legacy incomplete form for
agent-originated data. P1-030 now owns the authenticated event projection and
durable lifecycle acknowledgement; P1-031 uses that event boundary before
authorizing evidence-object delivery.

## Failure and security behavior

- A source/session mismatch, unsupported media, oversized object, incomplete
  timing pair, unsafe ID, or invalid digest is rejected before transport.
- The authenticated installation, not a payload tenant value, will determine
  authority in P1-030 and P1-031. Payload scope is validation material only.
- Object keys remain cloud-generated opaque keys from P1-011. Edge-relative
  paths stay local and never enter the network manifest.
- A lost response retries the same `outbox_item_id`, evidence ID, canonical
  payload, and digest. P1-030 persists the first acknowledgement atomically;
  P1-032 performs the retry and quarantine policy.
- Phase 1 remains recorded/synthetic triggered evidence only. It does not
  enable RTSP ingestion, continuous video transfer, or review UI.

## Verification

Focused contract tests prove registration, source/session exclusivity, MIME and
size bounds, timing order, and malformed traceability rejection. PostgreSQL
migration tests prove fresh/stepwise upgrade, concurrent migration safety,
metadata parity, forward-only behavior, and the new P1-029 revision.

The current macOS development checkout still requires the documented full
`chflags nohidden` repair for the editable virtualenv. The managed host used
for this ticket continued to report that path hidden after the repair, so the
Docker-backed migration suite was executed with an explicit temporary source
path. This is a host filesystem issue, not a product runtime fallback; CI and
future Linux/CUDA deployments use normal reproducible installs.
