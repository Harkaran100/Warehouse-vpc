# Phase 1 Edge Installation Boundary

**Ticket:** P1-014
**Status:** Implemented — focused verification pending Phase 1 final gates
**Date:** 2026-08-16
**Depends on:** P1-012 edge operational schema; P1-013 edge supervisor

## Purpose

P1-014 gives one local edge installation an opaque, restart-stable identity and
prevents two supervisors from running that installation at the same time. It is
the local trust boundary that later pairing, device certificates, configuration,
RTSP credential delivery, and outbox work build upon. It deliberately does not
pair with the cloud, open an RTSP stream, generate a device certificate, or
store a reusable cloud user credential.

## State layout and identity

The recorded-video command bootstraps a private state root. By default it is
`.warehouse-vpc-edge` beside the specified Phase 0 review database; deployments
can set `--edge-state-dir` explicitly. The root contains only:

| Item | Purpose | Protection |
|---|---|---|
| `edge-operational.db` | P1-012 operational state and exactly one installation record | mode `0600`, non-symlink regular file |
| `edge-supervisor.lock` | OS-owned exclusive runtime lease | mode `0600`, non-symlink regular file |

The root is created with mode `0700`. Existing symlinked, non-directory,
group-writable, world-writable, or non-regular known paths are rejected before
the agent begins execution. Bootstrap holds the installation lease while it
opens the store, creates one `inst_…` record in `UNPAIRED` state if absent, and
then releases the bootstrap lease. Every later bootstrap must find exactly that
one valid record; it never creates a second local identity.

The runtime supervisor receives a fresh lease and holds it for its active
adapter lifetime. A competing invocation fails before the adapter begins. The
lease is owned by its file descriptor and is released by the OS if the process
crashes. If cooperative shutdown times out, the lease intentionally remains
held until the host process terminates, avoiding a second agent beginning work
while the first adapter might still be alive.

## Protected secret boundary

`LocalSecretStore` is a narrow replace/read/remove interface keyed by
installation ID and fixed purpose. The current macOS implementation uses the
native Security framework/Keychain interface; it does not send a secret through
a command-line argument or put secret bytes in SQLite, configuration, logs,
metrics, or ordinary files. The interface is intentionally portable so a later
Linux secure-store adapter can replace the platform implementation without
changing camera or configuration contracts.

P1-014 creates the boundary only. P1-020 stores the device credential after
pairing, and P1-027 stores the cloud-delivered RTSP credential. No P1-014
record contains a private key, certificate, RTSP password, or cloud user
credential.

## Reset boundary

Factory reset requires an explicit confirmation and is currently safe only for
an `UNPAIRED` installation. It removes all known local-secret references for
that installation (when a store is supplied), removes only the operational
database and its SQLite sidecars inside the validated state root, and creates a
new unpaired installation ID. It retains the protected root and lock path.

A paired, revoked, expired, or rotation-required installation is refused. Its
remote identity may still hold certificate authority, so P1-022 must first
revoke it and coordinate re-enrollment. This prevents a local deletion from
creating an apparently fresh installation while an old remote credential is
still usable.

## Verification and operational note

Focused tests cover repeated and competing bootstrap, cross-process leasing,
path/symlink/permission rejection, reset confirmation and pairing refusal,
scoped fake-Keychain replacement/removal, supervisor lease behavior, and CLI
startup refusal before the Phase 0 adapter is constructed. The normal Phase 1
and Phase 0 suites also exercise the unmodified recorded-video path through the
new bootstrap and runtime lease.

On the current development macOS account, Apple’s own minimal read-only
generic-password query returns `errSecParam` (`-50`) before this application
creates or accesses an item. The native binding is therefore unit-tested
through its replace/read/remove boundary, but a real Keychain round-trip must
be re-run after the host Keychain configuration is repaired. This is a local
host prerequisite, not a plaintext fallback: the agent must fail secret
operations rather than persist a secret elsewhere.

## Deferred work

- P1-015/P1-016: durable event/outbox state and recovery.
- P1-019/P1-020: cloud pairing and protected device-credential receipt.
- P1-021/P1-022: certificate authorization, revocation, reinstall, and paired
  factory reset.
- P1-027/P1-028: paired RTSP secret delivery and complete secret lifecycle.
