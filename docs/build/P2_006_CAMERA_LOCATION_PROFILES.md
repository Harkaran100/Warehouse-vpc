# P2-006 — Camera Location Profiles

**Ticket:** P2-006 — Add immutable camera location profiles and zone validation
**Status:** Implemented locally; P2-020 owns the browser drawing interaction.

## Purpose

This ticket records the camera-specific, frame-aware safety geometry that later
live configuration will select.  It turns the already-verified P2-005 setup
facts into an immutable history of named W-SAF-004 zones without adding any
browser video, source connection, credential, or media path.

## Durable constraints

- A revision is bound to one exact organization, facility, camera, successful
  still-fresh source test, successful setup snapshot operation, and verified
  `SETUP_SNAPSHOT` evidence manifest.
- The recorded frame dimensions come from that source-test receipt.  Polygon
  coordinates are finite, have at least three points, lie in that exact frame,
  have non-zero area, and pass the established Phase 0 non-self-intersection
  geometry validation.
- Zone identifiers and case-insensitive, whitespace-normalized names are
  unique.  The safe semantic document requires the `W-SAF-004` template and is
  canonically SHA-256 identified.
- There is no update or delete operation.  A changed profile creates a later
  immutable version under the same camera profile identity; historical
  revisions remain scope-authorized reads.  A different resolution must use a
  new source test, new snapshot, and a new revision—nothing rescales an old
  polygon.
- The cloud persists only opaque provenance identities, dimensions, semantic
  zones, canonical digest, and administrator identity.  It persists no RTSP
  value, secret/provider reference, source/media URL, frame bytes, or preview.

## Ownership boundary

The human API can create and read immutable profile receipts only.  It cannot
draw zones, receive a snapshot, upload a frame, connect to a camera, or change
an existing revision.  P2-020 will provide the authorized drawing workflow;
P2-007 will select a verified immutable profile for live-shadow configuration.

## Verification

`tests/phase2/cloud/test_location_profiles.py` uses the P2-003 disposable
Docker PostgreSQL environment.  It covers the setup-evidence provenance chain,
authorization and facility isolation, exact frame bounds, self-intersection,
freshness, stable identity and immutable versions, concurrent creation,
append-only audit, migration compatibility, and the secret-/media-free API
surface.  The existing Phase 1 migration tests also advance through the new
forward-only migration head.
