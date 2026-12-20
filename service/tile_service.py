"""
tile_service.py  –  Fetches Esri World Imagery tiles and joins them into one picture.
"""

import io
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional, Tuple


class TileService:

    URL = ('https://server.arcgisonline.com/ArcGIS/rest/services/'
           'World_Imagery/MapServer/tile/{z}/{y}/{x}')
    HEADERS = {'User-Agent': 'DJI-Telemetry-Viewer/1.0'}
    MAX_TILES = 48
    TILE_PX = 256

    def fetch(self, bounds: Tuple[float, float, float, float],
              cancelled: Callable[[], bool]) -> Optional[tuple]:
        """bounds = (west, south, east, north) in degrees.

        Returns (RGB array, [west, east, south, north]) or None.
        """
        import mercantile
        import numpy as np
        import requests
        from PIL import Image

        span = max(bounds[2] - bounds[0], bounds[3] - bounds[1], 1e-6)
        zoom = max(1, min(18, round(math.log2(360 / span)) + 3))
        while True:
            tiles = list(mercantile.tiles(*bounds, zooms=zoom))
            if len(tiles) <= self.MAX_TILES or zoom <= 1:
                break
            zoom -= 1

        def load(tile):
            if cancelled():
                return None
            try:
                reply = requests.get(self.URL.format(z=tile.z, y=tile.y, x=tile.x),
                                     timeout=8, headers=self.HEADERS)
                if reply.status_code == 200:
                    return tile, Image.open(io.BytesIO(reply.content)).convert('RGB')
            except (requests.RequestException, OSError):
                pass
            return None

        with ThreadPoolExecutor(8) as pool:
            loaded = [r for r in pool.map(load, tiles) if r]
        if cancelled() or not loaded:
            return None

        x0, x1 = min(t.x for t in tiles), max(t.x for t in tiles)
        y0, y1 = min(t.y for t in tiles), max(t.y for t in tiles)
        px = self.TILE_PX
        mosaic = Image.new('RGB', ((x1 - x0 + 1) * px, (y1 - y0 + 1) * px), '#2a2a3e')
        for tile, image in loaded:
            mosaic.paste(image, ((tile.x - x0) * px, (tile.y - y0) * px))
        nw = mercantile.bounds(mercantile.Tile(x0, y0, zoom))
        se = mercantile.bounds(mercantile.Tile(x1, y1, zoom))
        return np.array(mosaic), [nw.west, se.east, se.south, nw.north]
