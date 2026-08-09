# Layer 7 — Shadow Mode + Review

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.1
**Date:** 2026-08-04
**Status:** Implemented; Phase 0 verified 2026-08-07
**Spec refs:** FR-048 (shadow mode required before active), FR-049 (no alerts in shadow), FR-050 (present candidate events for review), FR-051 (fired events only — no random clips), FR-052 (two-step label flow: CORRECT / INCORRECT → cause), FR-053 (free-text note; cause replaces field-level correction in v1), FR-068 (store every labelled clip as reference library seed)

---

> **Phase 0 lifecycle amendment (2026-08-07):** Layer 6 now emits schema-v4
> lifecycle snapshots beginning with `OPEN / CAPTURING`. `ReviewStore.save_event`
> inserts the event identity once, permits validated forward lifecycle advances,
> and appends every distinct snapshot to `event_transitions`. Immutable identity,
> rule, procedure/profile trace, and activation timing cannot change. The review
> queue exposes only `COMPLETE` or `TRUNCATED` evidence, and lower-bound dwell or
> observation loss is displayed explicitly. Legacy `exit_ts NOT NULL` schemas
> are migrated to allow an open or observation-lost event without inventing an
> exit. Schema v4 also persists source asset, processing run, future stream
> session, occurrence, and opaque event identity. Older code/schema snippets
> below are the original v1 build history and
> are superseded where they conflict with this amendment and the Layer 6 contract.
> Each filesystem snapshot now retains a database-pending marker until the exact
> lifecycle version commits successfully. Startup recovery retries pending
> writes idempotently. `FAILED / PROCESS_RECOVERY` rows remain auditable but are
> excluded from review and reporting because they have no valid clip.
>
> **Phase 0 persistence amendment (2026-08-07):** one event snapshot and its
> transition now commit as a single SQLite transaction; any exception rolls the
> entire write back so a durable evidence acknowledgement cannot point at a
> partial database result. Every new event's `camera_id` must match the camera
> declared by its registered immutable location-profile snapshot. Review labels
> require supported enum values, a non-empty event/reviewer, a UTC timestamp,
> and a non-blank note for `INCORRECT`; only `COMPLETE` or `TRUNCATED` evidence
> can be labelled. The review queue is deterministically ordered by global
> creation time, then source-relative entry time and event ID, with supporting
> indexes for a growing live-stream database. The Layer 7 CLI reports counts
> only; precision remains Layer 8's responsibility because it excludes
> `NOT_OBSERVABLE` labels from the denominator. Original code snippets below are
> superseded wherever they conflict with these requirements.
>
> **Phase 0 closeout amendment (2026-08-07):** schema v5 adds an immutable
> procedure registry and requires new events to match the exact registered
> procedure hash as well as the location-profile hash/camera. One review label
> is allowed per event, enforced by a unique database index so UI retries,
> double-clicks, and concurrent reviewers cannot inflate metrics. Once evidence
> leaves `CAPTURING`, its clip identity, interval, end reason, and path cannot be
> replaced; later violation-resolution metadata may still advance under the
> same event ID. Review checks current evidence availability and blocks missing,
> empty, unreadable, or unsupported-location clips without deleting the event;
> the checker is replaceable for future cloud object storage. Schema migrations
> are atomic and monotonic, refuse databases newer than the application, and
> stop with an explicit remediation error rather than guessing which duplicate
> historical label to retain.


## 1. Purpose

Layer 6 captures evidence and writes an `EvidenceRecord` to disk. Layer 7 persists that record to a SQLite database and provides a CLI tool where a human reviewer can open the event, watch the clip, and submit a structured label. The label is stored as the seed of the reference library — the structured dataset that future confidence calibration, local adapters, and (with opt-in) shared model improvement will draw from.

Shadow mode enforces the spec's safety guarantee: no code path emits a live alert. Every event produced by the pipeline is a candidate for review only.

---

## 2. Outcome / artifact

- A SQLite database at `data/warehouse.db` with current `events`, append-only
  `event_transitions`, immutable `location_profiles` and `procedures`
  registries, and separate `review_labels`.
- A `ReviewStore` class (`src/warehouse_vpc/review/store.py`) that persists events and labels and queries the review queue.
- A `ReviewLabel` model (`src/warehouse_vpc/review/model.py`) that encodes the two-step label structure.
- A CLI review script (`scripts/review.py`) that presents one event at a time and collects the label interactively.
- Integration: every activation and later lifecycle snapshot returned by
  `EvidenceCapture` is written immediately to `ReviewStore`.
- Unit tests covering the store, the model, and the label flow.

---

## 3. Prerequisites

- Layer 6 provides schema-v5 lifecycle snapshots and one bounded clip. A source
  ending without a rule resolution has no exit timestamp.
- `data/warehouse.db` path resolvable from the project root (SQLite creates the file on first use).
- No additional dependencies required — `sqlite3` is in the Python standard library.

---

## 4. Design notes (read before building)

**Why SQLite, not another JSON file.** Layer 6 already writes one JSON record per event to the filesystem. That is fine for the evidence payload (paths, timestamps, rule text). But the review queue is relational: you need to query "next unlabelled event", join a label back to its event, count reviewed vs. unreviewed, and filter by camera or template. SQLite handles this cleanly and is already named in `00_V1_BUILD_PLAN.md §9`. The event JSON stays on disk for evidence; the DB is the index and label store.

**Why two tables and not one.** Events and labels have different lifecycles. An
event is immutable once written — the system result must never be erased
(FR-079). A v1 label is written once, later, by a human. Keeping them separate
preserves the original system result alongside the human decision; a future
label-revision history can be added explicitly without overwriting either.

**Configuration registries and legacy migration.** SQLite contains immutable
`location_profiles` and `procedures` registries keyed by ID/version.
Re-registering either key with different content fails. Legacy rows migrate
non-destructively: unavailable historical hashes remain `NULL` because they
cannot be reconstructed honestly. New schema-v5 events require both complete
configuration identities and snapshot paths.

**Why a two-step label flow.** A flat list of seven labels (the original FR-052) puts the cognitive burden on the reviewer to pick the right combination upfront. The two-step design mirrors how a reviewer actually thinks: first "was this right or wrong?", then (only if wrong) "why?". Sub-cause labels (`WRONG_BOUNDARY`, `VALID_EXCEPTION`, `NOT_OBSERVABLE`, `MODEL_ERROR`) only surface after `INCORRECT` is chosen, so a reviewer who clicks `CORRECT` is done in one step.

**Why no random normal-period sampling in v1.** Sampling random clips where nothing happened burdens reviewers with context-free footage they cannot meaningfully judge — there is no trigger, no clip start, no rule text to evaluate against. False-negative estimation from sampled normal periods is a statistical exercise that requires enough reviewed positives to anchor the estimate. It belongs in Layer 8 reporting once the positive label set has critical mass. In v1 the queue contains fired events only.

**Why `MODEL_ERROR` instead of the spec's original `UNCERTAIN`.** `UNCERTAIN` was a holding bin that gave reviewers an out without adding signal. `MODEL_ERROR` is actionable: it tells the system the zone and schedule are correct, the scene was observable, but the detector itself was wrong (hallucinated a person, mis-classified an object). That cause maps directly to the confidence-threshold calibration lever (FR-066 step 2) and, later, to the lightweight adapter training set. `UNCERTAIN` is dropped entirely from v1 — if a reviewer cannot judge, they use `NOT_OBSERVABLE`.

**What each cause does going forward.**

| Cause | v1 action | Post-v1 action |
|---|---|---|
| `WRONG_BOUNDARY` | Store label with `cause=zone` | Surface zone-redraw prompt on the overlay frame; after 3+ flags on same zone, prompt for redraw |
| `VALID_EXCEPTION` | Store label with `cause=exception` + required free-text note | Prompt "Define as scheduled exception?" → reviewer inputs time window or state condition → written to procedure config as `EXCEPT_WHEN` clause; future matching events auto-suppressed |
| `NOT_OBSERVABLE` | Store label with `cause=camera`; exclude from precision count | Accumulate per-camera; if >15% of events unobservable, flag for camera placement review |
| `MODEL_ERROR` | Store label with `cause=model` | First lever: raise confidence floor for this camera–procedure pair; second lever (after sufficient labels): lightweight local adapter trained from `MODEL_ERROR` + `CORRECT` labels |

---

## 5. Steps

### L7-01 — Define the ReviewLabel model

**Goal:** Establish the typed data model for a two-step label and its storage representation.

**Actions:**
- Create `src/warehouse_vpc/review/model.py`:
  ```python
  """Review label data model."""
  from __future__ import annotations

  from dataclasses import dataclass
  from datetime import datetime, timezone
  from enum import Enum


  class PrimaryLabel(str, Enum):
      CORRECT = "CORRECT"
      INCORRECT = "INCORRECT"


  class IncorrectCause(str, Enum):
      WRONG_BOUNDARY = "WRONG_BOUNDARY"
      VALID_EXCEPTION = "VALID_EXCEPTION"
      NOT_OBSERVABLE = "NOT_OBSERVABLE"
      MODEL_ERROR = "MODEL_ERROR"


  @dataclass(frozen=True)
  class ReviewLabel:
      event_id: str
      primary: PrimaryLabel
      cause: IncorrectCause | None          # None iff primary == CORRECT
      note: str                             # free-text; required when cause is set
      reviewer: str
      reviewed_at: datetime

      def __post_init__(self) -> None:
          if self.primary == PrimaryLabel.INCORRECT and self.cause is None:
              raise ValueError("cause is required when primary is INCORRECT")
          if self.primary == PrimaryLabel.CORRECT and self.cause is not None:
              raise ValueError("cause must be None when primary is CORRECT")
  ```
- Update `src/warehouse_vpc/review/__init__.py` to export `PrimaryLabel`, `IncorrectCause`, `ReviewLabel`.

**Acceptance:** `uv run python -c "from warehouse_vpc.review.model import ReviewLabel, PrimaryLabel, IncorrectCause; print('ok')"` prints `ok`.

---

### L7-02 — Create the SQLite schema and ReviewStore

**Goal:** Persist `EvidenceRecord` entries and `ReviewLabel` entries to SQLite so the review queue and reference library are queryable.

**Actions:**
- Create `src/warehouse_vpc/review/store.py`:
  ```python
  """SQLite-backed store for events and review labels."""
  from __future__ import annotations

  import sqlite3
  from datetime import datetime, timezone
  from pathlib import Path

  from warehouse_vpc.evidence.model import EvidenceRecord
  from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel

  _DDL = """
  CREATE TABLE IF NOT EXISTS events (
      event_id        TEXT PRIMARY KEY,
      camera_id       TEXT NOT NULL,
      template_id     TEXT NOT NULL,
      procedure_version TEXT NOT NULL,
      entry_ts        REAL NOT NULL,
      exit_ts         REAL NOT NULL,
      rule_text       TEXT NOT NULL,
      clip_path       TEXT,
      overlay_path    TEXT,
      created_at      TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS review_labels (
      label_id        INTEGER PRIMARY KEY AUTOINCREMENT,
      event_id        TEXT NOT NULL REFERENCES events(event_id),
      primary_label   TEXT NOT NULL,
      cause           TEXT,
      note            TEXT NOT NULL DEFAULT '',
      reviewer        TEXT NOT NULL,
      reviewed_at     TEXT NOT NULL
  );
  """


  class ReviewStore:
      def __init__(self, db_path: str | Path) -> None:
          self._path = Path(db_path)
          self._path.parent.mkdir(parents=True, exist_ok=True)
          self._con = sqlite3.connect(str(self._path))
          self._con.executescript(_DDL)
          self._con.commit()

      def save_event(self, record: EvidenceRecord) -> None:
          self._con.execute(
              """
              INSERT INTO events
                  (event_id, camera_id, template_id, procedure_version,
                   entry_ts, exit_ts, rule_text, clip_path, overlay_path, created_at)
              VALUES (?,?,?,?,?,?,?,?,?,?)
              """,
              (
                  record.event_id,
                  record.camera_id,
                  record.template_id,
                  record.procedure_version,
                  record.entry_timestamp_s,
                  record.exit_timestamp_s,
                  record.rule_text,
                  record.clip_path,
                  record.overlay_path,
                  datetime.now(timezone.utc).isoformat(),
              ),
          )
          self._con.commit()

      def next_unlabelled(self) -> dict | None:
          row = self._con.execute(
              """
              SELECT e.event_id, e.camera_id, e.template_id, e.entry_ts,
                     e.exit_ts, e.rule_text, e.clip_path, e.overlay_path
              FROM events e
              LEFT JOIN review_labels r ON r.event_id = e.event_id
              WHERE r.label_id IS NULL
              ORDER BY e.entry_ts
              LIMIT 1
              """
          ).fetchone()
          if row is None:
              return None
          cols = ["event_id", "camera_id", "template_id", "entry_ts",
                  "exit_ts", "rule_text", "clip_path", "overlay_path"]
          return dict(zip(cols, row))

      def save_label(self, label: ReviewLabel) -> None:
          self._con.execute(
              """
              INSERT INTO review_labels
                  (event_id, primary_label, cause, note, reviewer, reviewed_at)
              VALUES (?,?,?,?,?,?)
              """,
              (
                  label.event_id,
                  label.primary.value,
                  label.cause.value if label.cause else None,
                  label.note,
                  label.reviewer,
                  label.reviewed_at.isoformat(),
              ),
          )
          self._con.commit()

      def summary(self) -> dict:
          total, = self._con.execute("SELECT COUNT(*) FROM events").fetchone()
          reviewed, = self._con.execute(
              "SELECT COUNT(DISTINCT event_id) FROM review_labels"
          ).fetchone()
          correct, = self._con.execute(
              "SELECT COUNT(*) FROM review_labels WHERE primary_label = 'CORRECT'"
          ).fetchone()
          return {"total": total, "reviewed": reviewed, "correct": correct}

      def close(self) -> None:
          self._con.close()
  ```
- Update `src/warehouse_vpc/review/__init__.py` to export `ReviewStore`.

**Acceptance:**
```python
from warehouse_vpc.review.store import ReviewStore
s = ReviewStore("/tmp/test_layer7.db")
assert s.next_unlabelled() is None
s.close()
print("ok")
```
prints `ok`.

> Exact immutable repeats are idempotent. Reusing an event ID with different
> content raises an error instead of silently discarding one result.

---

### L7-03 — Build the CLI review loop

**Goal:** A script that presents one unlabelled event at a time, collects a two-step label interactively, and stores it.

**Actions:**
- Create `scripts/review.py`:
  ```python
  #!/usr/bin/env python
  """Interactive shadow-mode review CLI.

  Usage:
      uv run python scripts/review.py --db data/warehouse.db --reviewer "alice"
  """
  from __future__ import annotations

  import argparse
  from datetime import datetime, timezone
  from pathlib import Path

  from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel
  from warehouse_vpc.review.store import ReviewStore


  _PRIMARY_CHOICES = {"1": PrimaryLabel.CORRECT, "2": PrimaryLabel.INCORRECT}
  _CAUSE_CHOICES = {
      "1": IncorrectCause.WRONG_BOUNDARY,
      "2": IncorrectCause.VALID_EXCEPTION,
      "3": IncorrectCause.NOT_OBSERVABLE,
      "4": IncorrectCause.MODEL_ERROR,
  }
  _CAUSE_LABELS = {
      "1": "WRONG_BOUNDARY  — zone polygon caught something outside the real zone",
      "2": "VALID_EXCEPTION — correct rule, known acceptable situation at this site",
      "3": "NOT_OBSERVABLE  — occlusion or camera angle made it impossible to judge",
      "4": "MODEL_ERROR     — zone/schedule correct, detector hallucinated or misclassified",
  }


  def _prompt(prompt: str, choices: dict) -> str:
      while True:
          ans = input(prompt).strip()
          if ans in choices:
              return ans
          print(f"  Enter one of: {', '.join(choices)}")


  def main() -> None:
      parser = argparse.ArgumentParser(description="Shadow-mode review CLI")
      parser.add_argument("--db", required=True, help="Path to warehouse.db")
      parser.add_argument("--reviewer", required=True, help="Reviewer name/ID")
      args = parser.parse_args()

      store = ReviewStore(args.db)

      reviewed = 0
      while True:
          event = store.next_unlabelled()
          if event is None:
              print(f"\nQueue empty. Reviewed {reviewed} event(s) this session.")
              break

          print("\n" + "=" * 60)
          print(f"Event ID  : {event['event_id']}")
          print(f"Camera    : {event['camera_id']}")
          print(f"Template  : {event['template_id']}")
          print(f"Duration  : {event['exit_ts'] - event['entry_ts']:.1f}s")
          print(f"Rule      : {event['rule_text']}")
          print(f"Clip      : {event['clip_path'] or '(no clip)'}")
          print(f"Overlay   : {event['overlay_path'] or '(no overlay)'}")
          print()

          # Step 1: primary label
          print("Step 1 — Is this event correct?")
          print("  1  CORRECT   — the system was right, this was a real violation")
          print("  2  INCORRECT — this was a false positive")
          p_key = _prompt("  Choice [1/2]: ", _PRIMARY_CHOICES)
          primary = _PRIMARY_CHOICES[p_key]

          cause: IncorrectCause | None = None
          note = ""

          if primary == PrimaryLabel.INCORRECT:
              # Step 2: cause (only shown after INCORRECT)
              print("\nStep 2 — Why was it incorrect?")
              for k, v in _CAUSE_LABELS.items():
                  print(f"  {k}  {v}")
              c_key = _prompt("  Choice [1-4]: ", _CAUSE_CHOICES)
              cause = _CAUSE_CHOICES[c_key]
              note = input("  Note (required — describe what you saw): ").strip()
              while not note:
                  note = input("  Note cannot be empty: ").strip()
          else:
              note = input("  Note (optional): ").strip()

          label = ReviewLabel(
              event_id=event["event_id"],
              primary=primary,
              cause=cause,
              note=note,
              reviewer=args.reviewer,
              reviewed_at=datetime.now(timezone.utc),
          )
          store.save_label(label)
          reviewed += 1
          print(f"  Saved. ({primary.value}{' / ' + cause.value if cause else ''})")

          cont = input("\nReview next? [Y/n]: ").strip().lower()
          if cont == "n":
              print(f"\nStopped. Reviewed {reviewed} event(s) this session.")
              break

      store.close()


  if __name__ == "__main__":
      main()
  ```

**Acceptance:** `uv run python scripts/review.py --db data/warehouse.db --reviewer test` with an empty queue prints `Queue empty. Reviewed 0 event(s) this session.` and exits cleanly.

---

### L7-04 — Wire EvidenceCapture output to ReviewStore

**Goal:** After the pipeline runs and `EvidenceCapture.flush()` returns an `EvidenceRecord`, that record is automatically persisted to SQLite so it appears in the review queue without any manual step.

**Actions:**
- In `src/warehouse_vpc/evidence/capture.py`, update the `flush()` method to accept an optional `ReviewStore` and call `save_event()` if provided:
  ```python
  def flush(
      self,
      track_id: int,
      exit_ts: float,
      store: "ReviewStore | None" = None,
  ) -> EvidenceRecord | None:
      ...
      record = EvidenceRecord(...)
      if store is not None:
          store.save_event(record)
      return record
  ```
- Alternatively (cleaner for v1): the caller (`scripts/evidence_test.py` or the future agent loop) is responsible for calling `store.save_event(record)` after receiving the return value from `flush()`. This keeps `EvidenceCapture` free of a dependency on `ReviewStore`.

  **Preferred approach for v1:** caller responsibility. `flush()` returns the record; the pipeline loop calls `store.save_event(record)` immediately after. This avoids a circular dependency and keeps the evidence module unaware of storage.

- Update `scripts/evidence_test.py` to optionally persist to DB:
  ```python
  store = ReviewStore(args.db) if args.db else None
  ...
  record = capture.flush(track_id, exit_ts)
  if record and store:
      store.save_event(record)
  ```
  Add `--db` argument defaulting to `data/warehouse.db`.

**Acceptance:** Running `uv run python scripts/evidence_test.py --source data/clips/sample1.mp4 --db data/warehouse.db` produces at least one event row in `warehouse.db` visible via:
```bash
uv run python -c "
import sqlite3
con = sqlite3.connect('data/warehouse.db')
rows = con.execute('SELECT event_id, camera_id, entry_ts FROM events').fetchall()
print(rows)
"
```

---

### L7-05 — Unit tests

**Goal:** Test the model invariants, store operations, and label persistence without requiring a real clip.

**Actions:**
- Create `tests/test_review.py` covering:
  - `ReviewLabel` raises `ValueError` if `primary=INCORRECT` and `cause=None`
  - `ReviewLabel` raises `ValueError` if `primary=CORRECT` and `cause` is set
  - `ReviewStore.save_event()` inserts a row; `next_unlabelled()` returns it
  - `ReviewStore.save_label()` with `CORRECT` removes the event from the unlabelled queue
  - `ReviewStore.save_label()` with `INCORRECT + WRONG_BOUNDARY` stores the cause correctly
  - `ReviewStore.summary()` returns correct counts
  - Re-saving the same exact event is idempotent; conflicting content is rejected
  - Existing schema-v1 databases migrate without false profile backfill
  - Profile ID/version reuse with a different hash is rejected
- Use `tmp_path` (pytest fixture) for the SQLite path so tests are fully isolated.

**Acceptance:** `uv run pytest tests/test_review.py -v` exits 0 with all tests passing.

---

### L7-06 — End-to-end verification

**Goal:** Confirm the full pipeline — video → detections → rule evaluation → evidence capture → SQLite persistence → review CLI — works as a single unattended run followed by a manual review step.

**Actions:**
1. Run the pipeline and populate the DB:
   ```bash
   uv run python scripts/evidence_test.py \
     --source data/clips/sample1.mp4 \
     --db data/warehouse.db
   ```
2. Confirm at least one event is in the queue:
   ```bash
   uv run python -c "
   from warehouse_vpc.review.store import ReviewStore
   s = ReviewStore('data/warehouse.db')
   e = s.next_unlabelled()
   assert e is not None, 'No unlabelled events — pipeline did not write to DB'
   print('Event in queue:', e['event_id'])
   s.close()
   "
   ```
3. Run the review CLI and label one event:
   ```bash
   uv run python scripts/review.py --db data/warehouse.db --reviewer dev
   ```
   Label the event as either `CORRECT` or `INCORRECT` (with cause if incorrect).
4. Confirm the label was stored and the summary is correct:
   ```bash
   uv run python -c "
   from warehouse_vpc.review.store import ReviewStore
   s = ReviewStore('data/warehouse.db')
   print(s.summary())
   s.close()
   "
   ```
   Expected output: `{'total': N, 'reviewed': 1, 'correct': 0 or 1}`.

**Acceptance:** All four commands exit cleanly; the summary shows `reviewed >= 1`.

---

## 6. Artifact produced

`ReviewStore` at `data/warehouse.db` containing at least one labelled `EvidenceRecord` — the first entry in the reference library. This is the artifact Layer 8 (reporting) reads to compute event count and precision.

---

## 7. Verification checklist

- [ ] `uv run python -c "from warehouse_vpc.review.model import ReviewLabel; print('ok')"` — passes
- [ ] `uv run python -c "from warehouse_vpc.review.store import ReviewStore; print('ok')"` — passes
- [ ] `uv run pytest tests/test_review.py -v` — all tests pass, exit 0
- [ ] Pipeline run populates at least one event row in `warehouse.db`
- [ ] `scripts/review.py` with empty queue exits cleanly with "Queue empty" message
- [ ] Labelling an event via CLI stores the row; `summary()` reflects it
- [ ] No code path in this layer emits an alert or writes outside `data/`

---

## 8. Definition of done

Layer 7 is complete when:
1. `ReviewStore` persists `EvidenceRecord` entries and `ReviewLabel` entries to SQLite.
2. `scripts/review.py` presents one event at a time with its clip, rule,
   timestamps, procedure version, and location-profile version/hash.
3. The two-step label flow works: `CORRECT` in one step; `INCORRECT` followed by cause selection and a required note.
4. All unit tests pass.
5. The end-to-end verification in L7-06 completes without errors.
6. No alert is ever emitted by any code path in this layer.
