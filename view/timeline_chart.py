"""
timeline_chart.py  –  One time-series chart with a draggable cursor.
"""

import tkinter as tk
from typing import Callable, List, Optional, Sequence, Tuple

from view.blit_canvas import BlitCanvas
from view.theme import BG2, PIN_RED, SUBTEXT, TEXT, style_axes


class TimelineChart:

    def __init__(self, parent: tk.Widget, on_time: Callable[[float], None]):
        """on_time(seconds) is called when the user clicks or drags."""
        self._on_time = on_time
        self._dragging = False
        self._canvas = BlitCanvas(parent, (5, 2))
        self._ax = self._canvas.figure.add_subplot(111)
        self._canvas.on_resize(self._set_margins)
        style_axes(self._ax)
        self._canvas.connect('button_press_event', self._press)
        self._canvas.connect('motion_notify_event', self._drag)
        self._canvas.connect('button_release_event', self._release)

    def plot(self, times: Sequence[float],
             series: List[Tuple[str, Sequence[Optional[float]], str]],
             ylabel: str, fill: bool = False, zero_line: bool = False):
        """series = [(label, values, colour)]; None values leave a gap."""
        import numpy as np
        ax = self._ax
        self._canvas.forget_cursor()
        ax.clear()
        style_axes(ax)
        minutes = np.asarray(times, dtype=float) / 60
        for i, (label, values, colour) in enumerate(series):
            data = np.array([np.nan if v is None else v for v in values], dtype=float)
            if fill and i == 0:
                ax.fill_between(minutes, data, alpha=0.25, color=colour, linewidth=0)
            ax.plot(minutes, data, color=colour, linewidth=1.2, label=label,
                    linestyle='-' if i == 0 else '--')
        if zero_line:
            ax.axhline(0, color=SUBTEXT, linewidth=0.6)
        if len(series) > 1:
            ax.legend(loc='lower right', bbox_to_anchor=(1, 1), fontsize=7, ncols=len(series),
                      frameon=False, borderaxespad=0.1, labelcolor=TEXT)
        ax.set_ylabel(ylabel, color=SUBTEXT, fontsize=7)
        ax.set_xlabel('Time (min)', color=SUBTEXT, fontsize=7)
        ax.set_xlim(0, max(minutes[-1], 0.01))
        self._canvas.redraw()

    def show_cursor(self, seconds: Optional[float], points: List[Tuple[Optional[float], str]]):
        """points = [(value, text)]; seconds=None hides the cursor."""
        if seconds is None:
            self._canvas.set_cursor([])
            return
        x = seconds / 60
        right = x > sum(self._ax.get_xlim()) / 2
        artists = [self._ax.axvline(x, color=TEXT, alpha=0.5, linewidth=1.0, animated=True)]
        shown = [(v, t) for v, t in points if v is not None]
        for value, _ in shown:
            artists += self._ax.plot([x], [value], 'o', color=PIN_RED, markersize=4, animated=True)
        if shown:
            artists.append(self._ax.annotate(
                '  '.join(t for _, t in shown), xy=(x, 1), xycoords=('data', 'axes fraction'),
                xytext=(-6 if right else 6, -6), textcoords='offset points',
                ha='right' if right else 'left', va='top', color=TEXT, fontsize=8,
                bbox=dict(boxstyle='round,pad=0.25', fc=BG2, ec=PIN_RED, alpha=0.95),
                animated=True))
        self._canvas.set_cursor(artists)

    # ------------------------------------------------------------------
    def _set_margins(self, width: float, height: float):
        """Margins in pixels, the same on every chart so their time axes line up."""
        dpi = self._canvas.figure.dpi / 100
        self._canvas.figure.subplots_adjust(
            left=52 * dpi / width, right=1 - 14 * dpi / width,
            bottom=min(0.45, 34 * dpi / height), top=max(0.55, 1 - 18 * dpi / height))

    def _press(self, event):
        if event.button == 1 and event.inaxes:
            self._dragging = True
            self._on_time(event.xdata * 60)

    def _drag(self, event):
        if self._dragging and event.inaxes:
            self._on_time(event.xdata * 60)

    def _release(self, event):
        if event.button == 1:
            self._dragging = False
