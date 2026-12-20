"""
telemetry_parser.py  –  Reads DJI Air 3S flight telemetry out of an MP4 file.

The drone writes a 'djmd' data track beside the video: one protobuf message
per video frame. It is recorded on board, so it continues when the remote
controller's signal is lost.

Field numbers were worked out on an Air 3S (schema 'dvtm_Air3s.proto') by
comparing with the SRT files for the same clips. All paths are below field 3:

  1.2      microsecond counter            3.3.1-3  pitch, roll, yaw   (0.1 deg)
  2.9.1    ISO                            3.4.1.2-3 latitude, longitude  (rad)
  2.10.1   shutter (numerator, denom.)    3.4.2    absolute altitude     (mm)
  2.11.1   f-number (numerator, denom.)   3.5.1    relative altitude     (mm)
  2.32.1   colour temperature             4.3.1,3  gimbal pitch, yaw  (0.1 deg)
  2.33.1   focal length (num., denom.)    3.2.1-3  velocity N, E, down  (m/s)

Flight data updates at 10 Hz, so by default only enough frames to give 10
samples a second are read. Velocity comes straight from the drone; unlike an
SRT-based viewer nothing has to be derived from successive GPS positions.
"""

import math
import re
import struct
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, List, Optional

from model.mp4_track_reader import Mp4TrackReader
from model.protobuf_message import ProtobufMessage
from model.telemetry_frame import TelemetryFrame


class TelemetryParser:

    TRACK_TAG = b'djmd'

    def __init__(self, sample_hz: float = 10.0):
        self.sample_hz = sample_hz

    def parse(self, filepath: str,
              progress_callback: Optional[Callable[[float], None]] = None,
              cancelled: Optional[Callable[[], bool]] = None) -> List[TelemetryFrame]:
        """Return the clip's telemetry; progress_callback receives 0-100."""
        start = self.start_time(filepath)
        frames: List[TelemetryFrame] = []
        try:
            with open(filepath, 'rb') as file:
                track = Mp4TrackReader(file, self.TRACK_TAG)
                total = len(track.samples)
                step = max(1, round(track.fps / self.sample_hz)) if self.sample_hz else 1
                origin = None
                for count, index in enumerate(range(0, total, step)):
                    if cancelled and cancelled():
                        return []
                    offset, size = track.samples[index]
                    file.seek(offset)
                    body = ProtobufMessage(file.read(size)).message(3)
                    if not body.has(3):
                        continue
                    ticks = body.message(1).number(2)
                    origin = ticks if origin is None else origin
                    frames.append(self._frame(body, index + 1, (ticks - origin) / 1e6, start))
                    if progress_callback and count % 200 == 0:
                        progress_callback(index / total * 100)
        except (struct.error, IndexError, TypeError) as e:
            raise ValueError(f'The telemetry track could not be read ({e}).') from e
        if not frames:
            raise ValueError('The telemetry track is empty.')
        if progress_callback:
            progress_callback(100.0)
        return frames

    # ------------------------------------------------------------------
    @staticmethod
    def start_time(filepath: str) -> Optional[datetime]:
        """First timestamp of the matching SRT (ms accuracy), else the file name's."""
        path = Path(filepath)
        for srt in (path.with_suffix('.SRT'), path.with_suffix('.srt')):
            try:
                with open(srt, encoding='utf-8', errors='replace') as file:
                    m = re.search(r'\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}', file.read(1000))
                if m:
                    return datetime.strptime(m[0], '%Y-%m-%d %H:%M:%S.%f')
            except (OSError, ValueError):
                continue
        m = re.search(r'DJI_(\d{14})_', path.name)
        try:
            return datetime.strptime(m[1], '%Y%m%d%H%M%S') if m else None
        except ValueError:
            return None

    @staticmethod
    def _ratio(camera: ProtobufMessage, field: int):
        values = ProtobufMessage.packed_varints(camera.message(field).raw(1))
        return (values[0], values[1]) if len(values) == 2 and values[1] else (0, 1)

    def _frame(self, body: ProtobufMessage, frame_num: int, seconds: float,
               start: Optional[datetime]) -> TelemetryFrame:
        camera, drone = body.message(2), body.message(3)
        velocity, attitude, gps = drone.message(2), drone.message(3), drone.message(4)
        gimbal, position = body.message(4, 3), gps.message(1)
        lat, lon = position.number(2, 0.0), position.number(3, 0.0)
        fix = bool(lat) and bool(lon)
        exposure, aperture, focal = (self._ratio(camera, n) for n in (10, 11, 33))
        return TelemetryFrame(
            frame_num    = frame_num,
            video_time   = seconds,
            timestamp    = start + timedelta(seconds=seconds) if start else None,
            latitude     = math.degrees(lat) if fix else None,
            longitude    = math.degrees(lon) if fix else None,
            rel_alt      = drone.message(5).number(1, 0.0) / 1000,
            abs_alt      = gps.number(2) / 1000 if gps.has(2) else None,
            vel_north    = velocity.number(1, 0.0),
            vel_east     = velocity.number(2, 0.0),
            vel_down     = velocity.number(3, 0.0),
            heading      = attitude.number(3) / 10 % 360,
            pitch        = attitude.number(1) / 10,
            roll         = attitude.number(2) / 10,
            gimbal_pitch = gimbal.number(1) / 10,
            gimbal_yaw   = gimbal.number(3) / 10 % 360,
            iso          = round(camera.message(9).number(1, 0.0)),
            shutter      = f'{exposure[0]}/{exposure[1]}' if exposure[0] else '',
            fnum         = aperture[0] / aperture[1],
            focal_mm     = focal[0] / focal[1],
            color_temp   = camera.message(32).number(1),
        )
