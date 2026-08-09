"""L8-02: Shadow-mode precision report CLI.

Reads warehouse.db and prints a structured report separating OBSERVED
counts from CALCULATED metrics. No ESTIMATED figures are produced in v1.

Usage:
    uv run python scripts/report.py --db data/warehouse.db
"""
from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime

from warehouse_vpc.reporting.reporter import Reporter


def main() -> None:
    parser = argparse.ArgumentParser(description="Shadow-mode precision report")
    parser.add_argument(
        "--db", default="data/warehouse.db",
        help="Path to warehouse.db (default: data/warehouse.db)",
    )
    args = parser.parse_args()

    try:
        reporter = Reporter(args.db)
        try:
            reports = reporter.compute_all()
            generated_at = reporter.generated_at
        finally:
            reporter.close()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.error(str(exc))

    print()
    print("=" * 68)
    print("  Shadow Mode Report — configuration-scoped")
    assert generated_at is not None
    print(f"  Generated at: {_format_generated_at(generated_at)}")
    print("  Coverage    : all persisted data in this database snapshot")
    print("=" * 68)
    if not reports:
        print("\n  No events stored.\n")
        return
    for r in reports:
        _print_report(r)


def _format_generated_at(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _print_report(r) -> None:
    print()
    print(f"  Camera    : {r.camera_id}")
    procedure_hash = (
        r.procedure_hash[:12] if r.procedure_hash is not None else "unavailable"
    )
    print(
        f"  Procedure : {r.procedure_id} v{r.procedure_version} "
        f"[{procedure_hash}]"
    )
    if r.traceability_complete:
        print(f"  Profile   : {r.location_profile_id} "
              f"v{r.location_profile_version} [{r.location_profile_hash[:12]}]")
    else:
        if r.location_profile_id is None:
            print("  Profile   : unavailable (legacy events)")
        else:
            profile_hash = (
                r.location_profile_hash[:12]
                if r.location_profile_hash is not None
                else "unavailable"
            )
            print(
                f"  Profile   : {r.location_profile_id} "
                f"v{r.location_profile_version} [{profile_hash}]"
            )
        print("  Trace     : incomplete legacy configuration identity")
    print("  OBSERVED")
    print(f"    Total events fired     : {r.total_fired}")
    print(f"    Review eligible        : {r.review_eligible}")
    print(f"      ↳ Complete clips     : {r.evidence_complete}")
    print(f"      ↳ Truncated clips    : {r.evidence_truncated}")
    print(f"    Awaiting evidence      : {r.awaiting_evidence}")
    print(f"    Evidence failed        : {r.evidence_failed}")
    print(f"    Observation lost       : {r.observation_lost}")
    print(f"    Reviewed eligible      : {r.reviewed}")
    print(f"    Unreviewed eligible    : {r.unreviewed_eligible}")
    print(f"    Correct (true positive): {r.correct}")
    print(f"    Incorrect labels       : {r.incorrect}")
    if r.incorrect > 0:
        print(f"      ↳ Wrong boundary     : {r.wrong_boundary}")
        print(f"      ↳ Valid exception    : {r.valid_exception}")
        print(f"      ↳ Model error        : {r.model_error}")
        print(f"      ↳ Not observable     : {r.not_observable} (unjudgeable)")
    print("  CALCULATED  (reviewed set only — excludes NOT_OBSERVABLE)")
    print(f"    Judged events          : {r.judged}")
    print(f"    Judged false positives : {r.judged_false_positives}")
    if r.precision is not None:
        print(f"    Precision              : {r.precision:.0%}  "
              f"({r.correct}/{r.judged})")
    else:
        print("    Precision              : n/a  (no judged events yet)")
    if r.unreviewed_eligible > 0:
        print(f"  NOTE: {r.unreviewed_eligible} review-eligible event(s) not "
              f"yet reviewed — precision covers {r.reviewed}/"
              f"{r.review_eligible} eligible events.")
    if r.awaiting_evidence > 0:
        print(f"  WARNING: {r.awaiting_evidence} event(s) still awaiting evidence; "
              "they are not reviewable yet.")
    if r.evidence_failed > 0:
        print(f"  WARNING: {r.evidence_failed} event(s) have failed evidence and "
              "cannot be reviewed.")
    if r.evidence_truncated > 0:
        print(f"  WARNING: {r.evidence_truncated} reviewable clip(s) are truncated; "
              "inspect the capture end reason before relying on them.")
    if r.observation_lost > 0:
        print(f"  WARNING: {r.observation_lost} event(s) lost observation before a "
              "resolution was confirmed.")
    if r.not_observable > 0:
        print(f"  NOTE: {r.not_observable} event(s) excluded from precision "
              "(NOT_OBSERVABLE — check camera placement).")


if __name__ == "__main__":
    main()
