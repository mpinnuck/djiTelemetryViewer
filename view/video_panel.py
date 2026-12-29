"""
video_panel.py  –  The clip's picture for the selected moment, with play and pause.

Paused, the frame at the selected time is decoded by ffmpeg (requests made while
one is running are merged, so dragging a chart stays responsive). Playing, one
ffmpeg process streams frames at a low frame rate and drives the selection, so
the map and charts follow the video.
"""

import io
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional, Tuple

from PIL import Image, ImageTk

from export.hud_exporter import probe_video
from view.theme import SUBTEXT


class VideoPanel:

    FRAME_W = 640
    PLAY_FPS = 15
    SEEK_TOLERANCE_S = 0.35     # while playing, selections this near the playhead are ignored

    def __init__(self, parent: tk.Widget, post: Callable[[Callable], None],
                 select_time: Callable[[float], None]):
        self._post = post
        self._select_time = select_time
        self._path = ''
        self._duration = 0.0
        self._size: Optional[Tuple[int, int]] = None
        self._time = 0.0
        self._image: Optional[Image.Image] = None
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._playing = False
        self._token = 0                 # bumped to discard results of superseded work
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._wanted: Optional[Tuple[str, float, int]] = None
        self._fetching = False

        self._button = ttk.Button(parent, text='▶  Play', command=self.toggle)
        self._button.pack(side=tk.BOTTOM, pady=(2, 4))
        self._canvas = tk.Canvas(parent, bg='black', highlightthickness=0, height=150)
        self._canvas.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 2))
        self._canvas.bind('<Configure>', lambda event: self._draw())
        self._message('No clip loaded')

    # ---- Public -------------------------------------------------------

    def load(self, path: str, duration: float):
        self.stop()
        self._path, self._duration, self._size, self._time = path, duration, None, 0.0
        self._image = None
        if shutil.which('ffmpeg') is None:
            self._message('ffmpeg not found\n(brew install ffmpeg)')
            return
        self._message('Loading video…')
        self._request_frame(0.0)

    def show_time(self, seconds: float):
        """The selection moved to `seconds`."""
        if not self._path:
            return
        if self._playing:
            if abs(seconds - self._time) > self.SEEK_TOLERANCE_S:
                self._start_playing(seconds)
            return
        self._time = seconds
        self._request_frame(seconds)

    def toggle(self):
        if self._playing:
            self.stop()
        elif self._path and shutil.which('ffmpeg'):
            at_end = self._time >= self._duration - 0.3
            self._start_playing(0.0 if at_end else self._time)

    def stop(self):
        with self._lock:
            self._token += 1
            proc, self._proc = self._proc, None
        if proc is not None:
            proc.kill()
        self._playing = False
        self._button.config(text='▶  Play')

    def clear(self):
        self.stop()
        with self._lock:
            self._wanted = None
        self._path = ''
        self._image = None
        self._message('Clip moved to Trash')

    # ---- Drawing ------------------------------------------------------

    def _message(self, text: str):
        self._canvas.delete('all')
        self._canvas.create_text(self._canvas.winfo_width() // 2, self._canvas.winfo_height() // 2,
                                 text=text, fill=SUBTEXT, justify='center', tags='message')

    def _set_image(self, image: Image.Image):
        self._image = image
        self._draw()

    def _draw(self):
        width, height = self._canvas.winfo_width(), self._canvas.winfo_height()
        if self._image is None:
            self._canvas.coords('message', width // 2, height // 2)
            return
        scale = min(width / self._image.width, height / self._image.height)
        size = (max(1, int(self._image.width * scale)), max(1, int(self._image.height * scale)))
        self._photo = ImageTk.PhotoImage(self._image.resize(size, Image.BILINEAR))
        self._canvas.delete('all')
        self._canvas.create_image(width // 2, height // 2, image=self._photo)

    # ---- Single frames ------------------------------------------------

    def _request_frame(self, seconds: float):
        with self._lock:
            self._wanted = (self._path, seconds, self._token)
            if self._fetching:
                return
            self._fetching = True
        threading.Thread(target=self._fetch_loop, daemon=True).start()

    def _fetch_loop(self):
        while True:
            with self._lock:
                job, self._wanted = self._wanted, None
                if job is None:
                    self._fetching = False
                    return
            path, seconds, token = job
            image = self._grab(path, seconds)
            self._post(lambda image=image, token=token: self._grabbed(token, image))

    def _grabbed(self, token: int, image: Optional[Image.Image]):
        if token == self._token and image is not None:
            self._set_image(image)

    def _grab(self, path: str, seconds: float) -> Optional[Image.Image]:
        cmd = ['ffmpeg', '-v', 'error', '-ss', f'{max(0.0, seconds):.3f}', '-i', path,
               '-frames:v', '1', '-vf', f'scale={self.FRAME_W}:-2',
               '-f', 'image2pipe', '-c:v', 'mjpeg', '-q:v', '3', '-']
        try:
            result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
            return Image.open(io.BytesIO(result.stdout)).convert('RGB') if result.stdout else None
        except (OSError, ValueError):
            return None

    # ---- Playback -----------------------------------------------------

    def _start_playing(self, seconds: float):
        self.stop()
        self._playing = True
        self._time = seconds
        self._button.config(text='⏸  Pause')
        with self._lock:
            token = self._token
        threading.Thread(target=self._play_worker, args=(self._path, seconds, token),
                         daemon=True).start()

    def _play_worker(self, path: str, start: float, token: int):
        if self._size is None:
            width, height, _ = probe_video(path)
            self._size = (self.FRAME_W, max(2, round(height * self.FRAME_W / width / 2) * 2))
        width, height = self._size
        cmd = ['ffmpeg', '-v', 'error', '-ss', f'{start:.3f}', '-re', '-i', path,
               '-vf', f'fps={self.PLAY_FPS},scale={width}:{height}',
               '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-']
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL)
        except OSError:
            self._post(lambda: self._play_ended(token))
            return
        with self._lock:
            if token != self._token:
                proc.kill()
                return
            self._proc = proc

        size, count = width * height * 3, 0
        while True:
            data = proc.stdout.read(size)
            if len(data) < size:
                break
            seconds = start + count / self.PLAY_FPS
            count += 1
            self._post(lambda data=data, seconds=seconds:
                       self._play_frame(token, (width, height), data, seconds))
        proc.wait()
        self._post(lambda: self._play_ended(token))

    def _play_frame(self, token: int, size: Tuple[int, int], data: bytes, seconds: float):
        if token != self._token:
            return
        self._time = seconds
        self._set_image(Image.frombytes('RGB', size, data))
        self._select_time(seconds)

    def _play_ended(self, token: int):
        if token == self._token:
            self.stop()
