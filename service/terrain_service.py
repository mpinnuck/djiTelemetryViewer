"""
terrain_service.py  –  Ground elevation from the Open-Meteo API (free, no key)
and the Height Above Ground (HAG) calculation.

    HAG = rel_alt + terrain[take-off point] - terrain[here]

Both terms are differences, so the drone's barometric reference and the
terrain model's datum cancel out. rel_alt is measured from the take-off point,
which a clip started in mid-air doesn't show. If the clip starts or ends near
the ground, that end is used as the take-off point; otherwise the start is
used and the result is marked approximate.
"""

from typing import List, Optional

from model.flight_stats import FlightStats
from model.telemetry_frame import TelemetryFrame


class TerrainService:

    URL = 'https://api.open-meteo.com/v1/elevation'
    BATCH = 100             # API limit per request
    MAX_POINTS = 300        # the terrain model's grid is about 90 m

    def fetch(self, frames: List[TelemetryFrame]) -> List[Optional[float]]:
        """Return the terrain elevation under every frame (None without a fix)."""
        import numpy as np
        import requests

        fixes = [i for i, f in enumerate(frames) if f.has_fix]
        if not fixes:
            raise RuntimeError('no GPS positions in this clip')
        count = min(self.MAX_POINTS, len(fixes), max(2, int(frames[-1].video_time)))
        picks = sorted({fixes[int(p)] for p in np.linspace(0, len(fixes) - 1, count)})

        elevations: List[float] = []
        for start in range(0, len(picks), self.BATCH):
            batch = [frames[i] for i in picks[start:start + self.BATCH]]
            reply = requests.get(self.URL, timeout=20, params={
                'latitude':  ','.join(f'{f.latitude:.6f}' for f in batch),
                'longitude': ','.join(f'{f.longitude:.6f}' for f in batch),
            })
            reply.raise_for_status()
            elevations += reply.json()['elevation']

        values = np.interp(range(len(frames)), picks, elevations)
        return [float(v) if f.has_fix else None for f, v in zip(frames, values)]


class HagCalculator:
    """Turns terrain elevations into height above ground."""

    def __init__(self, frames: List[TelemetryFrame], terrain: List[Optional[float]]):
        fixes = [i for i, f in enumerate(frames) if f.has_fix]
        limit = FlightStats.GROUND_ALT_M
        first, last = fixes[0], fixes[-1]
        self.approximate = False
        if frames[first].rel_alt < limit:
            home = first
        elif frames[last].rel_alt < limit:
            home = last
        else:
            home, self.approximate = first, True
        ground = terrain[home]
        self.values: List[Optional[float]] = [
            None if t is None else f.rel_alt + ground - t for f, t in zip(frames, terrain)]
