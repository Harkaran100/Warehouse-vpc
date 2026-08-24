# P2-005 — Camera Setup Operations

**Ticket:** P2-005 — Add scoped source-test and setup-snapshot cloud operations
**Status:** Implemented locally; P2-014 owns authenticated edge polling and execution.

## Purpose

This is the cloud ledger for the two finite actions a Site Administrator may
ask an already-paired edge installation to perform for one camera:

1. a bounded source test; and
2. one explicit setup snapshot after a fresh successful source test.

It is deliberately not a remote-command channel. The browser can create,
read, retry, and cancel a deferred operation, but cannot open a source, obtain
a credential, receive media bytes, or call an edge execution endpoint.

## Durable constraints

- Each request is bound to the exact organization, facility, paired
  installation, site agent, camera, active credential revision, and requesting
  user.
- An opaque operation ID makes response-loss retries replay the original
  receipt; a different use of that ID is rejected.
- Only one `PENDING` setup operation may exist for a camera. Requests expire
  after ten minutes and may be cancelled before an edge reports a result.
- A snapshot request requires a successful, still-fresh source-test receipt
  for the same exact camera scope and credential revision.
- A successful snapshot result accepts only an existing verified
  `SETUP_SNAPSHOT` evidence manifest. The ledger stores its evidence ID only.
- Persisted request/result documents are the P2-004 safe contracts. They have
  no RTSP value, secret or secret-provider reference, source URL, media URL,
  frame, frame byte payload, filename, or continuous-video reference.

## Ownership boundary

P2-005 provides the transaction used to persist an already-authenticated edge
result, but deliberately exposes no result-ingest route. P2-014 must first
authenticate the paired edge agent, validate the delivered contract envelope,
and then call that internal transaction. This separation prevents the new
human API from becoming a direct camera-control or result-submission path.

## Verification

`tests/phase2/cloud/test_camera_setup_operations.py` runs against a disposable
schema in the P2-003 local Docker PostgreSQL environment. It covers authorized
idempotency, expiry, cancellation/read scope enforcement, safe source facts,
fresh-source gating, verified evidence gating, audit records, and the
secret-/media-free human routes.
