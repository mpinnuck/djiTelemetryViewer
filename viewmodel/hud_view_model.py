"""
hud_view_model.py  –  ViewModel for the HUD export dialog.

Callbacks fire on a background thread; the dialog queues them for its UI thread.
"""

import os
import subprocess
import tempfile
import threading
from typing import Callable, Optional

from export.hud_exporter import (HudConfig, build_hud_frames, burn_hud, probe_video,
                          render_preview_frame, write_ass)
from viewmodel.telemetry_view_model import TelemetryViewModel


class HudViewModel:

    def __init__(self, telemetry: TelemetryViewModel):
        self.mp4_path = telemetry.filepath
        self._telemetry = telemetry
        self._frames = telemetry.frames
        self._index = telemetry.selected if telemetry.selected is not None else len(self._frames) // 2
        self._cancel = threading.Event()
        self.detach()

    def detach(self):
        self.on_export_progress: Callable[[float], None] = lambda pct: None
        self.on_export_complete: Callable[[str], None]   = lambda path: None
        self.on_export_error:    Callable[[str], None]   = lambda msg: None

    def _hud_frames(self) -> list:
        """Built on demand so height above ground is used once it has arrived."""
        current = self._telemetry.frames is self._frames
        return build_hud_frames(self._frames, self._telemetry.hags if current else None)

    def preview_frame(self, cfg: HudConfig, target_w: int):
        """RGB array of the selected moment (or mid-clip); None if it fails."""
        return render_preview_frame(self.mp4_path, self._hud_frames()[self._index], cfg, target_w)

    def export_video(self, out_path: str, cfg: HudConfig, quality: str):
        self._cancel.clear()
        threading.Thread(target=self._export_worker, args=(out_path, cfg, quality),
                         daemon=True).start()

    def cancel_export(self):
        self._cancel.set()

    def _export_worker(self, out_path: str, cfg: HudConfig, quality: str):
        ass_path: Optional[str] = None
        try:
            width, height, _ = probe_video(self.mp4_path)
            fd, ass_path = tempfile.mkstemp(suffix='.ass', prefix='dji_hud_')
            os.close(fd)
            write_ass(self._hud_frames(), cfg, ass_path, width, height)
            burn_hud(self.mp4_path, ass_path, out_path,
                     progress_cb=lambda pct: self.on_export_progress(pct),
                     cancel_event=self._cancel, quality=quality)
            self.on_export_complete(out_path)
        except FileNotFoundError as e:
            missing = os.path.basename(str(e.filename or ''))
            self.on_export_error('ffmpeg is not installed. In Terminal: brew install ffmpeg'
                                 if missing in ('ffmpeg', 'ffprobe') else str(e))
        except subprocess.CalledProcessError as e:
            self.on_export_error(f'ffmpeg failed:\n{(e.stderr or str(e))[-1500:]}')
        except Exception as e:
            self.on_export_error(str(e))
        finally:
            if ass_path:
                try:
                    os.unlink(ass_path)
                except OSError:
                    pass
