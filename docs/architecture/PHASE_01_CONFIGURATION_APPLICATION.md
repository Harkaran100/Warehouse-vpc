# Phase 1 Transactional Edge Configuration Application

**Implements:** P1-024
**Depends on:** P1-014, P1-022, P1-023
**Status:** Implemented and verified

## Purpose and boundary

P1-024 turns P1-023's immutable, cloud-published desired configuration into
one safe active edge configuration. A paired installation polls over the
existing P1-021 mutual-TLS trust channel, advertises its current execution
support and active bundle identity, and receives either `NO_CHANGE`, one
immutable bundle, or a safe `UPGRADE_REQUIRED` result.

This ticket does not acknowledge configuration status to the cloud, project
delivery/application state into the UI, implement rollback selection, deliver
credentials, or open an RTSP stream. Those responsibilities remain with
P1-025, P1-026–P1-028, and Phase 2 respectively.

## Typed control contracts

The registered contracts are:

- `configuration.poll`, edge to cloud, with current active bundle ID/content
  digest (when any), correlation ID, and the current agent capability
  advertisement;
- `configuration.poll_result`, cloud to edge, bound to the request message ID;
  and
- `configuration.bundle`, the immutable P1-023 document carried by a bundle
  result.

The cloud compares the selected bundle's schema range and required capabilities
with the advertisement on this authenticated request. It never treats a
historical enrollment advertisement as current capability. Unsupported schema
or capability produces `UPGRADE_REQUIRED` with the existing fixed safe error
and `preserve_active_configuration=true`; it contains no bundle.

The delivery includes a SHA-256 digest of the complete canonical bundle in
addition to the bundle's own draft-content digest. The edge verifies both the
outer canonical envelope and these two nested integrity boundaries.

## Cloud selection

`ConfigurationPollingService` calls the P1-021 certificate/scope/replay gate
before reading the selected immutable `PUBLISHED` bundle for the authoritative
installation scope. A request with the exact selected active ID and content
digest receives `NO_CHANGE`. Otherwise, a currently compatible bundle is
returned, or a safe upgrade-required result is returned. Polling writes no
configuration status record: P1-025 owns acknowledgement and cloud projection,
so a lost response can be retried against immutable history without creating a
second bundle or incorrectly claiming application.

The edge-facing `ConfigurationPollTransport` is deliberately a narrow
outbound MQTT boundary. The local test transport exercises the same typed
messages; deployment-specific MQTT publish/subscribe composition remains bound
to the existing per-installation P1-021 topics and requires real AWS IoT mTLS
validation before pilot use.

## Edge validation and atomic apply

Only a locally `PAIRED` installation with a complete, immutable local scope can
poll. Before changing SQLite, the edge validates:

1. response contract, request-message binding, and exact installation scope;
2. canonical bundle digest and the bundle's canonical draft-content digest;
3. advertised bundle schema range and required capabilities again at the edge;
4. paired local installation coordinates; and
5. every referenced camera and already-received credential in local scope.

The same SQLite `BEGIN IMMEDIATE` transaction then inserts a new immutable
bundle (or verifies its exact existing canonical history), creates or updates
the active/previous pointer, runs foreign-key validation, and commits. A
process interruption before commit rolls back both history insertion and
pointer change. After restart, the active pointer is joined back to stored
canonical bytes, re-parsed as the strict bundle contract, and verified against
its stored complete-bundle digest before its ID/content digest is advertised.

No application path opens an RTSP source. Credential references can only be
validated once P1-027 has marked the corresponding local credential receipt as
available; P1-023 currently publishes only empty credential lists until that
lane exists.

## Failure behaviour and verification

Malformed/tampered delivery, wrong scope, unsupported schema/capability, and
missing local references return only fixed safe error codes and leave the prior
active pointer unchanged. Transport unavailability is retryable and also leaves
local state untouched. A durable identity conflict or corrupted local history
blocks application instead of overwriting it.

Focused tests cover cloud selection, broker-derived authentication denial,
compatible/no-change convergence, exact digest restart recovery, tamper, wrong
scope, unsupported schema, unavailable reference, first-apply crash, and
replacement crash with the complete prior bundle retained. Docker-backed
PostgreSQL verifies cloud selection and the existing P1-021 trust gate; SQLite
fault injection verifies the local transaction boundary.

Before pilot use, the documented AWS integration environment must prove the
deployed per-installation mTLS MQTT client, IoT rule/Lambda response
composition, and response-topic isolation with real certificates. This is an
operational deployment prerequisite, not a local code-recovery defect.
