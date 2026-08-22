# Phase 1 Security Verification

**Ticket:** P1-041
**Status:** Implemented and verified locally

P1-041 is the serial security gate after P1-040 and before the supported-host
end-to-end gate. It introduces no product authority, deployment, or data flow.
It makes the approved P1-005 security matrix executable as one reproducible
command, with the same mandatory run-scoped Docker environment used for the
durable cloud boundary tests.

Run it with the identifier printed by `make phase1-env`:

```text
make test-phase1-security RUN_ID=<validated-run-id>
```

The command first runs `test-phase1-failure`, so all cloud, edge, contract,
shared, web, and infrastructure tests execute against the run-scoped PostgreSQL
and AWS emulator rather than silently skipping cloud authorization, object, or
retention coverage. It then runs fresh locked Python and Node dependency audits,
the repository canary/self-test scan, generated-artifact scan after build and
synthesis, and CI workflow security checks. Verify and remove the environment
with `make phase1-env-verify RUN_ID=<validated-run-id>` and
`make phase1-env-clean RUN_ID=<validated-run-id>`.

Before executing the suites, the gate removes only prior generated JUnit XML
reports under `build/reports`. Those reports are themselves scan inputs; keeping
an unrelated failed run could both retain transient test credentials and make a
fresh result depend on stale output. Source, fixtures, and any non-XML artifact
are not removed.

## Control evidence

Feature-owned adversarial tests remain the evidence source; this gate does not
duplicate controls or create a parallel security implementation.

| Matrix areas | Representative evidence | Required result |
|---|---|---|
| `AUTH-01`–`AUTH-05`, `PAIR-01`–`PAIR-06`, `HLT-01`–`HLT-02` | invitation/role/session and tenant-scope denial tests; pairing lockout and lifecycle tests; authenticated agent replay, forged, revoked, and cross-facility tests; health scope/order tests | No substituted identifier, stale authority, replay, revoked identity, or forged scope can perform an effect or disclose protected detail. |
| `SEC-01`–`SEC-04`, `OPS-02`–`OPS-03` | browser/API secret-boundary coverage; protected local credential lifecycle tests; runtime canary traversal of every `OutputChannel`, including `EXPORT`; dependency, secret, generated-artifact, and CI scans | Plaintext and synthetic canaries occur in no permitted output or artifact. Dependencies and workflows have no unaddressed security finding. |
| `SYNC-01`–`SYNC-05`, `DATA-01`–`DATA-03` | evidence-object tests for opaque scoped keys, MIME/size/checksum/version validation, cross-scope denial, short grants, and access audit; retention and path-containment tests | Only bounded event evidence can be registered or granted; `CONTINUOUS_VIDEO` is not a valid object kind and cannot obtain a route, manifest, or grant. Object access is exact-scope and audited. |
| `OPS-01`, `OPS-04`, `PRIV-01` | hostile-metadata, migration/cleanup containment, synthetic-fixture and no-training-path tests | Metadata causes no outbound fetch, maintenance cannot broaden scope, and Phase 1 retains no training or real-customer-footage path. |

The security matrix is authoritative for the full threat-to-test mapping. This
document names the composed evidence so a gate result cannot be mistaken for a
new security architecture.

## Finding disposition

| ID | Component and exposure | Product risk | Disposition | Owner / review | Evidence and status |
|---|---|---|---|---|---|
| `P1-041-001` | Generated JUnit report handling. A stale, ignored local cloud-test failure report retained a temporary isolated-database credential in a traceback, causing the generated-artifact scan to fail. It was not tracked, deployed, customer data, or production authority. | Low: local transient artifact only; no repository or generated deployment artifact exposure. | The gate removes only prior `build/reports/*.xml` files before creating and scanning the current run's reports. No scanner allowlist or test suppression was added. | Platform engineering; recheck at P1-043 closeout. | `make test-phase1-security RUN_ID=<validated-run-id>`; resolved — fresh repository and generated-artifact scans passed. |

No Critical or High product-risk finding is open, and no exception was accepted.
Any future finding must follow the P1-005 record format: stable ID, component,
severity and exposure, remediation or compensating control, owner, review date,
exact command, and status. Critical and High findings block this gate; a Medium
or Low exception requires explicit founder approval.

Raw dependency and secret-scan output is intentionally not committed. It is
transient build evidence and could create an unnecessary environment or secret
surface; the final P1-043 closeout record owns its tool/version, completion
time, commit, result, and retained CI artifact reference.
