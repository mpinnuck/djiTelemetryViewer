"""
csv_exporter.py  –  Writes telemetry frames to a CSV file.
"""

import csv
from typing import List, Optional

from model.telemetry_frame import TelemetryFrame


class CsvExporter:

    COLUMNS = ['frame', 'timestamp', 'video_time_s', 'latitude', 'longitude',
               'rel_alt_m', 'abs_alt_m', 'hag_m',
               'speed_ms', 'speed_kmh', 'climb_ms', 'vel_north_ms', 'vel_east_ms',
               'track_deg', 'heading_deg', 'pitch_deg', 'roll_deg',
               'gimbal_pitch_deg', 'gimbal_yaw_deg',
               'iso', 'shutter', 'fnum', 'focal_mm', 'color_temp']

    @staticmethod
    def _num(value: Optional[float], places: int) -> str:
        return '' if value is None else f'{value:.{places}f}'

    def export(self, path: str, frames: List[TelemetryFrame], hags: List[Optional[float]]):
        n = self._num
        with open(path, 'w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(self.COLUMNS)
            for i, f in enumerate(frames):
                writer.writerow([
                    f.frame_num,
                    f.timestamp.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3] if f.timestamp else '',
                    n(f.video_time, 3), n(f.latitude, 7), n(f.longitude, 7),
                    n(f.rel_alt, 2), n(f.abs_alt, 2), n(hags[i] if hags else None, 1),
                    n(f.speed_ms, 2), n(f.speed_kmh, 2), n(f.climb_ms, 1),
                    n(f.vel_north, 1), n(f.vel_east, 1),
                    n(f.track, 1), n(f.heading, 1), n(f.pitch, 1), n(f.roll, 1),
                    n(f.gimbal_pitch, 1), n(f.gimbal_yaw, 1),
                    f.iso or '', f.shutter, n(f.fnum, 1), n(f.focal_mm, 2), f.color_temp or '',
                ])
