"""ProcedureEvaluator — stateful VPD execution engine (v1).

Implements the two operators required by W-SAF-004:
  PRESENT(entity, zone) AND SCHEDULE_ACTIVE(schedule) FOR >= min_duration_s

The evaluator is parameterised entirely by ProcedureConfig + Zone + Schedule.
It has no knowledge of which template it is running — no template-specific
branches, no hardcoded thresholds.  Config is the only source of truth.

Design properties (spec §4):
  - Stateful: maintains per-track accumulators across frames (FR-041).
  - Deterministic: given the same detection sequence, produces the same events.
  - Pure output: returns CandidateEvent objects; no I/O, no side effects.
  - Shadow-safe: all v1 events carry mode=SHADOW; no operational action taken.
"""
from __future__ import annotations

import datetime
import zoneinfo
from dataclasses import dataclass

from warehouse_vpc.common.types import TrackedDetection
from warehouse_vpc.vpd.model import CandidateEvent, ProcedureConfig
from warehouse_vpc.vpd.schedule import is_schedule_active
from warehouse_vpc.zones.geometry import contains
from warehouse_vpc.zones.model import LocationProfile, Schedule, Zone


@dataclass
class _TrackState:
    """Accumulator for one active track currently inside the zone."""
    entry_timestamp_s: float      # when this track first entered the zone
    last_seen_s: float            # timestamp of the most recent detection
    event_fired: bool = False     # True after the first event fires for this entry
    last_event_s: float = -1.0   # timestamp of the last fired event (cooldown ref)


class ProcedureEvaluator:
    """Stateful evaluator for a single ProcedureConfig.

    Call evaluate() once per frame in arrival order.  Collect the returned
    CandidateEvent objects for downstream processing (Layer 6).

    Thread safety: NOT thread-safe.  Use one instance per camera stream.

    Lifetime: one instance must cover the full lifetime of a single camera
    stream.  On camera reconnection, call reset() before resuming so stale
    per-track accumulators from the previous stream are cleared — the
    YoloTracker's ByteTrack state resets on reconnection and would otherwise
    produce new track IDs that collide with leftover _TrackState entries.
    """

    def __init__(
        self,
        config: ProcedureConfig,
        profile: LocationProfile,
        known_labels: list[str] | None = None,
    ) -> None:
        """Initialise and validate cross-references between config, zone, schedule.

        Args:
            config:       Loaded ProcedureConfig (L5-01).
            profile:      Complete immutable LocationProfile. The evaluator
                          resolves both zone and schedule from this object so
                          the event trace cannot diverge from evaluated input.
            known_labels: Optional list of class names the tracker can produce
                          (tracker.class_names).  When provided, validates that
                          config.entity.category is a known label so a typo
                          fails loudly at startup rather than silently at runtime.

        Raises:
            ValueError: if a referenced zone/schedule is missing, the timezone
                        is invalid, or the entity category mismatches.
        """
        try:
            zone = profile.zone(config.zone_ref.zone_id)
        except KeyError as exc:
            raise ValueError(
                f"VPD references zone '{config.zone_ref.zone_id}' but location "
                f"profile '{profile.location_profile_id}' v{profile.version} "
                "does not contain it."
            ) from exc

        try:
            schedule = profile.schedule(config.schedule_ref.schedule_id)
        except KeyError as exc:
            raise ValueError(
                f"VPD references schedule '{config.schedule_ref.schedule_id}' but "
                f"location profile '{profile.location_profile_id}' "
                f"v{profile.version} does not contain it."
            ) from exc

        # Issue A — enforce tracking_requirement so unsupported modes fail loudly.
        tr = config.entity.tracking_requirement
        if tr == "cross-zone":
            raise NotImplementedError(
                "tracking_requirement='cross-zone' is not implemented in v1. "
                "This mode requires multi-zone path tracking (deferred). "
                "Use 'within-zone' for single-zone duration rules."
            )
        # TODO (future): when tr == "none", skip the track_id == -1 guard in
        # evaluate() and accumulate anonymous per-frame occupancy instead of
        # per-track dwell time.  For now "none" falls through to within-zone
        # semantics, which is conservative (won't fire on untracked dets).

        # Issue 4 — validate entity category against known tracker labels.
        if known_labels is not None and config.entity.category not in known_labels:
            raise ValueError(
                f"VPD entity category '{config.entity.category}' is not in the "
                f"tracker's known labels: {known_labels}. Check for a typo in "
                "the procedure config."
            )

        # Issue 3 — resolve timezone once at startup for efficient per-frame use.
        try:
            self._tz = zoneinfo.ZoneInfo(schedule.timezone)
        except zoneinfo.ZoneInfoNotFoundError:
            raise ValueError(
                f"Schedule timezone '{schedule.timezone}' is not a valid IANA "
                "timezone name (e.g. 'America/Toronto', 'UTC')."
            )

        self._cfg = config
        self._profile = profile
        self._zone = zone
        self._schedule = schedule
        self._tracks: dict[int, _TrackState] = {}
        self._prev_schedule_active: bool = False  # Issue 3: schedule reactivation guard

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def evaluate(
        self,
        detections: list[TrackedDetection],
        frame_timestamp_s: float,
        wall_time: datetime.datetime,
    ) -> list[CandidateEvent]:
        """Evaluate one frame and return any new CandidateEvents.

        Args:
            detections:        TrackedDetection objects for this frame.
            frame_timestamp_s: Elapsed seconds in the source video for this
                               frame (used for accumulation and timestamps).
            wall_time:         Datetime representing the real-world time of
                               this frame.  Naive datetimes are interpreted
                               as UTC then converted to schedule.timezone.
                               Timezone-aware datetimes are converted directly.

        Returns:
            A (possibly empty) list of CandidateEvent objects produced this
            frame.  Typically empty; non-empty only when a track has been
            continuously present for >= min_duration_s.
        """
        # Issue 3 — convert wall_time to facility local time for schedule check.
        if wall_time.tzinfo is None:
            # Treat naive datetime as UTC, then convert to local.
            local_time = wall_time.replace(tzinfo=datetime.UTC).astimezone(self._tz)
        else:
            local_time = wall_time.astimezone(self._tz)

        schedule_active = is_schedule_active(self._schedule, local_time)
        timing = self._cfg.timing
        entity_cat = self._cfg.entity.category
        events: list[CandidateEvent] = []

        # Issue 3 — on schedule reactivation, reset entry_timestamp_s for any
        # tracks still alive so inactive-window time is not counted toward
        # min_duration_s.  Tracks must earn the full threshold from scratch.
        if schedule_active and not self._prev_schedule_active:
            for state in self._tracks.values():
                state.entry_timestamp_s = frame_timestamp_s
        self._prev_schedule_active = schedule_active

        # Step 1 — identify which tracked entity detections are inside the zone.
        present_track_ids: set[int] = set()
        if schedule_active:
            for det in detections:
                if det.label != entity_cat:
                    continue
                if det.track_id == -1:
                    # Untracked detection (first frame or tracking loss).
                    # Skipping is conservative: no spurious accumulation.
                    continue
                if contains(self._zone, det.box):
                    present_track_ids.add(det.track_id)

        # Step 2 — update accumulators for tracks currently present.
        for tid in present_track_ids:
            if tid not in self._tracks:
                self._tracks[tid] = _TrackState(
                    entry_timestamp_s=frame_timestamp_s,
                    last_seen_s=frame_timestamp_s,
                )
            else:
                self._tracks[tid].last_seen_s = frame_timestamp_s

        # Step 3 — expire tracks not seen within gap_tolerance_s.
        # These tracks are considered to have exited the zone.
        expired = [
            tid for tid, state in self._tracks.items()
            if frame_timestamp_s - state.last_seen_s > timing.gap_tolerance_s
        ]
        for tid in expired:
            del self._tracks[tid]

        # Step 4 — check each active track for violation threshold.
        for tid, state in list(self._tracks.items()):
            duration = frame_timestamp_s - state.entry_timestamp_s

            if state.event_fired:
                # Cooldown: check if enough time has passed to allow re-fire.
                if frame_timestamp_s - state.last_event_s >= timing.cooldown_s:
                    # Reset entry reference so cooldown re-fire measures from now.
                    state.entry_timestamp_s = frame_timestamp_s
                    state.event_fired = False
                # Either still in cooldown (skip) or just reset (skip this frame,
                # fire next time threshold is crossed).
                continue

            if duration >= timing.min_duration_s:
                events.append(CandidateEvent(
                    procedure_id=self._cfg.procedure_id,
                    procedure_version=self._cfg.version,
                    location_profile_id=self._profile.location_profile_id,
                    location_profile_version=self._profile.version,
                    location_profile_hash=self._profile.content_hash,
                    template_id=self._cfg.template_id,
                    mode=self._cfg.mode,
                    outcome=self._cfg.violation.outcome,
                    track_id=tid,
                    zone_id=self._cfg.zone_ref.zone_id,
                    entity_category=entity_cat,
                    entry_timestamp_s=state.entry_timestamp_s,
                    violation_timestamp_s=frame_timestamp_s,
                    rule_text=self._cfg.violation.rule_text,
                    severity=self._cfg.violation.severity,
                ))
                state.event_fired = True
                state.last_event_s = frame_timestamp_s

        return events

    @property
    def location_profile(self) -> LocationProfile:
        """The immutable profile whose inputs this evaluator resolves."""
        return self._profile

    @property
    def zone(self) -> Zone:
        """Resolved zone used by this evaluator."""
        return self._zone

    @property
    def schedule(self) -> Schedule:
        """Resolved schedule used by this evaluator."""
        return self._schedule

    def reset(self) -> None:
        """Clear all active track accumulators.

        Call this when the camera stream is interrupted and the YoloTracker
        is recreated (e.g. after reconnection).  ByteTrack resets its ID
        counter on recreation, so old track IDs are no longer valid.
        Failing to call reset() after a reconnect would leave stale
        _TrackState entries that never expire.
        """
        self._tracks.clear()
        self._prev_schedule_active = False

    def active_track_count(self) -> int:
        """Number of tracks currently being accumulated (diagnostic use)."""
        return len(self._tracks)

    def active_track_ids(self) -> set[int]:
        """Set of track IDs currently being accumulated inside the zone.

        Used by EvidenceCapture to detect when a violating track has left
        the zone (i.e. its ID disappears from this set).
        """
        return set(self._tracks.keys())
