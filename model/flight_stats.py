"""
flight_stats.py  –  Summary figures for a list of telemetry frames.
"""

import math
from typing import List, Optional

from model.telemetry_frame import TelemetryFrame


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance in metres between two GPS points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi, dlam = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2) ** 2
    return 2 * 6_371_000.0 * math.asin(min(1.0, math.sqrt(a)))


class FlightStats:

    GROUND_ALT_M = 5.0      # a clip that starts/ends below this did so at take-off/landing

    def __init__(self, frames: List[TelemetryFrame]):
        fixes = [f for f in frames if f.has_fix]
        self.start_time    = frames[0].timestamp
        self.duration_s    = frames[-1].video_time
        self.frame_count   = frames[-1].frame_num
        self.sample_count  = len(frames)
        self.max_rel_alt   = max(f.rel_alt for f in frames)
        self.max_abs_alt   = max((f.abs_alt for f in frames if f.abs_alt is not None), default=None)
        self.max_speed_kmh = max(f.speed_kmh for f in frames)
        self.avg_speed_kmh = sum(f.speed_kmh for f in frames) / len(frames)
        self.max_climb     = max(f.climb_ms for f in frames)
        self.max_descent   = max(f.vel_down for f in frames)
        self.lenses        = sorted({f.lens for f in frames if f.lens}, reverse=True)
        self.start_fix: Optional[TelemetryFrame] = fixes[0] if fixes else None
        self.end_fix:   Optional[TelemetryFrame] = fixes[-1] if fixes else None
        self.no_fix_count  = len(frames) - len(fixes)
        self.starts_at_takeoff = frames[0].rel_alt < self.GROUND_ALT_M
        self.distance_m    = self._distance(fixes)
        self.max_range_m   = max((haversine(fixes[0].latitude, fixes[0].longitude,
                                            f.latitude, f.longitude) for f in fixes), default=0.0)

    @staticmethod
    def _distance(fixes: List[TelemetryFrame]) -> float:
        """Path length from about one position a second, so GPS jitter doesn't add up."""
        total, last = 0.0, None
        for i, f in enumerate(fixes):
            if last is None:
                last = f
            elif f.video_time - last.video_time >= 1.0 or i == len(fixes) - 1:
                total += haversine(last.latitude, last.longitude, f.latitude, f.longitude)
                last = f
        return total
