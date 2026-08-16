# Phase 1 Edge Outbox Adaptation

**Ticket:** P1-015
**Status:** Implemented — focused verification pending Phase 1 final gates
**Date:** 2026-08-16
**Depends on:** P1-003, P1-012, P1-013

## Purpose

P1-015 is the local durability bridge between the verified recorded-video v1
and later Phase 1 cloud synchronization. It reads an unchanged Phase 0 review
snapshot, maps its version-5 evidence records into the Phase 1 operational
store, and creates the required pending outbox work in the same SQLite
transaction. It does not contact AWS, pair an installation, upload an object,
retry a network request, or open an RTSP stream.

## Trust and scope boundary

Phase 0 camera IDs such as `sample` are not tenant-scoped Phase 1 `cam_…`
identities. The adapter therefore requires an explicit `Phase0ImportScope` that
maps one legacy camera name to an already provisioned opaque camera ID, paired
installation, organization, facility, and site-agent identity. It validates
those records inside the write transaction. An unpaired installation, missing
camera, different Phase 0 camera, or mismatched processing-run coordinates is
refused without creating sync-eligible state.

P1-020 pairing/configuration will create a real provisioned scope. P1-015 uses
synthetic/provisioned fixtures to prove the local data boundary now rather than
letting the unpaired recorded-video CLI impersonate a tenant.

## Mapping and atomicity

For each valid Phase 0 `EvidenceRecord`:

1. The adapter preserves the Phase 0 event, occurrence, processing-run, and
   recorded-upload source identities. It records the mapped Phase 1 scope and
   honest runtime-version metadata supplied by the caller.
2. It creates or advances the current operational-event snapshot with the
   Phase 0 append-only transition sequence as its monotonic transition version.
3. For terminal `COMPLETE` or `TRUNCATED` evidence, it verifies each local
   clip, overlay, procedure snapshot, and location-profile snapshot before
   creating one immutable evidence manifest per artifact.
4. It creates one `PENDING` event-lifecycle outbox operation and one `PENDING`
   evidence-manifest operation per finalized artifact. Payloads use canonical
   RFC 8785 JSON bytes and SHA-256 digests.

The processing-run, operational event, evidence manifests, and every required
outbox row commit or roll back together. A failure at any injection boundary
therefore leaves no event without its necessary outbox state and no outbox
reference to uncommitted state.

## Retry, lifecycle, and evidence rules

- Re-adapting exactly the same snapshot reuses the original evidence and outbox
  identities; it does not add duplicate work.
- A later transition of the same event advances the event state and creates one
  new lifecycle outbox operation while retaining all earlier immutable state.
- Independent processing runs remain independent, even when they have the same
  `source_asset_id` and configuration facts.
- Reusing one event transition version with changed canonical content is an
  integrity collision and is rejected. A changed already-versioned evidence
  artifact is also rejected rather than overwritten.
- Only recorded uploads are supported in P1-015. Stream sessions remain Phase 2
  work.
- Artifact paths must be regular, non-symlink files inside an explicit,
  non-symlink evidence root. The adapter rejects traversal, escape, absence,
  symlink components, and a file changed while its SHA-256 digest is calculated.

## Deferred work

- P1-016: restart recovery, corruption/resource diagnostics, and resuming
  retained pending work.
- P1-020: authenticated paired scope creation.
- P1-029–P1-032: cloud event registration, upload grants, digest verification,
  acknowledgement, retry execution, reconciliation, and quarantine transport.
- Phase 2: live RTSP source/session adaptation.
