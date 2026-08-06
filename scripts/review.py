"""L7-03: Interactive shadow-mode review CLI.

Presents one unlabelled event at a time from the SQLite database.
Two-step label flow:
  Step 1 — CORRECT or INCORRECT
  Step 2 — (only if INCORRECT) cause: WRONG_BOUNDARY, VALID_EXCEPTION,
            NOT_OBSERVABLE, or MODEL_ERROR, plus a required free-text note.

Usage:
    uv run python scripts/review.py --db data/warehouse.db --reviewer "alice"
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime

from warehouse_vpc.review.model import IncorrectCause, PrimaryLabel, ReviewLabel
from warehouse_vpc.review.store import ReviewStore

_PRIMARY_CHOICES = {
    "1": PrimaryLabel.CORRECT,
    "2": PrimaryLabel.INCORRECT,
}

_CAUSE_CHOICES = {
    "1": IncorrectCause.WRONG_BOUNDARY,
    "2": IncorrectCause.VALID_EXCEPTION,
    "3": IncorrectCause.NOT_OBSERVABLE,
    "4": IncorrectCause.MODEL_ERROR,
}

_CAUSE_DESCRIPTIONS = {
    "1": "WRONG_BOUNDARY  — zone polygon caught something outside the real zone",
    "2": "VALID_EXCEPTION — rule fired correctly but this situation is normal here",
    "3": "NOT_OBSERVABLE  — occlusion or camera angle made it impossible to judge",
    "4": "MODEL_ERROR     — zone/schedule correct; detector hallucinated or misclassified",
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
    parser.add_argument("--reviewer", required=True, help="Reviewer name or ID")
    args = parser.parse_args()

    store = ReviewStore(args.db)
    try:
        _run_session(store, args.reviewer)
    finally:
        store.close()


def _run_session(store: ReviewStore, reviewer: str) -> None:
    """Inner loop — separated so store.close() always runs via the outer try/finally."""
    summary = store.summary()
    print(f"\nQueue: {summary['total']} total  |  "
          f"{summary['reviewed']} reviewed  |  "
          f"{summary['total'] - summary['reviewed']} remaining")

    reviewed = 0
    while True:
        event = store.next_unlabelled()
        if event is None:
            print(f"\nQueue empty. Reviewed {reviewed} event(s) this session.")
            break

        dwell = event["exit_ts"] - event["entry_ts"]

        print("\n" + "=" * 62)
        print(f"  Event ID  : {event['event_id']}")
        print(f"  Camera    : {event['camera_id']}")
        print(f"  Template  : {event['template_id']}")
        print(f"  Procedure : {event['procedure_id']} v{event['procedure_version']}")
        if event["location_profile_id"] is None:
            print("  Profile   : unavailable (legacy event)")
        else:
            print(f"  Profile   : {event['location_profile_id']} "
                  f"v{event['location_profile_version']} "
                  f"[{event['location_profile_hash'][:12]}]")
        print(f"  Duration  : {dwell:.1f}s  "
              f"(entry {event['entry_ts']:.2f}s → exit {event['exit_ts']:.2f}s)")
        print(f"  Rule      : {event['rule_text']}")
        print(f"  Clip      : {event['clip_path'] or '(no clip)'}")
        print(f"  Overlay   : {event['overlay_path'] or '(no overlay)'}")
        print()

        # ── Step 1: primary label ─────────────────────────────────────────────
        print("Step 1 — Is this event correct?")
        print("  1  CORRECT   — the system was right; this was a real violation")
        print("  2  INCORRECT — this was a false positive")
        p_key = _prompt("  Choice [1/2]: ", _PRIMARY_CHOICES)
        primary = _PRIMARY_CHOICES[p_key]

        cause: IncorrectCause | None = None
        note = ""

        if primary == PrimaryLabel.INCORRECT:
            # ── Step 2: cause (only shown after INCORRECT) ────────────────────
            print("\nStep 2 — Why was it incorrect?")
            for k, v in _CAUSE_DESCRIPTIONS.items():
                print(f"  {k}  {v}")
            c_key = _prompt("  Choice [1-4]: ", _CAUSE_CHOICES)
            cause = _CAUSE_CHOICES[c_key]
            note = input("  Note (required — describe what you saw): ").strip()
            while not note:
                note = input("  Note cannot be empty. Describe what you saw: ").strip()
        else:
            note = input("  Note (optional): ").strip()

        label = ReviewLabel(
            event_id=event["event_id"],
            primary=primary,
            cause=cause,
            note=note,
            reviewer=reviewer,
            reviewed_at=datetime.now(UTC),
        )
        store.save_label(label)
        reviewed += 1

        tag = primary.value + (f" / {cause.value}" if cause else "")
        print(f"\n  Saved: {tag}")

        cont = input("Review next? [Y/n]: ").strip().lower()
        if cont == "n":
            print(f"\nStopped. Reviewed {reviewed} event(s) this session.")
            break

    final = store.summary()
    if final["reviewed"] > 0:
        precision = final["correct"] / final["reviewed"]
        print(f"\nSummary: {final['reviewed']}/{final['total']} reviewed  |  "
              f"precision {precision:.0%}  ({final['correct']} correct)")


if __name__ == "__main__":
    main()
