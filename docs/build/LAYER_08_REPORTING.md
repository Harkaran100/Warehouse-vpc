# Layer 8 — Reporting

**Parent plan:** [`00_V1_BUILD_PLAN.md`](00_V1_BUILD_PLAN.md)
**Version:** 0.1
**Date:** 2026-08-04
**Status:** Ready to execute
**Spec refs:** FR-088 (event frequency and duration distributions), FR-090 (distinguish OBSERVED, CALCULATED, ESTIMATED), NFR-006 (metrics calculated per camera-procedure pair), NFR-007 (MUST NOT combine unreviewed events with reviewed ground truth)

---

## 1. Purpose

Layer 7 stores labelled events in SQLite. Layer 8 reads that database and produces a structured summary: how many events fired, how many were reviewed, and what precision the reviewed set demonstrates. This is the last functional step of the v1 pipeline and the proof that the full vertical slice works end-to-end.

The report separates three kinds of statement (FR-090):
- **OBSERVED** — raw counts read directly from the database (e.g. total events, reviewed events)
- **CALCULATED** — derived from observed facts using a defined formula (e.g. precision, false positive count)
- **ESTIMATED** — not produced in v1; customer-configured financial estimates are a Milestone 4 concern

No estimated figures are produced in v1. Every number in the report traces directly to a count or formula.

---

## 2. Outcome / artifact

- A `ShadowReport` dataclass (`src/warehouse_vpc/reporting/reporter.py`) holding all report fields with their statement type.
- A `Reporter` class that queries `ReviewStore` and computes the report.
- A CLI script (`scripts/report.py`) that prints the report to stdout in a human-readable format.
- Unit tests covering report computation, edge cases (zero events, zero reviewed, all incorrect), and the OBSERVED/CALCULATED distinction.

---

## 3. Prerequisites

- Layer 7 complete: `warehouse.db` populated with at least one event row and one review label row.
- `ReviewStore` available and queryable (no new DB dependency — same SQLite file, same connection pattern).
- No additional dependencies required.

---

## 4. Design notes (read before building)

**Why a dedicated `Reporter` class and not just a query in the CLI.** The spec requires metrics to be calculated per camera-procedure pair (NFR-006) and to distinguish OBSERVED from CALCULATED (FR-090). A class with typed output makes both requirements testable. The CLI is just a thin formatter on top of it.

**Why reports are configuration-scoped.** `compute_all()` returns one report per
camera, procedure version, and exact location-profile ID/version/hash. `compute()`
works only when zero or one scope exists and raises if multiple scopes would be
combined. Legacy rows form an explicit “profile unavailable” scope.

**What precision means here and what it does not mean.** Precision = `correct_labels / reviewed_labels`. This is measured only on the reviewed subset — intentionally. NFR-007 forbids mixing unreviewed events into this count. An event that hasn't been reviewed is neither correct nor incorrect; treating it as either would inflate or deflate the metric. The report always shows the reviewed count alongside precision so the reader knows how much of the total it covers.

**Why recall is not reported in v1.** Recall requires knowing how many real violations the system *missed*. That needs either random normal-period sampling (deliberately excluded from v1 — see Layer 7 design notes) or a separate ground-truth annotation pass. It is deferred to Milestone 2.

**Why `NOT_OBSERVABLE` events are excluded from precision.** If a reviewer couldn't judge an event due to occlusion or camera angle, it contains no signal about system correctness. Including it in the denominator would deflate precision unfairly; excluding it keeps the metric honest. The report still counts them separately so the operator can see if the camera placement needs attention.

**Label cause breakdown.** The report shows a count per `IncorrectCause`. This is the primary actionable output: if most false positives are `WRONG_BOUNDARY`, the fix is a zone redraw; if most are `VALID_EXCEPTION`, a scheduled exception should be added to the procedure config. Without the breakdown, the precision number alone doesn't tell the operator what to do next.

---

## 5. Steps

### L8-01 — Define ShadowReport and Reporter

**Goal:** A typed, testable data model for the report and a class that computes it from the database.

**Actions:**
- Create `src/warehouse_vpc/reporting/reporter.py`:
  ```python
  """Layer 8 — shadow-mode precision report.

  ShadowReport holds all v1 report fields. Every field is either OBSERVED
  (a raw count from the DB) or CALCULATED (derived from observed facts).
  No ESTIMATED fields are produced in v1.

  Reporter queries ReviewStore and computes the report.
  """
  from __future__ import annotations

  import sqlite3
  from dataclasses import dataclass
  from pathlib import Path


  @dataclass(frozen=True)
  class ShadowReport:
      # --- OBSERVED ---
      total_events: int          # all rows in events table
      reviewed: int              # events with at least one label
      correct: int               # primary_label == 'CORRECT'
      incorrect: int             # primary_label == 'INCORRECT'
      not_observable: int        # cause == 'NOT_OBSERVABLE'
      wrong_boundary: int        # cause == 'WRONG_BOUNDARY'
      valid_exception: int       # cause == 'VALID_EXCEPTION'
      model_error: int           # cause == 'MODEL_ERROR'

      # --- CALCULATED ---
      precision: float | None    # correct / (reviewed - not_observable); None if no judged reviews
      unreviewed: int            # total_events - reviewed
      judged: int                # reviewed - not_observable (denominator for precision)

  class Reporter:
      """Compute a ShadowReport from the warehouse SQLite database."""

      def __init__(self, db_path: str | Path) -> None:
          self._con = sqlite3.connect(str(db_path))

      def compute(self) -> ShadowReport:
          c = self._con

          (total,) = c.execute("SELECT COUNT(*) FROM events").fetchone()
          (reviewed,) = c.execute(
              "SELECT COUNT(DISTINCT event_id) FROM review_labels"
          ).fetchone()
          (correct,) = c.execute(
              "SELECT COUNT(*) FROM review_labels WHERE primary_label = 'CORRECT'"
          ).fetchone()
          (incorrect,) = c.execute(
              "SELECT COUNT(*) FROM review_labels WHERE primary_label = 'INCORRECT'"
          ).fetchone()
          (not_obs,) = c.execute(
              "SELECT COUNT(*) FROM review_labels WHERE cause = 'NOT_OBSERVABLE'"
          ).fetchone()
          (wrong_b,) = c.execute(
              "SELECT COUNT(*) FROM review_labels WHERE cause = 'WRONG_BOUNDARY'"
          ).fetchone()
          (valid_ex,) = c.execute(
              "SELECT COUNT(*) FROM review_labels WHERE cause = 'VALID_EXCEPTION'"
          ).fetchone()
          (model_err,) = c.execute(
              "SELECT COUNT(*) FROM review_labels WHERE cause = 'MODEL_ERROR'"
          ).fetchone()

          judged = reviewed - not_obs
          precision = (correct / judged) if judged > 0 else None

          return ShadowReport(
              total_events=total,
              reviewed=reviewed,
              correct=correct,
              incorrect=incorrect,
              not_observable=not_obs,
              wrong_boundary=wrong_b,
              valid_exception=valid_ex,
              model_error=model_err,
              precision=precision,
              unreviewed=total - reviewed,
              judged=judged,
          )

      def close(self) -> None:
          self._con.close()
  ```
- Update `src/warehouse_vpc/reporting/__init__.py` to export `Reporter` and `ShadowReport`.

**Acceptance:** `uv run python -c "from warehouse_vpc.reporting.reporter import Reporter, ShadowReport; print('ok')"` prints `ok`.

---

### L8-02 — Build the report CLI

**Goal:** A script that reads `warehouse.db` and prints a clean, human-readable shadow report to stdout.

**Actions:**
- Create `scripts/report.py`:
  ```python
  #!/usr/bin/env python
  """L8-02: Shadow-mode precision report CLI.

  Reads warehouse.db and prints a structured report separating OBSERVED
  counts from CALCULATED metrics.

  Usage:
      uv run python scripts/report.py --db data/warehouse.db
  """
  from __future__ import annotations

  import argparse

  from warehouse_vpc.reporting.reporter import Reporter


  def main() -> None:
      parser = argparse.ArgumentParser(description="Shadow-mode precision report")
      parser.add_argument("--db", default="data/warehouse.db",
                          help="Path to warehouse.db (default: data/warehouse.db)")
      args = parser.parse_args()

      reporter = Reporter(args.db)
      try:
          reports = reporter.compute_all()
      finally:
          reporter.close()

      print()
      print("=" * 58)
      print("  Shadow Mode Report — W-SAF-004")
      print("=" * 58)
      print()
      print("  OBSERVED")
      print(f"    Total events fired     : {r.total_events}")
      print(f"    Reviewed               : {r.reviewed}")
      print(f"    Unreviewed             : {r.unreviewed}")
      print(f"    Correct (true positive): {r.correct}")
      print(f"    Incorrect (FP total)   : {r.incorrect}")
      if r.incorrect > 0:
          print(f"      ↳ Wrong boundary     : {r.wrong_boundary}")
          print(f"      ↳ Valid exception     : {r.valid_exception}")
          print(f"      ↳ Not observable      : {r.not_observable}")
          print(f"      ↳ Model error         : {r.model_error}")
      print()
      print("  CALCULATED  (reviewed set only — excludes NOT_OBSERVABLE)")
      print(f"    Judged events          : {r.judged}")
      if r.precision is not None:
          print(f"    Precision              : {r.precision:.0%}  "
                f"({r.correct}/{r.judged})")
      else:
          print("    Precision              : n/a  (no judged events yet)")
      print()
      if r.unreviewed > 0:
          print(f"  NOTE: {r.unreviewed} event(s) not yet reviewed — "
                f"precision covers {r.reviewed}/{r.total_events} events.")
      if r.not_observable > 0:
          print(f"  NOTE: {r.not_observable} event(s) excluded from precision "
                f"(NOT_OBSERVABLE — check camera placement).")
      print()


  if __name__ == "__main__":
      main()
  ```

**Acceptance:** `uv run python scripts/report.py --db data/warehouse.db` prints a report with correct counts matching what's in `warehouse.db`.

---

### L8-03 — Unit tests

**Goal:** Test `ShadowReport` computation across all edge cases without requiring a real clip or pipeline run.

**Actions:**
- Create `tests/test_reporting.py` covering:
  - Empty DB: all counts zero, precision is None
  - Events with no labels: unreviewed == total, precision None
  - All events labelled CORRECT: precision 1.0
  - All events labelled INCORRECT: precision 0.0
  - Mixed CORRECT/INCORRECT: precision calculated correctly
  - NOT_OBSERVABLE events excluded from judged and precision denominator
  - All four IncorrectCause values counted separately
  - unreviewed = total - reviewed always holds
  - judged = reviewed - not_observable always holds
- Use `ReviewStore` to populate the DB via fixtures so tests exercise the full data path, not raw SQL.

**Acceptance:** `uv run pytest tests/test_reporting.py -v` exits 0 with all tests passing.

---

### L8-04 — End-to-end verification

**Goal:** Confirm the full v1 pipeline — video → detection → evidence → review → report — produces a correct printed report.

**Actions:**
1. Ensure `data/warehouse.db` has at least one reviewed event (from Layer 7 end-to-end run).
2. Run the report:
   ```bash
   uv run python scripts/report.py --db data/warehouse.db
   ```
3. Verify the printed output shows:
   - `Total events fired` matches the number of records produced by the pipeline
   - `Reviewed` matches how many events were labelled via the CLI
   - `Precision` is correct (e.g. 100% if all were labelled CORRECT)
   - No estimated figures appear anywhere in the output

**Acceptance:** Report prints without errors; counts match the DB; no ESTIMATED section appears.

---

## 6. Artifact produced

A printed `ShadowReport` showing observed event counts and calculated precision over the reviewed set. This is the v1 prototype's final output — the proof that the pipeline produces measurable, reviewable results with traceable metrics.

---

## 7. Verification checklist

- [ ] `uv run python -c "from warehouse_vpc.reporting.reporter import Reporter, ShadowReport; print('ok')"` — passes
- [ ] `uv run pytest tests/test_reporting.py -v` — all tests pass, exit 0
- [ ] `uv run python scripts/report.py --db data/warehouse.db` — prints correct report
- [ ] Precision is calculated only over judged events (reviewed − not_observable)
- [ ] No ESTIMATED figures appear in the v1 report output
- [ ] `uv run pytest tests/ -v` — full suite green (no regressions)

---

## 8. Definition of done

Layer 8 is complete when:
1. `Reporter.compute_all()` returns correct configuration-separated reports.
2. `scripts/report.py` prints a clean report distinguishing OBSERVED from CALCULATED.
3. Precision excludes `NOT_OBSERVABLE` events from the denominator.
4. All unit tests pass.
5. The end-to-end run (L8-04) produces a report consistent with the events and labels in the DB.
6. v1 definition of done point 6 is satisfied: "A summary reports event count and precision over the reviewed set."
