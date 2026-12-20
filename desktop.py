"""
desktop.py  –  Opening files with the operating system.
"""

import os
import platform
import subprocess


def open_file(path: str):
    system = platform.system()
    if system == 'Darwin':
        subprocess.Popen(['open', path])
    elif system == 'Windows':
        os.startfile(path)
    else:
        subprocess.Popen(['xdg-open', path])


def reveal_file(path: str):
    """Show the file in Finder/Explorer."""
    system = platform.system()
    try:
        if system == 'Darwin':
            subprocess.Popen(['open', '-R', path])
        elif system == 'Windows':
            subprocess.Popen(['explorer', '/select,', path])
        else:
            subprocess.Popen(['xdg-open', os.path.dirname(path)])
    except OSError:
        pass
