"""
blit_canvas.py  –  Matplotlib canvas whose cursor moves without redrawing the plot.

The finished plot is kept as a bitmap. Moving the cursor restores the bitmap
and draws only the cursor on top, so scrubbing stays smooth on long flights.
"""

import tkinter as tk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from view.theme import BG


class BlitCanvas:

    def __init__(self, parent: tk.Widget, figsize):
        self.figure = Figure(figsize=figsize, facecolor=BG)
        self._canvas = FigureCanvasTkAgg(self.figure, master=parent)
        self._canvas.get_tk_widget().configure(bg=BG, highlightthickness=0)
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 2))
        self._background = None
        self._cursor: list = []             # artists; must be created with animated=True
        self._canvas.mpl_connect('draw_event', self._on_draw)

    def connect(self, event: str, handler):
        self._canvas.mpl_connect(event, handler)

    def on_resize(self, handler):
        """handler(width, height) in pixels, called now and whenever the size changes."""
        self._canvas.mpl_connect('resize_event', lambda e: handler(e.width, e.height))
        handler(*self.figure.bbox.size)

    def redraw(self):
        self._canvas.draw_idle()

    def set_cursor(self, artists: list):
        """Replace the cursor artists and show them."""
        for old in self._cursor:
            old.remove()
        self._cursor = artists
        if self._background is not None:
            self._canvas.restore_region(self._background)
            self._draw_cursor()
            self._canvas.blit(self.figure.bbox)

    def forget_cursor(self):
        """Call after clearing the axes, which has already removed the artists."""
        self._cursor = []
        self._background = None

    def _on_draw(self, _event):
        self._background = self._canvas.copy_from_bbox(self.figure.bbox)
        self._draw_cursor()

    def _draw_cursor(self):
        for artist in self._cursor:
            self.figure.draw_artist(artist)
