"""
telemetry_frame.py  –  One telemetry sample. Plain data, no file or UI knowledge.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class TelemetryFrame:
    frame_num:    int                   # 1-based video frame number
    video_time:   float                 # seconds from start of clip
    timestamp:    Optional[datetime]    # local time; None if it can't be determined
    latitude:     Optional[float]       # degrees; None without a GPS fix
    longitude:    Optional[float]
    rel_alt:      float                 # metres above take-off point
    abs_alt:      Optional[float]       # metres, DJI's barometric reference
    vel_north:    float                 # m/s
    vel_east:     float                 # m/s
    vel_down:     float                 # m/s, positive when descending
    heading:      float                 # degrees 0-360, where the nose points
    pitch:        float                 # degrees, negative = nose down
    roll:         float                 # degrees
    gimbal_pitch: float                 # degrees, -90 = straight down
    gimbal_yaw:   float                 # degrees 0-360, where the camera points
    iso:          int = 0
    shutter:      str = ''
    fnum:         float = 0.0
    focal_mm:     float = 0.0           # actual lens focal length
    color_temp:   int = 0

    MIN_TRACK_SPEED_MS = 0.5            # below this, direction of travel is noise

    @property
    def has_fix(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def speed_ms(self) -> float:
        """Ground speed."""
        return math.hypot(self.vel_north, self.vel_east)

    @property
    def speed_kmh(self) -> float:
        return self.speed_ms * 3.6

    @property
    def climb_ms(self) -> float:
        """Vertical speed, positive when climbing."""
        return 0.0 if self.vel_down == 0 else -self.vel_down

    @property
    def track(self) -> Optional[float]:
        """Direction of travel in degrees; None when almost stationary."""
        if self.speed_ms < self.MIN_TRACK_SPEED_MS:
            return None
        return math.degrees(math.atan2(self.vel_east, self.vel_north)) % 360

    @property
    def lens(self) -> str:
        """Air 3S camera, told apart by focal length (8.67 mm or 19.35 mm)."""
        if not self.focal_mm:
            return ''
        return 'Tele' if self.focal_mm > 14 else 'Wide'
