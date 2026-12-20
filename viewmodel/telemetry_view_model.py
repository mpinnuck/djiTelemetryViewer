"""
telemetry_view_model.py  –  ViewModel: state and operations behind the main window.

No Tk code. Slow work runs on background threads; results are handed to
`post`, which the View supplies to run a function on the UI thread. Every
attribute is therefore only changed on the UI thread.
"""

import bisect
import os
import threading
from typing import Callable, List, Optional

from export.csv_exporter import CsvExporter
from export.google_maps_page import GoogleMapsPage
from export.kml_exporter import KmlExporter
from model.flight_stats import FlightStats
from model.telemetry_frame import TelemetryFrame
from model.telemetry_parser import TelemetryParser
from service.config import Config
from service.terrain_service import HagCalculator, TerrainService


class TelemetryViewModel:

    # Choices for the third chart: key -> (menu label, axis label)
    CHARTS = {
        'heading':  ('Heading: drone / camera / track', 'Degrees'),
        'gimbal':   ('Gimbal pitch',                    'Degrees'),
        'attitude': ('Drone pitch / roll',              'Degrees'),
        'climb':    ('Vertical speed',                  'm/s (+ up)'),
    }

    def __init__(self, config: Config, post: Callable[[Callable], None]):
        self.config = config
        self._post = post
        self.filepath = ''
        self.frames: List[TelemetryFrame] = []
        self.times: List[float] = []
        self.stats: Optional[FlightStats] = None
        self.hags: List[Optional[float]] = []
        self.hag_approximate = False
        self.terrain_state = 'idle'         # 'idle' | 'fetching' | 'ready' | 'error'
        self.selected: Optional[int] = None
        self._generation = 0                # discards results of superseded loads

        # Assigned by the View; always called on the UI thread
        self.on_load_progress: Callable[[float], None] = lambda pct: None
        self.on_load_complete: Callable[[], None]      = lambda: None
        self.on_load_error:    Callable[[str], None]   = lambda msg: None
        self.on_terrain:       Callable[[str], None]   = lambda error: None
        self.on_selection:     Callable[[], None]      = lambda: None

    # ---- Loading ------------------------------------------------------

    @staticmethod
    def is_supported(path: str) -> bool:
        return path.lower().endswith('.mp4') and os.path.isfile(path)

    @property
    def loaded(self) -> bool:
        return bool(self.frames)

    def load_file(self, filepath: str):
        self._generation += 1
        self.config.set('last_mp4_dir', os.path.dirname(filepath))
        self.config.save_config()
        threading.Thread(target=self._load_worker, args=(filepath, self._generation),
                         daemon=True).start()

    def _post_if_current(self, generation: int, func: Callable, *args):
        def run():
            if generation == self._generation:
                func(*args)
        self._post(run)

    def _load_worker(self, filepath: str, generation: int):
        try:
            frames = TelemetryParser(self.config.get('sample_hz', 10)).parse(
                filepath,
                lambda pct: self._post_if_current(generation, self.on_load_progress, pct),
                lambda: generation != self._generation)
            if frames:
                self._post_if_current(generation, self._loaded, filepath, frames,
                                      FlightStats(frames))
        except Exception as e:
            self._post_if_current(generation, self.on_load_error, str(e))

    def _loaded(self, filepath: str, frames: List[TelemetryFrame], stats: FlightStats):
        self.filepath, self.frames, self.stats = filepath, frames, stats
        self.times = [f.video_time for f in frames]
        self.hags, self.hag_approximate, self.selected = [], False, None
        self.terrain_state = 'fetching' if stats.start_fix else 'error'
        if stats.start_fix:
            threading.Thread(target=self._terrain_worker, args=(frames, self._generation),
                             daemon=True).start()
        self.on_load_complete()

    # ---- Terrain ------------------------------------------------------

    def _terrain_worker(self, frames: List[TelemetryFrame], generation: int):
        try:
            hag = HagCalculator(frames, TerrainService().fetch(frames))
            self._post_if_current(generation, self._terrain_done, hag, '')
        except Exception as e:
            self._post_if_current(generation, self._terrain_done, None, str(e) or type(e).__name__)

    def _terrain_done(self, hag: Optional[HagCalculator], error: str):
        self.terrain_state = 'error' if hag is None else 'ready'
        if hag is not None:
            self.hags, self.hag_approximate = hag.values, hag.approximate
        self.on_terrain(error)

    # ---- Selection ----------------------------------------------------

    def select_time(self, seconds: float):
        if not self.frames:
            return
        i = bisect.bisect_left(self.times, seconds)
        if i == len(self.times) or (i and seconds - self.times[i - 1] < self.times[i] - seconds):
            i -= 1
        self.select_index(i)

    def select_index(self, index: Optional[int]):
        if index is not None:
            index = max(0, min(len(self.frames) - 1, index))
        if index != self.selected:
            self.selected = index
            self.on_selection()

    def step_selection(self, step: int):
        if self.frames:
            self.select_index(0 if self.selected is None else self.selected + step)

    @property
    def selected_frame(self) -> Optional[TelemetryFrame]:
        return None if self.selected is None else self.frames[self.selected]

    # ---- Series for the charts ---------------------------------------

    def altitudes(self) -> List[Optional[float]]:
        absolute = self.config.get('alt_type') == 'abs'
        return [f.abs_alt if absolute else f.rel_alt for f in self.frames]

    def speeds(self) -> List[float]:
        kmh = self.config.get('speed_unit') == 'kmh'
        return [f.speed_kmh if kmh else f.speed_ms for f in self.frames]

    @property
    def speed_label(self) -> str:
        return 'km/h' if self.config.get('speed_unit') == 'kmh' else 'm/s'

    @property
    def third_chart(self) -> str:
        key = self.config.get('third_chart')
        return key if key in self.CHARTS else 'heading'

    def third_series(self) -> list:
        """Return [(label, values)] for the chosen third chart."""
        fr, key = self.frames, self.third_chart
        if key == 'gimbal':
            return [('Gimbal pitch', [f.gimbal_pitch for f in fr])]
        if key == 'attitude':
            return [('Pitch', [f.pitch for f in fr]), ('Roll', [f.roll for f in fr])]
        if key == 'climb':
            return [('Vertical speed', [f.climb_ms for f in fr])]
        return [('Drone', self._unwrapped([f.heading for f in fr])),
                ('Camera', self._unwrapped([f.gimbal_yaw for f in fr])),
                ('Track', self._unwrapped([f.track for f in fr]))]

    @staticmethod
    def _unwrapped(angles: List[Optional[float]]) -> List[Optional[float]]:
        """Blank the sample after a 360/0 crossing so no vertical line is drawn."""
        out = list(angles)
        for i in range(1, len(angles)):
            a, b = angles[i - 1], angles[i]
            if a is not None and b is not None and abs(a - b) > 180:
                out[i] = None
        return out

    # ---- Text ---------------------------------------------------------

    def summary_text(self) -> str:
        s = self.stats
        if not s:
            return 'No clip loaded.'
        mins, secs = divmod(int(round(s.duration_s)), 60)
        start = s.start_time.strftime('%Y-%m-%d  %H:%M:%S') if s.start_time else 'unknown'
        max_abs = 'n/a' if s.max_abs_alt is None else f'{s.max_abs_alt:.1f} m'
        rows = [
            ('File', os.path.basename(self.filepath)),
            ('Date/Time', start),
            ('Duration', f'{mins}m {secs:02d}s'),
            ('Frames', f'{s.frame_count:,}  ({s.sample_count:,} samples)'),
            ('Distance', f'{s.distance_m / 1000:.2f} km   (furthest {s.max_range_m:.0f} m)'),
            ('Max altitude', f'{s.max_rel_alt:.1f} m rel   {max_abs} abs'),
            ('Speed', f'{s.max_speed_kmh:.1f} km/h max   {s.avg_speed_kmh:.1f} avg'),
            ('Vertical', f'{s.max_climb:.1f} m/s up   {max(0.0, s.max_descent):.1f} down'),
            ('Lens', ', '.join(s.lenses) or 'unknown'),
        ]
        if s.start_fix:
            label = 'Take-off' if s.starts_at_takeoff else 'Clip start'
            rows.append((label, f'{s.start_fix.latitude:.6f}, {s.start_fix.longitude:.6f}'))
        else:
            rows.append(('Position', 'no GPS fix in this clip'))
        if s.start_fix and s.no_fix_count:
            rows.append(('No GPS fix', f'{s.no_fix_count / s.sample_count:.0%} of the clip'))
        return '\n'.join(f'{name + ":":<14}{value}' for name, value in rows)

    def readout_text(self) -> str:
        """Two fixed-width lines describing the selected sample."""
        f = self.selected_frame
        if f is None:
            return 'Click or drag on a chart, or click the track, to inspect a moment.\n'
        mins, secs = divmod(f.video_time, 60)
        speed = f.speed_kmh if self.config.get('speed_unit') == 'kmh' else f.speed_ms
        hag = self.hags[self.selected] if self.hags else None
        track = '---' if f.track is None else f'{f.track:3.0f}'
        line1 = (f'{int(mins):2d}:{secs:04.1f}  ALT {f.rel_alt:6.1f} m  '
                 f'HAG {"  ---" if hag is None else f"{hag:5.0f}"} m  '
                 f'SPD {speed:5.1f} {self.speed_label}  V/S {f.climb_ms:+5.1f} m/s')
        line2 = (f'HDG {f.heading:3.0f}°  TRK {track}°  PITCH {f.pitch:+5.1f}°  ROLL {f.roll:+5.1f}°  '
                 f'CAM {f.gimbal_yaw:3.0f}° / {f.gimbal_pitch:+5.1f}°')
        return f'{line1}\n{line2}'

    # ---- Export -------------------------------------------------------

    def export_csv(self, path: str):
        CsvExporter().export(path, self.frames, self.hags)

    def export_kml(self, path: str):
        KmlExporter().export(path, os.path.basename(self.filepath), self.frames)

    def google_maps_html(self) -> str:
        return GoogleMapsPage().html(self.frames)
