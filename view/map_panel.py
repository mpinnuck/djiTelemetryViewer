"""
map_panel.py  –  Flight path over satellite imagery.

The selected moment is drawn as a marker with two pointers: solid for the
drone's nose and dashed for the camera.
"""

import math
import threading
import tkinter as tk
from typing import Callable, List, Optional

from model.telemetry_frame import TelemetryFrame
from service.tile_service import TileService
from view.blit_canvas import BlitCanvas
from view.theme import (ACCENT, BG2, GREEN, GRID, PIN_RED, RED, SUBTEXT, TEXT, YELLOW, style_axes)


class MapPanel:

    POINTER_PX = 46

    def __init__(self, parent: tk.Widget, post: Callable[[Callable], None],
                 on_index: Callable[[int], None]):
        """on_index(i) is called when the user clicks near the track."""
        self._post = post
        self._on_index = on_index
        self._generation = 0
        self._frames: List[TelemetryFrame] = []
        self._fix_indices: List[int] = []
        self._view = None
        self._canvas = BlitCanvas(parent, (7, 6))
        self._ax = self._canvas.figure.add_subplot(111)
        style_axes(self._ax)
        self._canvas.on_resize(lambda width, height: self._fit_view())
        self._canvas.connect('button_press_event', self._click)

    def show(self, frames: List[TelemetryFrame], title: str, start_label: str):
        import numpy as np
        from matplotlib.collections import LineCollection
        from matplotlib.colors import Normalize

        self._generation += 1
        self._frames = frames
        self._view = None
        self._fix_indices = [i for i, f in enumerate(frames) if f.has_fix]
        figure = self._canvas.figure
        self._canvas.forget_cursor()
        figure.clear()                      # also removes the old colour bar
        ax = self._ax = figure.add_subplot(111)
        style_axes(ax)
        ax.set_title(title, color=TEXT, fontsize=9, pad=6)
        if not self._fix_indices:
            ax.text(0.5, 0.5, 'No GPS positions in this clip', color=SUBTEXT,
                    ha='center', va='center', transform=ax.transAxes)
            self._canvas.redraw()
            return

        fixes = [frames[i] for i in self._fix_indices]
        lons = np.array([f.longitude for f in fixes])
        lats = np.array([f.latitude for f in fixes])
        alts = np.array([f.rel_alt for f in fixes])
        points = np.column_stack([lons, lats])
        low, high = min(0.0, alts.min()), max(alts.max(), 1.0)
        line = LineCollection(np.stack([points[:-1], points[1:]], axis=1),
                              cmap='plasma', norm=Normalize(low, high), linewidths=2.0, zorder=3)
        line.set_array(alts[:-1])
        ax.add_collection(line)
        ax.scatter(lons[:1], lats[:1], c=GREEN, s=80, zorder=5, marker='o', label=start_label)
        ax.scatter(lons[-1:], lats[-1:], c=RED, s=80, zorder=5, marker='X', label='End')

        bar = figure.colorbar(line, ax=ax, fraction=0.03, pad=0.02, aspect=40)
        bar.set_label('Relative altitude (m)', color=SUBTEXT, fontsize=8)
        bar.ax.tick_params(colors=SUBTEXT, labelsize=7)

        # True-scale view with a margin, at least 60 m across for a hover
        mid_lat, mid_lon = (lats.min() + lats.max()) / 2, (lons.min() + lons.max()) / 2
        stretch = 1 / math.cos(math.radians(mid_lat))
        self._view = (mid_lon, mid_lat, stretch,
                      1.2 * max(np.ptp(lons) / stretch, 60 / 111_000),
                      1.2 * max(np.ptp(lats), 60 / 111_000))
        ax.ticklabel_format(useOffset=False, style='plain')
        ax.locator_params(nbins=5)
        ax.legend(loc='lower left', fontsize=7, facecolor=BG2, edgecolor=GRID, labelcolor=TEXT)
        figure.subplots_adjust(left=0.10, right=0.94, bottom=0.05, top=0.95)
        self._fit_view()
        (west, east), (south, north) = ax.get_xlim(), ax.get_ylim()
        self._canvas.redraw()

        dx, dy = (east - west) * 0.2, (north - south) * 0.2      # spare for resizing
        bounds = (west - dx, south - dy, east + dx, north + dy)
        threading.Thread(target=self._fetch_basemap, args=(bounds, self._generation),
                         daemon=True).start()

    def show_cursor(self, frame: Optional[TelemetryFrame]):
        if frame is None or not frame.has_fix:
            self._canvas.set_cursor([])
            return
        at = (frame.longitude, frame.latitude)
        self._canvas.set_cursor([
            self._pointer(at, frame.gimbal_yaw, YELLOW, 'CAM', '--'),
            self._pointer(at, frame.heading, ACCENT, 'NOSE', '-'),
            *self._ax.plot(*at, marker='o', color=PIN_RED, markeredgecolor='white',
                           markersize=9, zorder=8, animated=True),
        ])

    def _fit_view(self):
        """Show the whole track at true scale, filling the panel whatever its shape."""
        if self._view is None:
            return
        lon, lat, stretch, width, height = self._view       # sizes in degrees of latitude
        box = self._ax.get_window_extent()
        if box.width < 1 or box.height < 1:
            return
        scale = max(width / box.width, height / box.height)
        self._ax.set_xlim(lon - scale * box.width * stretch / 2, lon + scale * box.width * stretch / 2)
        self._ax.set_ylim(lat - scale * box.height / 2, lat + scale * box.height / 2)

    def _pointer(self, at, degrees: float, colour: str, label: str, line: str):
        """An arrow of fixed screen length; north is up."""
        angle = math.radians(degrees)
        size = self.POINTER_PX * (1.35 if label == 'CAM' else 1.0)
        return self._ax.annotate(
            label, xy=at, xytext=(size * math.sin(angle), size * math.cos(angle)),
            textcoords='offset points', color=colour, fontsize=7, fontweight='bold',
            ha='center', va='center',
            bbox=dict(boxstyle='round,pad=0.15', fc=BG2, ec='none', alpha=0.8),
            arrowprops=dict(arrowstyle='-', color=colour, linewidth=2.2, linestyle=line),
            zorder=7, animated=True)

    # ------------------------------------------------------------------
    def _click(self, event):
        if event.button != 1 or event.inaxes is not self._ax or not self._fix_indices:
            return
        to_screen = self._ax.transData.transform
        pixels = to_screen([(self._frames[i].longitude, self._frames[i].latitude)
                            for i in self._fix_indices])
        gaps = ((pixels - (event.x, event.y)) ** 2).sum(axis=1)
        nearest = int(gaps.argmin())
        if gaps[nearest] <= 40 ** 2:
            self._on_index(self._fix_indices[nearest])

    def _fetch_basemap(self, bounds, generation: int):
        """Background thread. Without a connection the plain background stays."""
        try:
            result = TileService().fetch(bounds, lambda: generation != self._generation)
        except Exception:
            return
        if result:
            self._post(lambda: self._apply_basemap(*result, generation))

    def _apply_basemap(self, image, extent, generation: int):
        if generation != self._generation:
            return
        ax = self._ax
        ax.imshow(image, extent=extent, aspect='auto', interpolation='bilinear', zorder=0)
        self._fit_view()
        ax.grid(False)
        self._canvas.redraw()
