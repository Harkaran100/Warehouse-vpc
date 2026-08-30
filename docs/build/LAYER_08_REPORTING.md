# Layer 8 — Reporting

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.3
**Date:** 2026-08-07
**Status:** Phase 0 audit complete — verified 2026-08-07
**Spec refs:** FR-090 (distinguish OBSERVED, CALCULATED, ESTIMATED),
NFR-006 (configuration-scoped metrics), NFR-007 (do not mix unreviewed or
unjudgeable events with reviewed ground truth). The full FR-088 analytics
requirement is assigned to Roadmap Phase 11; v1 implements only scoped event
counts and review-quality metrics.

## 1. Purpose and v1 boundary

Layer 8 reads the Layer 7 SQLite database and reports the health and measured
precision of the shadow-mode pipeline. The v1 report is an all-time snapshot,
split by exact camera, procedure version/hash, and location-profile
ID/version/hash. Every scope carries the same UTC `generated_at` timestamp,
identifying the database snapshot represented by that reporting run. The v1
report does not report recall, financial impact, event-frequency time series,
duration distributions, or estimated values.

The report must not hide an activated event because its evidence is unfinished
or failed. It also must not treat an unreviewable or unjudgeable event as a
false positive.

## 2. Statement types

- **OBSERVED:** counts read from persisted event/evidence/review rows.
- **CALCULATED:** values derived from observed counts using the formulas below.
- **ESTIMATED:** not produced in v1.

## 3. Current report contract

### Configuration scope

Each `ShadowReport` is scoped by:

- camera ID;
- procedure ID, version, and content hash;
- location-profile ID, version, and content hash.

`Reporter.compute_all()` returns every scope. `Reporter.compute()` returns a
single scope and refuses to combine multiple scopes. A fully absent legacy
profile identity remains explicitly unavailable. A partially populated profile
identity is corrupt traceability and causes a descriptive reporting error.

### Observed event and evidence counts

- `total_fired`: every persisted event identity, irrespective of evidence state.
- `review_eligible`: events whose evidence is `COMPLETE` or `TRUNCATED`.
- `awaiting_evidence`: events whose evidence remains `CAPTURING`.
- `evidence_failed`: events whose evidence is `FAILED`.
- `evidence_complete`: review-eligible events with a complete policy clip.
- `evidence_truncated`: review-eligible events whose clip ended early.
- `observation_lost`: events for which the real-world resolution was not
  observed.

Required reconciliation:

```text
total_fired = review_eligible + awaiting_evidence + evidence_failed
review_eligible = evidence_complete + evidence_truncated
```

### Observed review counts

- `reviewed`: review-eligible events with one valid review label.
- `correct`: labels whose primary value is `CORRECT`.
- `incorrect`: labels whose primary value is `INCORRECT`.
- `not_observable`, `wrong_boundary`, `valid_exception`, and `model_error`:
  structured cause counts.

Raw legacy rows are validated against the Layer 7 `ReviewLabel` contract before
any metric is returned. Unsupported enums, invalid primary/cause combinations,
missing notes, invalid reviewer/timestamp data, orphan labels, labels attached
to non-reviewable evidence, and duplicate labels stop the report with a
descriptive integrity error.

### Calculated review metrics

```text
unreviewed_eligible = review_eligible - reviewed
judged_false_positives = incorrect - not_observable
judged = correct + judged_false_positives
precision = correct / judged
```

Precision is `None` when `judged == 0`. `NOT_OBSERVABLE` is reported as an
unjudgeable primary-incorrect label, not as a judged false positive. It is
excluded from the precision denominator because it provides no ground-truth
signal about model correctness.

## 4. Read-only database behavior

Reporting is a read-only operation:

- the database path must already exist and be a regular file;
- SQLite is opened with URI `mode=ro` and `PRAGMA query_only=ON`;
- Layer 8 never creates a typo path and never performs schema migration;
- the database must match the current Layer 7 schema version and contain the
  columns required by the report;
- an older database must be migrated explicitly through Layer 7 before it can
  be reported.

This separation prevents a reporting command from silently changing production
state or making an accidental empty database look like “no events.”

### Snapshot consistency and aggregation

`compute_all()` establishes one explicit SQLite read transaction. The snapshot
timestamp and every validation/count query therefore observe the same database
state even if the site agent advances an event concurrently. The transaction is
committed immediately after report construction so a report does not retain a
long-lived reader lock.

All camera/procedure/profile scopes are produced by one grouped aggregation
query. Layer 8 does not issue one event-table aggregation per scope, so query
count does not grow linearly with the number of configured cameras or versions.
Indexes for future date-window reporting will be selected against Phase 11 query
shapes and realistic retained datasets rather than added speculatively in v1.

## 5. CLI behavior

Run:

```bash
chflags nohidden .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth && .venv/bin/python scripts/report.py --db data/warehouse.db
```

The CLI prints `generated_at` and the all-data snapshot coverage in its header,
then prints observed lifecycle/review counts and calculated precision. It emits
explicit warnings when:

- evidence is still capturing;
- evidence failed;
- a reviewable clip is truncated;
- observation ended before a violation resolution was confirmed;
- review-eligible events remain unreviewed; or
- `NOT_OBSERVABLE` labels were excluded from precision.

Invalid paths, schemas, labels, or traceability exit non-zero with a descriptive
error rather than printing an empty or misleading report.

## 6. Verification

Layer 8 tests cover:

- empty, unreviewed, fully reviewed, partially reviewed, correct, incorrect,
  mixed, and all-`NOT_OBSERVABLE` datasets;
- each review cause and the precision/count invariants;
- complete, truncated, capturing, failed, and observation-lost event states;
- missing paths, read-only enforcement, and explicit schema migration;
- unsupported evidence states, malformed labels, labels on non-reviewable
  evidence, duplicate labels, and incomplete profile traceability;
- multiple profile versions remaining separate; and
- one grouped aggregation for multiple configuration scopes;
- a concurrent WAL writer becoming visible only to the next reporting snapshot;
- one shared, timezone-aware UTC `generated_at` value; and
- CLI disclosure of evidence-quality warnings.

Automated command:

```bash
chflags nohidden .venv/lib/python3.12/site-packages/_editable_impl_warehouse_vpc.pth && .venv/bin/python -m pytest tests/test_reporting.py -q
```

## 7. Formal analytics deferral

Phase 0 closes Layer 8 with an all-time, exact-configuration snapshot containing
event/evidence health, review coverage, cause breakdowns, and measured
precision. Phase 2 will expose this minimal scoped report in the one-camera web
vertical slice.

Selectable time windows, event-frequency series, duration distributions,
trends, comparable-period analysis, scheduled reports, and exports are Roadmap
Phase 11 — Operational Intelligence. Adding those metrics to the local Phase 0
CLI would prematurely define cloud analytics, retention, coverage-gap, and
cross-version comparison semantics.
