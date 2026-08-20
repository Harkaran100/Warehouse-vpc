# Phase 1 Agent and Camera Setup UI

**Ticket:** P1-037  
**Status:** Implemented and verified locally  
**Last updated:** 2026-08-20  
**Depends on:** P1-019–P1-022, P1-026–P1-028, P1-036

## 1. Purpose and boundary

P1-037 makes the already implemented Phase 1 pairing and RTSP-credential
services usable by an authorized facility administrator. It adds no new
pairing protocol, certificate issuer, Secret Manager store, edge storage,
camera schedule, camera connection probe, setup image, stream, or browser
authorization model.

The static browser uses the P1-036 generated human API client. FastAPI derives
the exact organization/facility scope from the protected request path and
re-evaluates the signed-in user's PostgreSQL authority for every operation.
The browser's selected organization and facility are presentation choices,
never authority.

## 2. User flow

1. An Organization or Site Administrator selects an already authorized
   facility.
2. They create a durable logical site agent and receive its opaque ID.
3. They create a high-entropy enrollment challenge for that agent. The browser
   displays it once, with its 15-minute expiry, so the administrator can enter
   it into the unpaired edge installation.
4. After the installation submits its public CSR, the browser shows only its
   pending installation ID and expiry. The administrator explicitly confirms
   the intended binding; P1-019/P1-022 issue and activate the certificate.
5. They register camera metadata: display name, facility-local IANA time zone,
   optional frame dimensions, and the server-owned initial `REGISTERED`
   lifecycle status.
6. They enter an RTSP URI and username hint once. Subsequent state is limited
   to credential ID, version, username hint, and rotation timestamp. A later
   write replaces the credential; a browser confirmation precedes revocation.

Camera schedules remain immutable location-profile/configuration content, as
established in Phase 0; P1-037 does not create a competing camera schedule.
P1-037 also does not claim the camera is reachable/decodable. Live source
testing and setup snapshots require the later live-camera work.

## 3. Human API surface

All routes are in the existing checked-in `human-api-v1` artifact and require
the normal Cognito access-token/authoritative PostgreSQL path:

| Operation | Authority | Response boundary |
|---|---|---|
| `GET .../setup` | `camera.read` and `site-agent.read` | Camera metadata, paired-installation state, challenge status/expiry, and active credential metadata only. |
| `POST .../site-agents` | `site-agent.create` | One logical site-agent record. |
| `POST .../site-agents/{id}/pairing-challenges` | `pairing.create` | The one-time challenge and expiry only. |
| `POST .../agent-installations/{id}/confirm` | `pairing.confirm` | Paired installation ID/state only. |
| `POST .../cameras` | `camera.create` | Non-secret camera metadata only. |
| Existing credential create/replace/revoke routes | `credential.create`, `credential.replace`, `credential.revoke` | Safe masked metadata or empty success only. |

The overview projection deliberately excludes challenge digests/plaintext,
CSRs, certificates, certificate principals/ARNs, control endpoints, RTSP URI,
RTSP username/password, Secret Manager references/versions, and provider
errors. Pairing confirmation similarly filters all certificate material before
the response reaches the browser.

The enrollment challenge is an intentional, short-lived bearer value that an
authorized administrator must see once to complete pairing. It is not an RTSP
secret. It is never saved to browser storage, URLs, logs, API read models, or
later rendered setup status. Refreshing, hiding it, navigating away, or
signing out removes it from application memory; a fresh challenge is required
when it is no longer available or has expired.

## 4. Reused authority and audit boundaries

`FacilitySetupService` uses the existing scoped repositories and P1-010
protected-action executor for camera/site-agent creation. It delegates
challenge creation and confirmation unchanged to `PairingChallengeService`,
and credential write/replacement/revocation unchanged to
`CameraCredentialService`. The service does not read the credential provider
or add an unscoped transaction.

Created camera and site-agent opaque IDs are allocated before their atomic
mutation so their audit target is truthful. User-entered display names, time
zones, RTSP URI, and username/password are not copied into audit payloads.
Credential metadata listing uses the existing `camera.read` safe-metadata
boundary rather than a new database query that could expose provider fields.

P1-037 supplies the explicit browser confirmation for credential revocation
required by this setup flow. P1-038 remains responsible for the broader
operations surface: agent trust revocation, configuration/health/audit views,
and a consolidated view of resulting lifecycle state.

## 5. Verification and operational follow-up

Local/Docker coverage verifies current facility authority, cross-tenant denial,
atomic camera/site-agent audit records, pairing-status projection without
challenge plaintext, one-time challenge response behavior, and certificate
non-disclosure from confirmation. Browser/static checks verify the generated
client, no Node server route, ephemeral Cognito token storage, password-type
RTSP entry, credential replacement, and explicit pairing/revocation prompts.

The P1-019/P1-022 AWS IoT certificate issuance and P1-026 Secrets Manager
delivery retain their existing real-AWS pilot validation prerequisites. P1-037
does not make a local emulator claim for either provider.
