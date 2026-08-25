# P2-010 — Protected live-source boundary

**Status:** Implemented locally; P2-011 owns continuous-session behavior and
P2-014 owns command transport, durable setup receipt delivery, and setup
serialization.

## Purpose and boundary

P2-010 turns the Phase 1 credential delivery and local-secret storage path into
the sole input for a bounded edge-side source test. It is not a camera service,
browser endpoint, discovery system, proxy, monitoring loop, or recording path.
The boundary opens a source only through an injected connector, samples a fixed
small number of decoded-frame facts, returns the safe P2-004 receipt, and
always cooperatively closes the source.

The connector receives a credential-bearing connection value only in process
memory. The boundary does not persist, log, expose, or put it in an exception,
diagnostic, metric, browser state, or command line.

## Admission policy

The first-slice policy implements HD2-001 as follows:

- exactly RTSP, with TCP selected by the connector contract;
- a credential payload is valid only when it is the expected canonical
  protected-secret document containing one URI field;
- URI queries, fragments, localhost, absent credentials, unsupported schemes,
  and unapproved ports are rejected before opening a connector;
- ports `554` and `8554` are explicitly allowed to accommodate the controlled
  lab stream while retaining a narrow non-proxy surface;
- DNS or literal targets must resolve only to RFC1918 IPv4 or IPv6 ULA
  addresses; loopback, link-local, public, multicast, special-purpose, and
  mixed answer sets are rejected;
- the resolver is called again immediately before connection construction and
  a changed answer set is rejected; the connection value uses the chosen
  pinned address; and
- the connector must report that same peer address. A different peer is a safe
  unavailable result, not a redirect to follow.

The adapter contract has no discovery, redirect, generic URL fetch, proxy, or
audio control surface. It requires H.264 and zero audio tracks before sampling.

## Bounded source test

The source test first verifies that the request scope, paired installation,
camera, credential ID, and credential version match current local metadata.
It uses a five-second open budget, a two-second per-frame decode budget, and a
fixed twelve-frame sample. It returns only frame dimensions, H.264, sample
count, and cadence; frame bytes never cross the boundary. Successful facts are
fresh for at most five minutes and never past the request expiry. Authentication,
decoder, unavailable, and expiry failures map only to the allowlisted P2-004
safe diagnostic codes.

The current implementation intentionally supplies no production camera
connector: P2-010 requires fake resolver/connector tests and must not open a
real source. P2-011/P2-028 must provide and verify the supported-host connector
without weakening this admission contract.

## Verification

Synthetic tests cover scope/current-secret admission, malformed URI and
unapproved port rejection before any open, public address rejection, DNS and
peer substitution, H.264/no-audio enforcement, authentication and decoder
failure redaction, bounded sampling/timeouts, cooperative close, expiry, and
SQLite/result canary scans. No real endpoint, credential, or footage is used.
