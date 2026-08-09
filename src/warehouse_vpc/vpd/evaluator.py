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


@dataclass(frozen=True)
class TrackResolution:
    """One within-zone track that expired after its configured gap tolerance.

    ``resolved_timestamp_s`` is when the evaluator concluded that the
    occurrence was no longer active. ``last_observed_timestamp_s`` is the last
    frame on which the entity was actually confirmed inside the zone, so
    downstream layers can report a lower-bound dwell without inventing an exit.
    """

    track_id: int
    resolved_timestamp_s: float
    last_observed_timestamp_s: float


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
        enabled_labels: list[str] | None = None,
    ) -> None:
        """Initialise and validate cross-references between config, zone, schedule.

        Args:
            config:       Loaded ProcedureConfig (L5-01).
            profile:      Complete immutable LocationProfile. The evaluator
                          resolves both zone and schedule from this object so
                          the event trace cannot diverge from evaluated input.
            enabled_labels: Optional list of class names the configured tracker
                            can actually emit after class filtering. When
                            provided, validates that config.entity.category is
                            enabled so an incompatible detector/VPD bundle fails
                            loudly at startup rather than silently at runtime.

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

        # Defend against programmatic construction paths that bypass Pydantic
        # validation (for example model_copy(update=...)). The v1 executable
        # subset supports only per-entity tracking within one zone.
        tr = config.entity.tracking_requirement
        if tr != "within-zone":
            raise NotImplementedError(
                f"tracking_requirement={tr!r} is not implemented in v1. "
                "Use 'within-zone'; anonymous occupancy and cross-zone path "
                "tracking require different execution semantics."
            )

        # Issue 4 — validate entity category against known tracker labels.
        if enabled_labels is not None and config.entity.category not in enabled_labels:
            raise ValueError(
                f"VPD entity category '{config.entity.category}' is not in the "
                f"tracker's enabled labels: {enabled_labels}. Check the procedure "
                "category and detector class_filter."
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
        self._resolutions: list[TrackResolution] = []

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
        self._resolutions.clear()

        # Step 1 — identify which tracked entity detections are inside the zone.
        # Schedule semantics are entry-gated: a track may be admitted only while
        # the schedule is active, but an occurrence that already began remains
        # observable after the schedule closes and may finish its threshold.
        # This prevents a schedule boundary from erasing a real occurrence while
        # also preventing new off-schedule entries from starting state.
        present_track_ids: set[int] = set()
        for det in detections:
            if det.label != entity_cat:
                continue
            if det.track_id == -1:
                # Untracked detection (first frame or tracking loss).
                # Skipping is conservative: no spurious accumulation.
                continue
            if not contains(self._zone, det.box):
                continue
            if schedule_active or det.track_id in self._tracks:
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
            state = self._tracks.pop(tid)
            self._resolutions.append(
                TrackResolution(
                    track_id=tid,
                    resolved_timestamp_s=frame_timestamp_s,
                    last_observed_timestamp_s=state.last_seen_s,
                )
            )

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
                    procedure_hash=self._cfg.content_hash,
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
    def procedure(self) -> ProcedureConfig:
        """The immutable procedure whose rule this evaluator executes."""
        return self._cfg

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
        self._resolutions.clear()

    def active_track_count(self) -> int:
        """Number of tracks currently being accumulated (diagnostic use)."""
        return len(self._tracks)

    def active_track_ids(self) -> set[int]:
        """Set of track IDs currently being accumulated inside the zone.

        Used by EvidenceCapture to detect when a violating track has left
        the zone (i.e. its ID disappears from this set).
        """
        return set(self._tracks.keys())

    def active_track_observations(self) -> dict[int, float]:
        """Map active track IDs to their last confirmed in-zone timestamps."""

        return {track_id: state.last_seen_s for track_id, state in self._tracks.items()}

    def drain_resolutions(self) -> tuple[TrackResolution, ...]:
        """Return and clear track resolutions produced by the latest evaluate()."""

        resolutions = tuple(self._resolutions)
        self._resolutions.clear()
        return resolutions
