"""
config.py  –  Persistent JSON configuration for DJI Telemetry Viewer.
"""

import json
from pathlib import Path

_DEFAULT_CONFIG = {
    "last_mp4_dir":    "",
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

    DEFAULT_PATH = Path.home() / ".dji_telemetry_viewer" / "config.json"

    def __init__(self, path: Path = DEFAULT_PATH):
        self.path = Path(path)
        self._data: dict = dict(_DEFAULT_CONFIG)
        self.load_config()

    def load_config(self):
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(saved, dict):
                self._data.update(saved)
        except (OSError, ValueError):
            pass    # missing or corrupt: keep the defaults

    def save_config(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, indent=2), encoding='utf-8')
        except OSError:
            pass    # settings are a convenience; never stop the app for them

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value):
        self._data[key] = value
