"""
ui_dispatcher.py  –  Runs functions on the Tk thread on behalf of other threads.

Tk is not thread-safe, so background threads only put work on a queue and the
UI thread polls it.
"""

import queue
import tkinter as tk
import traceback
from typing import Callable


class UiDispatcher:

    INTERVAL_MS = 40

    def __init__(self, root: tk.Tk):
        self._root = root
        self._queue: 'queue.SimpleQueue[Callable]' = queue.SimpleQueue()
        self._after_id = None
        self.restart()

    def post(self, func: Callable):
        """Safe to call from any thread."""
        self._queue.put(func)

    def restart(self):
        """Call after a native file dialog: on macOS they can stop Tk's after() chain."""
        self.stop()
        self._after_id = self._root.after(self.INTERVAL_MS, self._poll)

    def stop(self):
        if self._after_id is not None:
            self._root.after_cancel(self._after_id)
            self._after_id = None

    def _poll(self):
        self._after_id = None
        while True:
            try:
                func = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                func()
            except Exception:
                traceback.print_exc()
        if self._after_id is None:
            self._after_id = self._root.after(self.INTERVAL_MS, self._poll)
