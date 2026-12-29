"""
main_window.py  –  Main window (View).

  ┌──────────────────────────────────────────────────┐
  │  Toolbar                                         │
  ├────────────────────────┬─────────────────────────┤
  │  Flight path           │  Flight summary         │
  │                        ├─────────────────────────┤
  │                        │  Altitude               │
  │                        ├─────────────────────────┤
  │                        │  Speed                  │
  ├────────────────────────┼─────────────────────────┤
  │  Selected moment       │  Heading / gimbal / ... │
  ├────────────────────────┴─────────────────────────┤
  │  Status bar                                      │
  └──────────────────────────────────────────────────┘
"""

import os
import re
import tempfile
import tkinter as tk
import webbrowser
from tkinter import ttk, filedialog, messagebox
from typing import List
from urllib.parse import unquote, urlparse

from send2trash import send2trash

from service.config import Config
from view.desktop import open_file
from view.file_explorer import FileExplorer
from view.hud_dialog import HudExportDialog
from view.map_panel import MapPanel
from view.theme import (ACCENT, BG, BG2, GREEN, MAUVE, MONO, SUBTEXT, TEXT, YELLOW, apply_theme)
from view.timeline_chart import TimelineChart
from view.ui_dispatcher import UiDispatcher
from view.video_panel import VideoPanel
from viewmodel.hud_view_model import HudViewModel
from viewmodel.telemetry_view_model import TelemetryViewModel

APP_VERSION = '3.1'
_READOUT_LABELS = re.compile(r'(?<!\S)(?:ALT|HAG|SPD|V/S|HDG|TRK|PITCH|ROLL|CAM)(?=\s)')


class MainWindow:

    def __init__(self, root: tk.Tk, config: Config):
        self.root = root
        self.config = config
        self._dispatcher = UiDispatcher(root)
        self._vm = TelemetryViewModel(config, self._dispatcher.post)
        self._temp_files: List[str] = []
        self._loading_path = ''

        self._setup_window()
        self._build_toolbar()
        self._build_statusbar()
        self._build_main_area()
        self._build_loading_popup()
        self._bind_view_model()
        self._setup_file_opening()
        self._show_text(self._summary, self._vm.summary_text())
        self._show_readout()
        self._status('Open or drop an original DJI MP4 to begin.')

    # ---- Construction -------------------------------------------------

    def _setup_window(self):
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w = min(self.config.get('window_width', 1400) + FileExplorer.WIDTH, sw)
        h = min(self.config.get('window_height', 900), sh - 60)
        self.root.title('DJI Air 3S  –  MP4 Telemetry Viewer')
        self.root.geometry(f'{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 3)}')
        self.root.minsize(min(1000 + FileExplorer.WIDTH, sw), 680)
        self.root.configure(bg=BG)
        self.root.protocol('WM_DELETE_WINDOW', self._on_close)
        apply_theme(self.root)

    def _build_toolbar(self):
        bar = ttk.Frame(self.root, style='Toolbar.TFrame', padding=(8, 6))
        bar.pack(side=tk.TOP, fill=tk.X)
        for text, command in (('📂  Open MP4', self._open_dialog),
                              ('💾  Export CSV', self._export_csv),
                              ('🌍  Export KML', self._export_kml),
                              ('🗺️  Google Maps', self._open_google_maps),
                              ('🌐  Google Earth', self._open_google_earth),
                              ('🎬  Export HUD Video', self._open_hud_dialog)):
            ttk.Button(bar, text=text, command=command).pack(side=tk.LEFT, padx=3)

        ttk.Label(bar, text=f'v{APP_VERSION}', style='Toolbar.TLabel',
                  foreground=SUBTEXT).pack(side=tk.RIGHT, padx=(8, 4))
        self._speed_var = self._toggle(bar, 'Speed:', 'speed_unit', (('km/h', 'kmh'), ('m/s', 'ms')))
        self._alt_var = self._toggle(bar, 'Altitude:', 'alt_type',
                                     (('Relative', 'rel'), ('Absolute', 'abs')))

    def _toggle(self, bar, label: str, key: str, options) -> tk.StringVar:
        var = tk.StringVar(value=self.config.get(key))

        def changed():
            self.config.set(key, var.get())
            self._draw_charts()
            self._on_selection()

        for text, value in reversed(options):
            ttk.Radiobutton(bar, text=text, variable=var, value=value, command=changed,
                            style='Toolbar.TRadiobutton').pack(side=tk.RIGHT, padx=2)
        ttk.Label(bar, text=label, style='Toolbar.TLabel').pack(side=tk.RIGHT, padx=(12, 2))
        return var

    def _build_statusbar(self):
        bar = ttk.Frame(self.root)
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        self._status_var = tk.StringVar()
        ttk.Label(bar, textvariable=self._status_var, style='Status.TLabel',
                  padding=(8, 3)).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._progress_var = tk.DoubleVar(value=0)
        self._progress_bar = ttk.Progressbar(bar, variable=self._progress_var,
                                             maximum=100, length=200)

    def _build_loading_popup(self):
        self._loading_popup = tk.Label(self.root, text='Loading…', bg=BG2, fg=TEXT,
                                       font=('SF Pro Display', 18), padx=40, pady=20,
                                       highlightthickness=2, highlightbackground=ACCENT)

    def _show_loading_popup(self):
        self._loading_popup.place(relx=0.5, rely=0.5, anchor=tk.CENTER)
        self._loading_popup.lift()
        self.root.update_idletasks()       # paint it before the load starts competing for time

    def _build_main_area(self):
        area = ttk.Frame(self.root)
        area.pack(fill=tk.BOTH, expand=True)
        self._explorer = FileExplorer(
            area, self.config.get('last_explorer_dir') or self.config.get('last_mp4_dir')
            or os.path.expanduser('~'),
            self._open_explorer_file, self._delete_files, self._dispatcher.restart,
            self._remember_explorer_directory)
        self._explorer.pack(side=tk.LEFT, fill=tk.Y)
        paned = tk.PanedWindow(area, orient=tk.HORIZONTAL, bg=BG, sashwidth=6, sashrelief='flat')
        paned.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        left = ttk.Frame(paned)
        paned.add(left, minsize=520, stretch='always')
        self._heading(left, 'FLIGHT PATH', ACCENT)
        self._readout = tk.Text(left, bg=BG2, fg=TEXT, font=(MONO, 11), height=2,
                                relief='flat', state='disabled', wrap='none',
                                padx=8, pady=6, highlightthickness=0, takefocus=0,
                                cursor='arrow')
        self._readout.tag_configure('label', foreground=SUBTEXT)
        self._readout.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(2, 4))
        left_split = tk.PanedWindow(left, orient=tk.VERTICAL, bg=BG, sashwidth=6, sashrelief='flat')
        left_split.pack(fill=tk.BOTH, expand=True)
        frame = ttk.Frame(left_split)
        left_split.add(frame, minsize=250, stretch='always')
        self._map = MapPanel(frame, self._dispatcher.post, self._vm.select_index)
        frame = ttk.Frame(left_split)
        left_split.add(frame, minsize=200, height=300, stretch='always')
        self._heading(frame, 'VIDEO', ACCENT)
        self._video = VideoPanel(frame, self._dispatcher.post, self._vm.select_time)

        right = tk.PanedWindow(paned, orient=tk.VERTICAL, bg=BG, sashwidth=6, sashrelief='flat')
        paned.add(right, minsize=440, width=600, stretch='always')

        frame = ttk.Frame(right)
        right.add(frame, minsize=215, stretch='never')
        self._heading(frame, 'FLIGHT SUMMARY', ACCENT)
        self._summary = tk.Text(frame, bg=BG2, fg=TEXT, font=(MONO, 11), relief='flat',
                                state='disabled', wrap='none', height=11, padx=8, pady=4,
                                highlightthickness=0)
        self._summary.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 4))

        frame = self._chart_frame(right)
        self._alt_title = self._heading(frame, 'ALTITUDE', GREEN)
        self._alt_chart = TimelineChart(frame, self._vm.select_time)

        frame = self._chart_frame(right)
        self._speed_title = self._heading(frame, 'SPEED', YELLOW)
        self._speed_chart = TimelineChart(frame, self._vm.select_time)

        frame = self._chart_frame(right)
        labels = {label: key for key, (label, _) in self._vm.CHARTS.items()}
        self._third_var = tk.StringVar(value=self._vm.CHARTS[self._vm.third_chart][0])
        box = ttk.Combobox(frame, textvariable=self._third_var, values=list(labels),
                           state='readonly', width=32)
        box.pack(anchor=tk.W, padx=8, pady=(4, 0))

        def changed(_event):
            self.config.set('third_chart', labels[self._third_var.get()])
            box.selection_clear()
            self._draw_third()
            self._on_selection()
        box.bind('<<ComboboxSelected>>', changed)
        self._third_chart = TimelineChart(frame, self._vm.select_time)

    def _remember_explorer_directory(self, directory: str):
        if self.config.get('last_explorer_dir') != directory:
            self.config.set('last_explorer_dir', directory)
            self.config.save_config()

    @staticmethod
    def _chart_frame(parent: tk.PanedWindow) -> ttk.Frame:
        frame = ttk.Frame(parent)
        parent.add(frame, minsize=130, stretch='always')
        return frame

    @staticmethod
    def _heading(parent, text: str, colour: str) -> ttk.Label:
        label = ttk.Label(parent, text=text, foreground=colour, font=('SF Pro Display', 10, 'bold'))
        label.pack(anchor=tk.W, padx=8, pady=(4, 2))
        return label

    def _bind_view_model(self):
        self._vm.on_load_progress = self._progress_var.set
        self._vm.on_load_complete = self._on_load_complete
        self._vm.on_load_error = self._on_load_error
        self._vm.on_terrain = self._on_terrain
        self._vm.on_selection = self._on_selection
        shortcuts = {
            '<Left>':        lambda e: self._step(e, -10),
            '<Right>':       lambda e: self._step(e, 10),
            '<Shift-Left>':  lambda e: self._step(e, -1),
            '<Shift-Right>': lambda e: self._step(e, 1),
            '<space>':       self._toggle_video,
        }
        for key, handler in shortcuts.items():
            # The file list binds them too, so its own key handling can't change the selection.
            for widget in (self.root, self._explorer.tree):
                widget.bind(key, handler)

    def _step(self, event, step: int):
        if event.widget.winfo_toplevel() is self.root:
            self._vm.step_selection(step)
            return 'break'

    def _toggle_video(self, event):
        if event.widget.winfo_toplevel() is self.root:
            if self._vm.loaded:
                self._video.toggle()
            return 'break'

    # ---- Opening files ------------------------------------------------

    def _setup_file_opening(self):
        if hasattr(self.root, 'drop_target_register'):
            try:
                self.root.drop_target_register('DND_Files')
                self.root.dnd_bind('<<Drop>>', self._on_drop)
            except tk.TclError:
                pass

    def open_files(self, paths):
        """Open the first usable MP4; explain if there is none."""
        normalized = []
        for path in paths:
            if isinstance(path, bytes):
                path = os.fsdecode(path)
            else:
                path = os.fspath(path)
            if path.startswith('file://'):
                path = unquote(urlparse(path).path)
            if path:
                normalized.append(path)

        for path in normalized:
            if self._vm.is_supported(path):
                self._load(path)
                return
        if any(p.lower().endswith('.srt') for p in normalized):
            self._status('This viewer reads the MP4 itself. Open the clip, not its SRT file.')
        elif normalized:
            self._status(f'Not an MP4 file, or not found: {normalized[0]}')

    def _open_dialog(self):
        path = filedialog.askopenfilename(
            title='Open DJI MP4',
            initialdir=self.config.get('last_mp4_dir') or os.path.expanduser('~'),
            filetypes=[('DJI MP4', '*.mp4 *.MP4'), ('All files', '*.*')])
        self._dispatcher.restart()
        if path:
            self._load(path)

    def _open_explorer_file(self, path: str):
        real_path = os.path.realpath(path)
        if real_path == self._loading_path:
            return
        if (not self._loading_path and self._vm.loaded and self._vm.is_supported(path)
                and real_path == os.path.realpath(self._vm.filepath)):
            return
        self.open_files([path])

    def _on_drop(self, event):
        paths = []
        for item in self.root.tk.splitlist(event.data):
            paths.append(unquote(urlparse(item).path) if item.startswith('file://') else item)
        self.open_files(paths)
        return event.action

    def _load(self, path: str):
        directory = os.path.dirname(os.path.abspath(path))
        if directory != self._explorer.directory:
            self._explorer.show_directory(directory)
        self._progress_var.set(0)
        self._progress_bar.pack(side=tk.RIGHT, padx=8)
        self._status(f'Reading telemetry from {os.path.basename(path)} …')
        self._loading_path = os.path.realpath(path)
        self._show_loading_popup()
        self._vm.load_file(path)

    @staticmethod
    def _matching_subtitles(paths: List[str]):
        matches = {path: [] for path in paths}
        directories = {}
        for path in paths:
            directory = os.path.dirname(os.path.abspath(path))
            stem = os.path.splitext(os.path.basename(path))[0]
            directories.setdefault(directory, {}).setdefault(stem, []).append(path)
        for directory, stems in directories.items():
            with os.scandir(directory) as entries:
                for entry in entries:
                    stem, extension = os.path.splitext(entry.name)
                    if extension.lower() == '.srt' and stem in stems and entry.is_file():
                        for path in stems[stem]:
                            matches[path].append(entry.path)
        for subtitles in matches.values():
            subtitles.sort()
        return matches

    def _delete_files(self, paths: List[str]):
        if any(self._loading_path == os.path.realpath(path) for path in paths):
            messagebox.showinfo('Clip is loading',
                                'Wait for the clip to finish loading before deleting the selection.')
            self._dispatcher.restart()
            return
        try:
            subtitles = self._matching_subtitles(paths)
        except OSError as error:
            messagebox.showerror('Cannot find SRT files', str(error))
            self._dispatcher.restart()
            return
        open_path = os.path.realpath(self._vm.filepath) if self._vm.loaded else ''
        has_open = any(os.path.realpath(path) == open_path for path in paths)
        detail = ('\n\nThe open clip will stop playing, and another clip in the folder will be opened '
                  'if there is one.' if has_open else '')
        if len(paths) == 1:
            question = f'Move {os.path.basename(paths[0])} to the Trash?'
        else:
            names = '\n'.join(os.path.basename(path) for path in paths[:10])
            if len(paths) > 10:
                names += f'\n... and {len(paths) - 10} more'
            question = f'Move {len(paths)} clips to the Trash?\n\n{names}'
        subtitle_count = len({subtitle for files in subtitles.values() for subtitle in files})
        if subtitle_count:
            noun = 'file' if subtitle_count == 1 else 'files'
            question += f'\n\n{subtitle_count} matching SRT {noun} will also be moved to the Trash.'
        confirmed = messagebox.askyesno(
            'Delete clips', question + detail, icon='warning')
        self._dispatcher.restart()
        if not confirmed:
            return
        errors = []
        moved = []
        attempted_subtitles = set()
        for path in paths:
            is_open = open_path and os.path.realpath(path) == open_path
            try:
                if not os.path.isfile(path):
                    raise OSError('The file no longer exists or is not a regular file.')
                if is_open:
                    self._video.stop()
                send2trash(path)
            except OSError as error:
                errors.append(f'{os.path.basename(path)}: {error}')
                continue
            moved.append(path)
            if is_open:
                self._video.clear()
            for subtitle in subtitles[path]:
                if subtitle in attempted_subtitles:
                    continue
                attempted_subtitles.add(subtitle)
                try:
                    send2trash(subtitle)
                except OSError as error:
                    errors.append(f'{os.path.basename(subtitle)}: {error}')
        if moved:
            if len(paths) == 1:
                self._status(f'Moved {os.path.basename(paths[0])} to the Trash.')
            else:
                self._status(f'Moved {len(moved)} of {len(paths)} clips to the Trash.')
            self._explorer.refresh_after_delete(moved)
        if errors:
            messagebox.showerror('Cannot delete clips', '\n'.join(errors))
            self._dispatcher.restart()

    # ---- ViewModel events (UI thread) --------------------------------

    def _loaded_text(self) -> str:
        return f'{os.path.basename(self._vm.filepath)}  –  {len(self._vm.frames):,} samples'

    def _on_load_complete(self):
        self._loading_path = ''
        self._progress_bar.pack_forget()
        try:
            self._show_clip()
        finally:
            self._loading_popup.place_forget()

    def _show_clip(self):
        vm = self._vm
        name = os.path.basename(vm.filepath)
        self.root.title(f'{name}  –  DJI Telemetry Viewer')
        self._show_text(self._summary, vm.summary_text())
        self._map.show(vm.frames, name, 'Take-off' if vm.stats.starts_at_takeoff else 'Clip start')
        self._video.load(vm.filepath, vm.times[-1])
        self._draw_charts()
        self._draw_third()
        self._on_selection()
        self._status(self._loaded_text() + ('   fetching terrain…' if vm.terrain_state == 'fetching'
                                            else '   no GPS fix, so no map or height above ground'))

    def _on_load_error(self, message: str):
        self._loading_path = ''
        self._loading_popup.place_forget()
        self._progress_bar.pack_forget()
        self._status('The clip could not be opened.')
        messagebox.showerror('Cannot open clip', message)
        self._dispatcher.restart()

    def _on_terrain(self, error: str):
        text = self._loaded_text()
        if error:
            text += f'   height above ground unavailable: {error[:90]}'
        elif self._vm.hag_approximate:
            text += '   HAG is approximate: the clip neither starts nor ends near the ground'
        self._status(text)
        self._draw_altitude()
        self._on_selection()

    def _on_selection(self):
        vm = self._vm
        frame, i = vm.selected_frame, vm.selected
        self._show_readout()
        if not vm.loaded:
            return
        self._map.show_cursor(frame)
        if frame is not None:
            self._video.show_time(frame.video_time)
        if frame is None:
            for chart in (self._alt_chart, self._speed_chart, self._third_chart):
                chart.show_cursor(None, [])
            return
        altitude, speed = self._altitudes[i], self._speeds[i]
        points = [(altitude, '' if altitude is None else f'{altitude:.1f} m')]
        if vm.hags and vm.hags[i] is not None:
            points.append((vm.hags[i], f'HAG {vm.hags[i]:.0f} m'))
        self._alt_chart.show_cursor(frame.video_time, points)
        self._speed_chart.show_cursor(frame.video_time, [(speed, f'{speed:.1f} {vm.speed_label}')])
        self._third_chart.show_cursor(frame.video_time, [
            (values[i], '' if values[i] is None else f'{label} {values[i]:.1f}')
            for label, values in self._third])

    # ---- Drawing ------------------------------------------------------

    def _draw_charts(self):
        self._draw_altitude()
        if self._vm.loaded:
            self._speeds = self._vm.speeds()
            self._speed_title.config(text=f'GROUND SPEED  ({self._vm.speed_label})')
            self._speed_chart.plot(self._vm.times, [('Speed', self._speeds, YELLOW)],
                                   self._vm.speed_label, fill=True)

    def _draw_altitude(self):
        vm = self._vm
        if not vm.loaded:
            return
        self._altitudes = vm.altitudes()
        relative = self.config.get('alt_type') != 'abs'
        series = [('Relative' if relative else 'Absolute', self._altitudes, GREEN)]
        title = f'ALTITUDE  (m, {"relative" if relative else "absolute"})'
        if vm.hags:
            about = ' approx.' if vm.hag_approximate else ''
            series.append(('HAG' + about, vm.hags, ACCENT))
            title += f'  AND HEIGHT ABOVE GROUND{about}'
        self._alt_title.config(text=title)
        self._alt_chart.plot(vm.times, series, 'm', fill=relative)

    def _draw_third(self):
        vm = self._vm
        if not vm.loaded:
            return
        self._third = vm.third_series()
        colours = (ACCENT, YELLOW, MAUVE)
        self._third_chart.plot(vm.times, [(n, v, c) for (n, v), c in zip(self._third, colours)],
                               vm.CHARTS[vm.third_chart][1], zero_line=vm.third_chart != 'heading')

    @staticmethod
    def _show_text(widget: tk.Text, text: str):
        widget.config(state='normal')
        widget.delete('1.0', tk.END)
        widget.insert(tk.END, text)
        widget.config(state='disabled')

    def _show_readout(self):
        text = self._vm.readout_text()
        self._show_text(self._readout, text)
        for match in _READOUT_LABELS.finditer(text):
            self._readout.tag_add('label', f'1.0+{match.start()} chars',
                                  f'1.0+{match.end()} chars')

    def _status(self, message: str):
        self._status_var.set(message)

    # ---- Export -------------------------------------------------------

    def _require_clip(self) -> bool:
        if not self._vm.loaded:
            messagebox.showinfo('No clip loaded', 'Open an MP4 first.')
        return self._vm.loaded

    def _export(self, kind: str, suffix: str, writer):
        if not self._require_clip():
            return
        base = os.path.splitext(os.path.basename(self._vm.filepath))[0]
        ext = f'.{kind.lower()}'
        path = filedialog.asksaveasfilename(
            title=f'Export {kind}', initialfile=f'{base}_{suffix}{ext}', defaultextension=ext,
            initialdir=self.config.get('last_export_dir') or os.path.expanduser('~'),
            filetypes=[(f'{kind} files', f'*{ext}')])
        self._dispatcher.restart()
        if not path:
            return
        try:
            writer(path)
            self.config.set('last_export_dir', os.path.dirname(path))
            self._status(f'Exported {os.path.basename(path)}')
        except (OSError, RuntimeError) as e:
            messagebox.showerror(f'Export {kind}', str(e))

    def _export_csv(self):
        self._export('CSV', 'telemetry', self._vm.export_csv)

    def _export_kml(self):
        self._export('KML', 'track', self._vm.export_kml)

    def _temp_file(self, suffix: str) -> str:
        fd, path = tempfile.mkstemp(suffix=suffix, prefix='dji_telemetry_')
        os.close(fd)
        self._temp_files.append(path)
        return path

    def _open_google_maps(self):
        if not self._require_clip():
            return
        try:
            html = self._vm.google_maps_html()
            path = self._temp_file('.html')
            with open(path, 'w', encoding='utf-8') as file:
                file.write(html)
            webbrowser.open(f'file://{path}')
        except (OSError, RuntimeError) as e:
            messagebox.showerror('Google Maps', str(e))

    def _open_google_earth(self):
        if not self._require_clip():
            return
        try:
            path = self._temp_file('.kml')
            self._vm.export_kml(path)
            open_file(path)
        except (OSError, RuntimeError) as e:
            messagebox.showerror('Google Earth', str(e))

    def _open_hud_dialog(self):
        if self._require_clip():
            HudExportDialog(self.root, self.config, HudViewModel(self._vm))

    # ---- Close --------------------------------------------------------

    def _on_close(self):
        self._video.stop()
        for path in self._temp_files:
            try:
                os.remove(path)
            except OSError:
                pass
        width = self.root.winfo_width()
        if not (width >= self.root.winfo_screenwidth() and
                self.config.get('window_width', 1400) + FileExplorer.WIDTH > width):
            self.config.set('window_width', width - FileExplorer.WIDTH)
        self.config.set('window_height', self.root.winfo_height())
        self.config.save_config()
        self._dispatcher.stop()
        self.root.destroy()
