"""
hud_exporter.py  –  HUD video overlay exporter for DJI Telemetry Viewer.

Adapted from srt_viewer. Writes a temporary ASS subtitle file with one line
per telemetry sample (10 Hz) and has ffmpeg burn it into a copy of the MP4.

Heading, speed and vertical speed are the drone's own measurements, so the
heading is where the nose points and stays valid while hovering.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Tuple

from model.telemetry_frame import TelemetryFrame


# ---------------------------------------------------------------------------
# HUD configuration dataclass
# ---------------------------------------------------------------------------

@dataclass
class HudConfig:
    """All user-adjustable HUD parameters."""
    # Field selection
    show_altitude:  bool = True
    show_speed:     bool = True
    show_heading:   bool = True
    show_vspeed:    bool = False   # vertical speed — disabled by default
    show_hag:       bool = False   # height above ground — requires terrain data
    show_gimbal_pitch: bool = False

    # Units
    speed_unit:     str  = 'kmh'   # 'kmh' or 'ms'
    alt_type:       str  = 'rel'   # 'rel' or 'abs'

    # Position — pixel offsets from the chosen corner
    corner:         str  = 'tl'    # 'tl' | 'tr' | 'bl' | 'br'
    margin_x:       int  = 30
    margin_y:       int  = 30

    # Appearance
    font_size:      int  = 22
    font_colour:    str  = 'FFFFFF'   # hex RGB (no #)
    bg_alpha:       int  = 100        # 0=transparent … 255=opaque  (ASS uses hex)
    bold:           bool = True

    # Label prefixes
    label_alt:      str  = 'ALT'
    label_speed:    str  = 'SPD'
    label_heading:  str  = 'HDG'
    label_vspeed:   str  = 'V/S'
    label_hag:      str  = 'HAG'
    label_gimbal:   str  = 'CAM'


# ---------------------------------------------------------------------------
# Per-frame HUD data
# ---------------------------------------------------------------------------

def _bearing_to_compass(deg: float) -> str:
    """Convert a bearing in degrees to an 8-point compass label."""
    pts = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
    idx = int((deg + 22.5) / 45) % 8
    return pts[idx]


@dataclass
class HudFrame:
    """Per-frame data ready for HUD rendering."""
    video_time: float          # seconds from video start
    rel_alt:    float
    abs_alt:    float
    speed_ms:   float
    speed_kmh:  float
    heading:    float             # degrees, where the nose points
    vspeed_ms:  float             # m/s positive=up
    hag_m:      Optional[float]   # height above ground (None if no terrain data)
    gimbal_pitch: float           # degrees, -90 = straight down


def build_hud_frames(frames: List[TelemetryFrame],
                     hags: Optional[List[Optional[float]]] = None) -> List[HudFrame]:
    """Convert telemetry samples to HUD frames; hags is aligned to frames or empty."""
    return [HudFrame(
        video_time   = f.video_time,
        rel_alt      = f.rel_alt,
        abs_alt      = f.abs_alt or 0.0,
        speed_ms     = f.speed_ms,
        speed_kmh    = f.speed_kmh,
        heading      = f.heading,
        vspeed_ms    = f.climb_ms,
        hag_m        = hags[i] if hags else None,
        gimbal_pitch = f.gimbal_pitch,
    ) for i, f in enumerate(frames)]


# ---------------------------------------------------------------------------
# ASS subtitle generation
# ---------------------------------------------------------------------------

def _ms_to_ass(seconds: float) -> str:
    """Convert a float seconds value to ASS timestamp  H:MM:SS.cc"""
    total = int(round(seconds * 100))
    s, cs = divmod(total, 100)
    h, s  = divmod(s, 3600)
    m, s  = divmod(s, 60)
    return f'{h}:{m:02d}:{s:02d}.{cs:02d}'


def _hud_line(hf: HudFrame, cfg: HudConfig) -> str:
    """Format one line of HUD text for a frame.

    Fixed-width fields prevent wobble as digit counts change:
      Altitude : 4 chars, no decimal, space-padded (leading zeros blank)
      Speed    : 2 chars, no decimal, space-padded
      Bearing  : 3 chars, no decimal, space-padded
    """
    parts = []
    if cfg.show_altitude:
        alt = hf.abs_alt if cfg.alt_type == 'abs' else hf.rel_alt
        parts.append(f'{cfg.label_alt} {round(alt):4d}m')
    if cfg.show_speed:
        if cfg.speed_unit == 'kmh':
            parts.append(f'{cfg.label_speed} {min(round(hf.speed_kmh), 99):2d}km/h')
        else:
            parts.append(f'{cfg.label_speed} {min(round(hf.speed_ms), 99):2d}m/s')
    if cfg.show_heading:
        hdg = round(hf.heading) % 360
        parts.append(f'{cfg.label_heading} {hdg:3d}\u00b0 {_bearing_to_compass(hdg):<2}')
    if cfg.show_vspeed:
        sign = '+' if hf.vspeed_ms >= 0 else '-'
        parts.append(f'{cfg.label_vspeed} {sign}{round(abs(hf.vspeed_ms)):2d}m/s')
    if cfg.show_hag:
        if hf.hag_m is not None:
            parts.append(f'{cfg.label_hag} {round(hf.hag_m):4d}m')
        else:
            parts.append(f'{cfg.label_hag}  ---m')
    if cfg.show_gimbal_pitch:
        parts.append(f'{cfg.label_gimbal} {round(hf.gimbal_pitch):3d}\u00b0')
    return '  '.join(parts)


def _ass_alignment(corner: str) -> int:
    """Map corner name to ASS alignment integer (numpad layout)."""
    return {'tl': 7, 'tr': 9, 'bl': 1, 'br': 3}.get(corner, 7)


def _ass_position(corner: str, mx: int, my: int, vid_w: int, vid_h: int) -> Tuple[int, int]:
    """Pixel position for the ASS \\pos() tag."""
    if corner == 'tl':
        return mx, my
    elif corner == 'tr':
        return vid_w - mx, my
    elif corner == 'bl':
        return mx, vid_h - my
    else:  # br
        return vid_w - mx, vid_h - my


def write_ass(hud_frames: List[HudFrame],
              cfg: HudConfig,
              out_path: str,
              vid_w: int = 3840,
              vid_h: int = 2160):
    """Write an ASS subtitle file with HUD overlay events."""

    alignment = _ass_alignment(cfg.corner)
    px, py    = _ass_position(cfg.corner, cfg.margin_x, cfg.margin_y, vid_w, vid_h)
    bold_i    = '1' if cfg.bold else '0'
    box_pad   = max(4, cfg.font_size // 6)   # with BorderStyle 3 the 'outline' is the box

    # ASS alpha is inverted (0x00 = opaque, 0xFF = transparent)
    bg_ass_alpha = 255 - cfg.bg_alpha
    bg_alpha_hex = f'{bg_ass_alpha:02X}'

    # ASS colours are BGR, the setting is RGB
    rgb = cfg.font_colour
    bgr = rgb[4:6] + rgb[2:4] + rgb[0:2]

    header = f"""\
[Script Info]
ScriptType: v4.00+
PlayResX: {vid_w}
PlayResY: {vid_h}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: HUD,Courier New,{cfg.font_size},&H00{bgr},&H000000FF,&H{bg_alpha_hex}000000,&H{bg_alpha_hex}000000,{bold_i},0,0,0,100,100,0,0,3,{box_pad},0,{alignment},0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines = [header]
    pos_tag = f'{{\\pos({px},{py})}}'

    for i, hf in enumerate(hud_frames):
        start = _ms_to_ass(hf.video_time)
        # End = next frame's start time (or +0.1s for last frame)
        if i + 1 < len(hud_frames):
            end = _ms_to_ass(hud_frames[i + 1].video_time)
        else:
            end = _ms_to_ass(hf.video_time + 0.1)

        text = _hud_line(hf, cfg)
        lines.append(f'Dialogue: 0,{start},{end},HUD,,0,0,0,,{pos_tag}{text}\n')

    with open(out_path, 'w', encoding='utf-8') as fh:
        fh.writelines(lines)


# ---------------------------------------------------------------------------
# ffmpeg burn-in
# ---------------------------------------------------------------------------

def probe_video(mp4_path: str) -> Tuple[int, int, float]:
    """Return (width, height, duration_s) for an MP4 using ffprobe.

    DJI MP4s sometimes express 'duration' as a rational string like
    '46800/1000' rather than a plain float, so we handle both forms.
    Falls back to reading 'duration' from the format section if the
    video stream omits it.
    """
    import json

    def _parse_dur(val) -> float:
        if val is None:
            return 0.0
        s = str(val)
        if '/' in s:
            num, den = s.split('/', 1)
            return float(num) / float(den) if float(den) else 0.0
        try:
            return float(s)
        except ValueError:
            return 0.0

    # Ask ffprobe for both streams AND format so we have a duration fallback
    cmd = [
        'ffprobe', '-v', 'quiet',
        '-print_format', 'json',
        '-show_streams', '-show_format',
        mp4_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return 3840, 2160, 0.0
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return 3840, 2160, 0.0

    w, h, dur = 3840, 2160, 0.0
    for stream in data.get('streams', []):
        if stream.get('codec_type') == 'video':
            w   = int(stream.get('width',  3840))
            h   = int(stream.get('height', 2160))
            dur = _parse_dur(stream.get('duration'))
            break

    # If stream duration is missing/zero, fall back to container duration
    if dur <= 0.0:
        dur = _parse_dur(data.get('format', {}).get('duration'))

    return w, h, dur


def burn_hud(
    mp4_path: str,
    ass_path: str,
    out_path: str,
    progress_cb: Optional[Callable[[float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    total_frames: Optional[int] = None,
    quality: str = 'hq',
) -> None:
    """Run ffmpeg to burn ASS subtitles into the video.

    Design notes
    ------------
    * stderr is redirected to a background drain thread so its pipe buffer
      never fills and blocks ffmpeg (the root cause of the progress-bar hang
      on long 4K encodes).
    * -progress pipe:2 sends key=value progress lines to stderr, read via
      read line-by-line on the calling thread.
    * The subtitles filter path must NOT be wrapped in shell-style single
      quotes when using list-form Popen — they would be passed literally to
      ffmpeg and cause a file-not-found error on macOS/Linux.
    * ASS files are written to the OS temp directory, which never contains
      colons or backslashes, so no path escaping is needed.

    Raises subprocess.CalledProcessError on ffmpeg failure.
    Raises RuntimeError if cancelled.
    """
    if os.path.exists(out_path) and os.path.samefile(mp4_path, out_path):
        raise ValueError('Choose a different name: the export would overwrite the original clip.')

    _, _, duration_s = probe_video(mp4_path)

    # Build the subtitles filter value — no shell quoting; this is a list arg.
    # On Windows, backslashes in the path must be doubled for the lavfi parser.
    import platform as _platform
    if _platform.system() == 'Windows':
        safe_ass = ass_path.replace('\\', '/').replace(':', '\\:')
    else:
        safe_ass = ass_path  # temp path is always safe on macOS/Linux

    # Encoder selection based on quality setting:
    #   'fast'  = H264 hardware  60Mbps  — fastest, good quality
    #   'hq'    = H264 hardware 120Mbps  — near-original, default
    #   'hevc'  = HEVC hardware  70Mbps  — matches source codec/bitrate
    #             NOTE: hevc_videotoolbox may fall back to software with the
    #             subtitles filter (-12908 session error), which is very slow.
    if quality == 'hevc':
        vf_filter = f'subtitles={safe_ass},format=p010le'
        cmd = [
            'ffmpeg', '-y',
            '-i', mp4_path,
            '-vf', vf_filter,
            '-c:v', 'hevc_videotoolbox',
            '-b:v', '70M',
            '-allow_sw', '1',
            '-tag:v', 'hvc1',
            '-realtime', '0',
            '-c:a', 'copy',
            out_path,
        ]
    else:
        bitrate = '60M' if quality == 'fast' else '120M'
        vf_filter = f'subtitles={safe_ass},format=yuv420p'
        cmd = [
            'ffmpeg', '-y',
            '-i', mp4_path,
            '-vf', vf_filter,
            '-c:v', 'h264_videotoolbox',
            '-b:v', bitrate,
            '-maxrate', bitrate,
            '-realtime', '0',
            '-c:a', 'copy',
            out_path,
        ]

    # Two separate pipes — stdout discarded, stderr read for progress + errors.
    # Do NOT use -progress pipe:N; ffmpeg writes progress to stderr by default
    # when stderr is a pipe, which is what we want.
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )

    # Cancel monitor — SIGKILL, polled every 250 ms
    _cancelled = threading.Event()

    def _watch_cancel():
        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                _cancelled.set()
                try:
                    proc.kill()
                except OSError:
                    pass
                return
            threading.Event().wait(0.25)

    cancel_thread = threading.Thread(target=_watch_cancel, daemon=True)
    cancel_thread.start()

    # Read stderr — contains both ffmpeg progress stats and error messages.
    # ffmpeg writes "frame=N fps=N ... time=HH:MM:SS.ss ..." to stderr.
    time_pat  = re.compile(r'time=(\d+):(\d+):(\d+\.\d+)')
    _last_pct = -1.0
    _stderr_lines: list = []
    while True:
        line = proc.stderr.readline()
        if line == '' and proc.poll() is not None:
            break
        if line:
            _stderr_lines.append(line)
        m = time_pat.search(line)
        if m and progress_cb and duration_s > 0:
            h, mn, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
            elapsed = h * 3600 + mn * 60 + s
            pct = min(99.0, elapsed / duration_s * 100)
            if pct > _last_pct:
                _last_pct = pct
                progress_cb(pct)

    proc.wait()
    cancel_thread.join(timeout=1)

    if _cancelled.is_set():
        try:
            import os as _os
            _os.unlink(out_path)
        except OSError:
            pass
        raise RuntimeError('Export cancelled.')

    if proc.returncode != 0:
        stderr_text = ''.join(_stderr_lines[-40:])
        raise subprocess.CalledProcessError(proc.returncode, cmd,
                                            stderr=stderr_text)

    if progress_cb:
        progress_cb(100.0)


# ---------------------------------------------------------------------------
# Preview frame rendering (PIL → numpy for matplotlib)
# ---------------------------------------------------------------------------

def render_preview_frame(
    mp4_path: str,
    hf: HudFrame,
    cfg: HudConfig,
    target_w: int = 800,
) -> Optional[Any]:
    """Extract one video frame and composite a HUD text overlay using PIL.

    Returns an H×W×3 uint8 numpy array suitable for matplotlib imshow,
    or None if extraction fails.
    """
    try:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont

        # ------ extract frame with ffmpeg ------
        fd, png_path = tempfile.mkstemp(suffix='.png')
        os.close(fd)
        try:
            ts = max(0.0, hf.video_time)
            subprocess.run(
                ['ffmpeg', '-y', '-ss', str(ts),
                 '-i', mp4_path,
                 '-vframes', '1',
                 '-q:v', '2',
                 png_path],
                capture_output=True, check=True
            )
            img = Image.open(png_path).convert('RGB')
        finally:
            try:
                os.unlink(png_path)
            except OSError:
                pass

        vid_w, vid_h = img.size

        # ------ scale for preview ------
        scale = target_w / vid_w
        prev_w = target_w
        prev_h = int(vid_h * scale)
        img    = img.resize((prev_w, prev_h), Image.LANCZOS)
        mx     = int(cfg.margin_x * scale)
        my     = int(cfg.margin_y * scale)
        fs     = max(10, int(cfg.font_size * scale))

        # ------ draw HUD ------
        draw = ImageDraw.Draw(img, 'RGBA')

        try:
            font = ImageFont.truetype('/System/Library/Fonts/Courier.ttc', fs)
        except (IOError, OSError):
            try:
                font = ImageFont.truetype('/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf', fs)
            except (IOError, OSError):
                font = ImageFont.load_default()

        text = _hud_line(hf, cfg)

        # measure text
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        pad = int(6 * scale)

        # position
        if cfg.corner == 'tl':
            tx, ty = mx, my
        elif cfg.corner == 'tr':
            tx, ty = prev_w - mx - tw, my
        elif cfg.corner == 'bl':
            tx, ty = mx, prev_h - my - th
        else:
            tx, ty = prev_w - mx - tw, prev_h - my - th

        # background box
        bg_alpha = cfg.bg_alpha
        draw.rectangle(
            [tx - pad, ty - pad, tx + tw + pad, ty + th + pad],
            fill=(0, 0, 0, bg_alpha)
        )

        # text
        fc = (int(cfg.font_colour[0:2], 16),
              int(cfg.font_colour[2:4], 16),
              int(cfg.font_colour[4:6], 16), 255)
        draw.text((tx, ty), text, font=font, fill=fc)

        return np.array(img.convert('RGB'))

    except Exception:
        import traceback; traceback.print_exc()
        return None
