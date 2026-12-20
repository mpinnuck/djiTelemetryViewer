#!/usr/bin/env python3
"""
dji_telemetry_viewer.py  –  DJI Air 3S MP4 Telemetry Viewer. Entry point.

Build commands
source .venv/bin/activate
.venv/bin/pyinstaller --clean --noconfirm "DJI Telemetry Viewer.spec"
cp -r "dist/DJI Telemetry Viewer.app" /Applications/
"""

import os
import sys
import tkinter as tk
from pathlib import Path
from urllib.parse import unquote, urlparse

# Homebrew's ffmpeg is not on PATH when launched from Finder or Spotlight.
for _p in ('/opt/homebrew/bin', '/usr/local/bin'):
    if os.path.isdir(_p) and _p not in os.environ.get('PATH', '').split(os.pathsep):
        os.environ['PATH'] = _p + os.pathsep + os.environ.get('PATH', '')

# Keep matplotlib's font cache in a writable place when packaged.
_mpl_cache = Path.home() / '.dji_telemetry_viewer' / 'matplotlib'
_mpl_cache.mkdir(parents=True, exist_ok=True)
os.environ.setdefault('MPLCONFIGDIR', str(_mpl_cache))

from service.config import Config       # noqa: E402
from view.main_window import MainWindow  # noqa: E402


def create_root() -> tk.Tk:
    """A Tk root with drag and drop if tkinterdnd2 works here, else a plain one."""
    try:
        from tkinterdnd2 import TkinterDnD
        return TkinterDnD.Tk()
    except Exception:
        if tk._default_root is not None:        # left behind by a failed TkDnD start
            tk._default_root.destroy()
        return tk.Tk()


def startup_paths(argv):
    """Return file arguments supplied by Finder or the command line."""
    paths = []
    for argument in argv[1:]:
        if isinstance(argument, bytes):
            argument = os.fsdecode(argument)
        elif not isinstance(argument, str):
            argument = str(argument)
        if argument.startswith('-psn_'):
            continue
        if argument.startswith('file://'):
            argument = unquote(urlparse(argument).path)
        if argument:
            paths.append(argument)
    return paths


def main():
    root = create_root()
    window = MainWindow(root, Config())
    paths = startup_paths(sys.argv)
    if paths:
        root.after(0, lambda: window.open_files(paths))
    root.mainloop()


if __name__ == '__main__':
    main()
