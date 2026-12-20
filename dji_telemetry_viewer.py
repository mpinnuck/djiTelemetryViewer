#!/usr/bin/env python3
"""
dji_telemetry_viewer.py  –  DJI Air 3S MP4 Telemetry Viewer. Entry point.

Build commands
source .venv/bin/activate
.venv/bin/pyinstaller --clean --noconfirm "DJI Telemetry Viewer.spec"
rm -rf "/Applications/DJI Telemetry Viewer.app"
cp -r "dist/DJI Telemetry Viewer.app" /Applications/

"""

import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from pathlib import Path
from urllib.parse import unquote, urlparse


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

    width, height = 420, 150
    screen_width, screen_height = root.winfo_screenwidth(), root.winfo_screenheight()
    root.title('DJI Telemetry Viewer')
    root.geometry(
        f'{width}x{height}+{(screen_width - width) // 2}+{(screen_height - height) // 2}'
    )
    root.resizable(False, False)
    splash = ttk.Frame(root, padding=24)
    splash.pack(fill=tk.BOTH, expand=True)
    ttk.Label(splash, text='Please wait while initializing…').pack(pady=(8, 18))
    progress = ttk.Progressbar(splash, mode='indeterminate', length=320)
    progress.pack()
    progress.start(12)

    pending_paths = []
    app_window = []

    def open_document(*paths):
        if app_window:
            app_window[0].open_files(paths)
        else:
            pending_paths.extend(paths)

    try:
        root.createcommand('::tk::mac::OpenDocument', open_document)
    except tk.TclError:
        pass

    initialized = queue.SimpleQueue()

    def initialize():
        try:
            # Homebrew's ffmpeg is not on PATH when launched from Finder or Spotlight.
            for path in ('/opt/homebrew/bin', '/usr/local/bin'):
                if os.path.isdir(path) and path not in os.environ.get('PATH', '').split(os.pathsep):
                    os.environ['PATH'] = path + os.pathsep + os.environ.get('PATH', '')

            # Keep matplotlib's font cache in a writable place when packaged.
            mpl_cache = Path.home() / '.dji_telemetry_viewer' / 'matplotlib'
            mpl_cache.mkdir(parents=True, exist_ok=True)
            # PyInstaller's runtime hook sets a temporary path; override it so the cache persists.
            os.environ['MPLCONFIGDIR'] = str(mpl_cache)

            from service.config import Config
            from view.main_window import MainWindow

            initialized.put((MainWindow, Config(), None))
        except Exception as error:
            initialized.put((None, None, error))

    def finish_initialization():
        try:
            main_window, config, error = initialized.get_nowait()
        except queue.Empty:
            root.after(50, finish_initialization)
            return

        progress.stop()
        if error is not None:
            messagebox.showerror(
                'Startup failed',
                f'The viewer could not be initialized.\n\n{type(error).__name__}: {error}',
            )
            root.destroy()
            return

        splash.destroy()
        try:
            window = main_window(root, config)
        except Exception as error:
            messagebox.showerror(
                'Startup failed',
                f'The viewer could not be initialized.\n\n{type(error).__name__}: {error}',
            )
            root.destroy()
            return

        app_window.append(window)
        paths = startup_paths(sys.argv) + pending_paths
        if paths:
            root.after_idle(lambda: window.open_files(paths))

    def start_initialization():
        threading.Thread(target=initialize, name='viewer-initialization', daemon=True).start()
        root.after(50, finish_initialization)

    root.after(100, start_initialization)
    root.mainloop()


if __name__ == '__main__':
    main()
