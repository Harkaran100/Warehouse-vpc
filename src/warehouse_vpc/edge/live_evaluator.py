"""Confirmed Phase 2 live-shadow zone evaluator.

This adapter executes only the fixed W-SAF-004 Phase 2 subset carried by a
validated :class:`LiveShadowConfigurationBundle`: tracked people, configured
pixel-space zones, and the confirmation-bound duration/gap/cooldown policy.
It performs no I/O and never triggers an operational action.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from warehouse_vpc.common.types import TrackedDetection
from warehouse_vpc.contracts.live import DesiredLiveState, LiveShadowConfigurationBundle
from warehouse_vpc.vpd.model import CandidateEvent, EventOutcome, ProcedureMode
from warehouse_vpc.zones.geometry import contains
from warehouse_vpc.zones.model import OccupancyRule, Zone


@dataclass(slots=True)
class _Presence:
    entered_at: float
    last_seen_at: float
    event_fired: bool = False
    last_event_at: float = -1.0


def confirmed_live_zones(bundle: LiveShadowConfigurationBundle) -> tuple[Zone, ...]:
    """Build the exact pixel-space zones used by live evaluation and diagnostics."""

    frame_space = bundle.semantic_configuration.frame_space
    zones = tuple(
        Zone(
            zone_id=zone.zone_id,
            name=zone.name,
            purpose=zone.purpose,
            polygon=tuple((point.x, point.y) for point in zone.polygon),
            occupancy_rule=OccupancyRule.BOTTOM_CENTER,
        )
        for zone in bundle.location_profile_content.content.zones
    )
    for zone in zones:
        for x, y in zone.polygon:
            if not (0 <= x <= frame_space.width and 0 <= y <= frame_space.height):
                raise ValueError("live zone coordinate is outside the confirmed frame")
    return zones


class ConfirmedLiveShadowEvaluator:
    """Evaluate one exact, confirmed configuration for one stream session."""

    def __init__(self, bundle: LiveShadowConfigurationBundle) -> None:
        if bundle.desired_state is not DesiredLiveState.SHADOW:
            raise ValueError("live evaluator requires a SHADOW configuration")
        self._bundle = bundle
        self._zones = confirmed_live_zones(bundle)
        self._presence: dict[tuple[str, int], _Presence] = {}
        self._last_frame_timestamp: float | None = None

    def evaluate(
        self,
        detections: list[TrackedDetection],
        frame_timestamp_s: float,
        wall_time: datetime,
    ) -> list[CandidateEvent]:
        """Return new SHADOW candidates for one monotonically ordered frame."""

        del wall_time  # Phase 2's approved preview has no schedule condition.
        if not math.isfinite(frame_timestamp_s) or frame_timestamp_s < 0:
            raise ValueError("live frame timestamp is invalid")
        if (
            self._last_frame_timestamp is not None
            and frame_timestamp_s < self._last_frame_timestamp
        ):
            raise ValueError("live frame timestamps must not move backwards")
        self._last_frame_timestamp = frame_timestamp_s

        policy = self._bundle.threshold_policy_content
        entity_category = policy.entity_category
        present: set[tuple[str, int]] = set()
        for detection in detections:
            if detection.label != entity_category or detection.track_id == -1:
                continue
            for zone in self._zones:
                if contains(zone, detection.box):
                    present.add((zone.zone_id, detection.track_id))

        gap_tolerance = policy.gap_tolerance_milliseconds / 1000.0
        for key, state in tuple(self._presence.items()):
            if frame_timestamp_s - state.last_seen_at > gap_tolerance:
                del self._presence[key]

        for key in present:
            present_state = self._presence.get(key)
            if present_state is None:
                self._presence[key] = _Presence(
                    entered_at=frame_timestamp_s,
                    last_seen_at=frame_timestamp_s,
                )
            else:
                present_state.last_seen_at = frame_timestamp_s

        minimum_duration = policy.minimum_duration_milliseconds / 1000.0
        cooldown = policy.cooldown_milliseconds / 1000.0
        candidates: list[CandidateEvent] = []
        semantic = self._bundle.semantic_configuration
        for (zone_id, track_id), state in self._presence.items():
            if state.event_fired:
                if frame_timestamp_s - state.last_event_at >= cooldown:
                    state.entered_at = frame_timestamp_s
                    state.event_fired = False
                continue
            if frame_timestamp_s - state.entered_at < minimum_duration:
                continue
            candidates.append(
                CandidateEvent(
                    procedure_id=semantic.procedure.procedure_id,
                    procedure_version=semantic.procedure.version,
                    procedure_hash=semantic.procedure.content_hash,
                    location_profile_id=semantic.location_profile.location_profile_id,
                    location_profile_version=semantic.location_profile.version,
                    location_profile_hash=semantic.location_profile.content_hash,
                    template_id=semantic.procedure.template_id,
                    mode=ProcedureMode.SHADOW,
                    outcome=EventOutcome.VIOLATED,
                    track_id=track_id,
                    zone_id=zone_id,
                    entity_category=entity_category,
                    entry_timestamp_s=state.entered_at,
                    violation_timestamp_s=frame_timestamp_s,
                    rule_text=policy.rule_text,
                    severity=policy.severity,
                )
            )
            state.event_fired = True
            state.last_event_at = frame_timestamp_s
        return candidates

    def reset(self) -> None:
        """Forget all stream-local identities and timing state."""

        self._presence.clear()
        self._last_frame_timestamp = None


__all__ = ["ConfirmedLiveShadowEvaluator", "confirmed_live_zones"]
