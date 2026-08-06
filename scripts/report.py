"""L8-02: Shadow-mode precision report CLI.

Reads warehouse.db and prints a structured report separating OBSERVED
counts from CALCULATED metrics. No ESTIMATED figures are produced in v1.

Usage:
    uv run python scripts/report.py --db data/warehouse.db
"""
from __future__ import annotations

import argparse

from warehouse_vpc.reporting.reporter import Reporter


def main() -> None:
    parser = argparse.ArgumentParser(description="Shadow-mode precision report")
    parser.add_argument(
        "--db", default="data/warehouse.db",
        help="Path to warehouse.db (default: data/warehouse.db)",
    )
    args = parser.parse_args()

    reporter = Reporter(args.db)
    try:
        reports = reporter.compute_all()
    finally:
        reporter.close()

    print()
    print("=" * 68)
    print("  Shadow Mode Report — configuration-scoped")
    print("=" * 68)
    if not reports:
        print("\n  No events stored.\n")
        return
    for r in reports:
        _print_report(r)


def _print_report(r) -> None:
    print()
    print(f"  Camera    : {r.camera_id}")
    print(f"  Procedure : {r.procedure_id} v{r.procedure_version}")
    if r.traceability_complete:
        print(f"  Profile   : {r.location_profile_id} "
              f"v{r.location_profile_version} [{r.location_profile_hash[:12]}]")
    else:
        print("  Profile   : unavailable (legacy events)")
    print("  OBSERVED")
    print(f"    Total events fired     : {r.total_events}")
    print(f"    Reviewed               : {r.reviewed}")
    print(f"    Unreviewed             : {r.unreviewed}")
    print(f"    Correct (true positive): {r.correct}")
    print(f"    Incorrect (FP total)   : {r.incorrect}")
    if r.incorrect > 0:
        print(f"      ↳ Wrong boundary     : {r.wrong_boundary}")
        print(f"      ↳ Valid exception    : {r.valid_exception}")
        print(f"      ↳ Not observable     : {r.not_observable}")
        print(f"      ↳ Model error        : {r.model_error}")
    print("  CALCULATED  (reviewed set only — excludes NOT_OBSERVABLE)")
    print(f"    Judged events          : {r.judged}")
    if r.precision is not None:
        print(f"    Precision              : {r.precision:.0%}  "
              f"({r.correct}/{r.judged})")
    else:
        print("    Precision              : n/a  (no judged events yet)")
    if r.unreviewed > 0:
        print(f"  NOTE: {r.unreviewed} event(s) not yet reviewed — "
              f"precision covers {r.reviewed}/{r.total_events} events.")
    if r.not_observable > 0:
        print(f"  NOTE: {r.not_observable} event(s) excluded from precision "
              "(NOT_OBSERVABLE — check camera placement).")


if __name__ == "__main__":
    main()
