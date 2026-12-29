"""
config.py  –  Persistent JSON configuration for DJI Telemetry Viewer.
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Optional


def _app_data_dir() -> Path:
    if sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    elif sys.platform == 'win32':
        configured = os.environ.get('APPDATA')
        base = Path(configured) if configured else Path.home() / 'AppData' / 'Roaming'
        if not base.is_absolute():
            logging.warning('Ignoring relative APPDATA: %s', base)
            base = Path.home() / 'AppData' / 'Roaming'
    else:
        configured = os.environ.get('XDG_DATA_HOME')
        base = Path(configured) if configured else Path.home() / '.local' / 'share'
        if not base.is_absolute():
            logging.warning('Ignoring relative XDG_DATA_HOME: %s', base)
            base = Path.home() / '.local' / 'share'
    return base / 'DJI Telemetry Viewer'

_DEFAULT_CONFIG = {
    "last_mp4_dir":    "",
    "last_explorer_dir": "",
    "last_export_dir": "",
    "window_width":    1400,
    "window_height":   900,
    "sample_hz":       10,        # telemetry samples read per second (the drone's own rate)
    "speed_unit":      "kmh",     # "kmh" or "ms"
    "alt_type":        "rel",     # "rel" or "abs"
    "third_chart":     "heading", # see TelemetryViewModel.CHARTS

    # HUD export settings
    "hud_show_altitude":     True,
    "hud_show_speed":        True,
    "hud_show_heading":      True,
    "hud_show_vspeed":       False,
    "hud_show_hag":          False,
    "hud_show_gimbal_pitch": False,
    "hud_speed_unit":     "kmh",
    "hud_alt_type":       "rel",
    "hud_corner":         "tl",
    "hud_margin_x":       30,
    "hud_margin_y":       30,
    "hud_font_size":      60,
    "hud_font_colour":    "FFFFFF",
    "hud_bg_alpha":       140,
    "hud_bold":           True,
    "hud_quality":        "hq",
}


class Config:
    """Load/save app configuration from a JSON file."""

    DEFAULT_PATH = _app_data_dir() / 'config.json'

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path is not None else self.DEFAULT_PATH
        self._data: dict = dict(_DEFAULT_CONFIG)
        self.load_config()

    def load_config(self):
        try:
            text = self.path.read_text(encoding='utf-8')
        except FileNotFoundError:
            return
        except (OSError, UnicodeError) as error:
            logging.warning('Cannot read settings from %s: %s', self.path, error)
            return
        try:
            saved = json.loads(text)
        except ValueError as error:
            logging.warning('Cannot parse settings from %s: %s', self.path, error)
            return
        if not isinstance(saved, dict):
            logging.warning('Settings in %s are not a JSON object', self.path)
            return
        self._data.update(saved)

    def save_config(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, indent=2), encoding='utf-8')
        except OSError as error:
            logging.warning('Cannot save settings to %s: %s', self.path, error)

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value):
        self._data[key] = value
