"""
hud_dialog.py  –  Dialog for configuring and running the HUD video export.

Adapted from srt_viewer. The loaded clip is the source, so there is no file to
match up and nothing to parse again.
"""

import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from export.hud_exporter import HudConfig
from service.config import Config
from view.desktop import reveal_file
from view.theme import ACCENT, BG, BG2, GRID, MONO, SUBTEXT, TEXT
from viewmodel.hud_view_model import HudViewModel


class HudExportDialog(tk.Toplevel):
    """Modal-style dialog for configuring and running HUD video export.

    Layout
    ------
    Left column : settings (fields, position, style)
    Right column: preview canvas  + progress / action buttons
    """

    _CORNERS = [('Top-left', 'tl'), ('Top-right', 'tr'),
                ('Bottom-left', 'bl'), ('Bottom-right', 'br')]

    def __init__(self, parent, config: Config, view_model: HudViewModel):
        super().__init__(parent)
        self._root      = parent            # root Tk window
        self._ui_queue  = queue.SimpleQueue()  # background threads post UI events here
        self._polling   = True
        self.config     = config
        self.view_model = view_model

        self.title('Export HUD Video')
        self.configure(bg=BG)
        self.resizable(True, True)

        # Centre over parent
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        dw, dh = 1040, 720
        self.geometry(f'{dw}x{dh}+{px + (pw - dw)//2}+{py + (ph - dh)//2}')

        # State
        self._exporting   = False
        self._poll_id     = None

        # Tkinter vars for settings
        self._show_alt   = tk.BooleanVar(value=bool(config.get('hud_show_altitude', True)))
        self._show_spd   = tk.BooleanVar(value=bool(config.get('hud_show_speed', True)))
        self._show_hdg   = tk.BooleanVar(value=bool(config.get('hud_show_heading', True)))
        self._show_vs    = tk.BooleanVar(value=bool(config.get('hud_show_vspeed', False)))
        self._show_hag   = tk.BooleanVar(value=bool(config.get('hud_show_hag', False)))
        self._show_cam   = tk.BooleanVar(value=bool(config.get('hud_show_gimbal_pitch', False)))
        self._speed_unit = tk.StringVar(value=config.get('hud_speed_unit', 'kmh'))
        self._alt_type   = tk.StringVar(value=config.get('hud_alt_type', 'rel'))
        self._corner     = tk.StringVar(value=config.get('hud_corner', 'tl'))
        self._margin_x   = tk.IntVar(value=int(config.get('hud_margin_x', 30)))
        self._margin_y   = tk.IntVar(value=int(config.get('hud_margin_y', 30)))
        self._font_size  = tk.IntVar(value=int(config.get('hud_font_size', 22)))
        self._font_col   = tk.StringVar(value=config.get('hud_font_colour', 'FFFFFF'))
        self._bg_alpha   = tk.IntVar(value=int(config.get('hud_bg_alpha', 140)))
        self._bold       = tk.BooleanVar(value=bool(config.get('hud_bold', True)))
        self._quality    = tk.StringVar(value=config.get('hud_quality', 'hq'))

        self._progress_var = tk.DoubleVar(value=0)
        self._status_var        = tk.StringVar(value='Rendering preview…')
        self._eta_var           = tk.StringVar(value='')
        self._export_start_time = None
        self._export_start_pct  = 0.0

        # Wire controller HUD callbacks
        view_model.on_export_progress = self._on_export_progress
        view_model.on_export_complete = self._on_export_complete
        view_model.on_export_error    = self._on_export_error

        self._build_ui()
        self.grab_set()   # make modal
        self.focus_set()
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self._restart_poll()
        self.after(100, self._refresh_preview)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        # Pack bottom FIRST so it gets space before outer expands
        bottom = tk.Frame(self, bg=BG, padx=10, pady=4)
        bottom.pack(fill=tk.X, side=tk.BOTTOM)
        status_row = tk.Frame(bottom, bg=BG)
        status_row.pack(fill=tk.X)
        tk.Label(status_row, textvariable=self._status_var,
                 fg=SUBTEXT, bg=BG, font=(MONO, 9)
                 ).pack(side=tk.LEFT, anchor=tk.W)
        tk.Label(status_row, textvariable=self._eta_var,
                 fg=ACCENT, bg=BG, font=(MONO, 9)
                 ).pack(side=tk.RIGHT, anchor=tk.E)
        self._pbar = tk.Canvas(bottom, height=26, bg=BG2,
                               highlightthickness=1,
                               highlightbackground=GRID)
        self._pbar.pack(fill=tk.X, pady=(3, 0))
        self._pbar_pct = 0.0
        self._pbar.bind('<Configure>', lambda e: self._redraw_pbar())

        # ---- outer two-column layout (packed after bottom so it fills remaining space) ----
        outer = ttk.Frame(self, style='TFrame', padding=10)
        outer.pack(fill=tk.BOTH, expand=True)
        outer.columnconfigure(0, weight=0, minsize=310)
        outer.columnconfigure(1, weight=1)
        outer.rowconfigure(0, weight=1)

        left  = ttk.Frame(outer, style='TFrame')
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        right = ttk.Frame(outer, style='TFrame')
        right.grid(row=0, column=1, sticky='nsew')
        right.rowconfigure(1, weight=1)

        self._build_left(left)
        self._build_right(right)

    def _update_eta(self, pct: float):
        """Update the ETA label based on elapsed time and current progress."""
        import time as _time
        if self._export_start_time is None or pct <= 0:
            return
        elapsed = _time.monotonic() - self._export_start_time
        if elapsed < 2.0:
            return   # too early for a reliable estimate
        # pct is 0-100; remaining fraction of total work
        remaining_pct = 100.0 - pct
        if remaining_pct <= 0:
            self._eta_var.set('Almost done…')
            return
        rate = pct / elapsed      # percent per second
        eta_s = remaining_pct / rate
        # Format nicely
        if eta_s < 60:
            eta_str = f'{int(eta_s)}s remaining'
        elif eta_s < 3600:
            m, s = divmod(int(eta_s), 60)
            eta_str = f'{m}m {s:02d}s remaining'
        else:
            h, rem = divmod(int(eta_s), 3600)
            m = rem // 60
            eta_str = f'{h}h {m:02d}m remaining'
        self._eta_var.set(eta_str)

    def _redraw_pbar(self):
        c = self._pbar
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 2:
            return
        c.delete('all')
        # trough
        c.create_rectangle(0, 0, w, h, fill=BG2, outline='')
        # fill
        fw = int(w * self._pbar_pct / 100)
        if fw > 0:
            c.create_rectangle(0, 0, fw, h, fill=ACCENT, outline='')
        # label
        if self._pbar_pct > 0:
            c.create_text(w // 2, h // 2,
                          text=f'{self._pbar_pct:.0f}%',
                          fill=TEXT, font=(MONO, 14))

    def _set_pbar(self, pct: float):
        self._pbar_pct = max(0.0, min(100.0, pct))
        self._redraw_pbar()

    def _section(self, parent, label: str) -> ttk.Frame:
        """Returns a labelled LabelFrame-style container."""
        lf = tk.LabelFrame(parent, text=label,
                           bg=BG, fg=ACCENT,
                           font=('SF Pro Display', 9, 'bold'),
                           relief='flat', bd=1,
                           highlightbackground=GRID,
                           highlightthickness=1,
                           padx=8, pady=6)
        lf.pack(fill=tk.X, pady=(0, 8))
        return lf

    def _row(self, parent, label: str, widget_factory):
        """Two-column label + widget row."""
        f = ttk.Frame(parent, style='TFrame')
        f.pack(fill=tk.X, pady=2)
        ttk.Label(f, text=label, width=16, anchor='w').pack(side=tk.LEFT)
        widget_factory(f).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def _build_left(self, parent):
        mp4_sec = self._section(parent, 'Source clip')
        ttk.Label(mp4_sec, text=os.path.basename(self.view_model.mp4_path),
                  font=(MONO, 10)).pack(anchor='w')

        # ---- Fields ----
        fld = self._section(parent, 'HUD Fields')
        ttk.Checkbutton(fld, text='Altitude', variable=self._show_alt,
                        command=self._settings_changed).pack(anchor='w')
        ttk.Checkbutton(fld, text='Speed', variable=self._show_spd,
                        command=self._settings_changed).pack(anchor='w')
        ttk.Checkbutton(fld, text='Heading (drone nose)', variable=self._show_hdg,
                        command=self._settings_changed).pack(anchor='w')
        ttk.Checkbutton(fld, text='Vertical speed', variable=self._show_vs,
                        command=self._settings_changed).pack(anchor='w')
        ttk.Checkbutton(fld, text='HAG (requires terrain data)',
                        variable=self._show_hag,
                        command=self._settings_changed).pack(anchor='w')

        ttk.Checkbutton(fld, text='Camera tilt (gimbal pitch)', variable=self._show_cam,
                        command=self._settings_changed).pack(anchor='w')

        # ---- Position ----
        pos = self._section(parent, 'Position')
        cf = ttk.Frame(pos, style='TFrame')
        cf.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(cf, text='Corner:', width=10, anchor='w').pack(side=tk.LEFT)
        for label, val in self._CORNERS:
            ttk.Radiobutton(cf, text=label, variable=self._corner,
                            value=val, command=self._settings_changed).pack(side=tk.LEFT, padx=3)

        def _spin_row(parent, label, var):
            f = ttk.Frame(parent, style='TFrame')
            f.pack(fill=tk.X, pady=2)
            ttk.Label(f, text=label, width=14, anchor='w').pack(side=tk.LEFT)
            sb = tk.Spinbox(f, from_=0, to=500, textvariable=var, width=6,
                            bg=BG2, fg=TEXT, insertbackground=TEXT,
                            buttonbackground=BG2, relief='flat',
                            command=self._settings_changed)
            sb.pack(side=tk.LEFT)
            sb.bind('<Return>', lambda _: self._settings_changed())

        _spin_row(pos, 'Margin X (px):', self._margin_x)
        _spin_row(pos, 'Margin Y (px):', self._margin_y)

        # ---- Style ----
        sty = self._section(parent, 'Style')
        _spin_row(sty, 'Font size (pt):', self._font_size)

        col_f = ttk.Frame(sty, style='TFrame')
        col_f.pack(fill=tk.X, pady=2)
        ttk.Label(col_f, text='Colour (hex):', width=14, anchor='w').pack(side=tk.LEFT)
        col_entry = ttk.Entry(col_f, textvariable=self._font_col, width=8,
                              font=(MONO, 10))
        col_entry.pack(side=tk.LEFT)
        col_entry.bind('<Return>', lambda _: self._settings_changed())

        _spin_row(sty, 'BG opacity:', self._bg_alpha)
        ttk.Checkbutton(sty, text='Bold', variable=self._bold,
                        command=self._settings_changed).pack(anchor='w', pady=2)

    def _build_right(self, parent):
        ttk.Label(parent, text='PREVIEW', foreground=ACCENT,
                  font=('SF Pro Display', 9, 'bold')
                  ).grid(row=0, column=0, sticky='w', pady=(0, 4))

        # Preview canvas
        self._preview_frame = tk.Frame(parent, bg=BG2, relief='flat',
                                       height=300)
        self._preview_frame.grid(row=1, column=0, sticky='ew', pady=(0, 4))
        self._preview_frame.grid_propagate(False)
        parent.rowconfigure(1, weight=0)
        parent.columnconfigure(0, weight=1)

        self._preview_label = tk.Label(self._preview_frame,
                                       text='Rendering preview…',
                                       bg=BG2, fg=SUBTEXT,
                                       font=('SF Pro Display', 11))
        self._preview_label.place(relx=0.5, rely=0.5, anchor='center')

        # Buttons
        btn_frame = ttk.Frame(parent, style='TFrame')
        btn_frame.grid(row=2, column=0, pady=(8, 0), sticky='ew')
        btn_frame.columnconfigure(0, weight=1)
        btn_frame.columnconfigure(1, weight=1)
        btn_frame.columnconfigure(2, weight=1)

        self._btn_preview = ttk.Button(btn_frame, text='🔍  Refresh Preview',
                                        command=self._refresh_preview)
        self._btn_preview.grid(row=0, column=0, padx=4, sticky='ew')

        self._btn_export = ttk.Button(btn_frame, text='🎬  Export Video',
                                       command=self._start_export)
        self._btn_export.grid(row=0, column=1, padx=4, sticky='ew')

        self._btn_cancel = ttk.Button(btn_frame, text='✖  Cancel',
                                       command=self._on_close, state='normal')
        self._btn_cancel.grid(row=0, column=2, padx=4, sticky='ew')

        # ---- Units ----
        units = tk.LabelFrame(parent, text='Units',
                              bg=BG, fg=ACCENT, font=('SF Pro Display', 9, 'bold'),
                              relief='flat', bd=1,
                              highlightbackground=GRID, highlightthickness=1,
                              padx=8, pady=6)
        units.grid(row=3, column=0, sticky='ew', pady=(8, 4))
        uf = ttk.Frame(units, style='TFrame')
        uf.pack(fill=tk.X)
        ttk.Label(uf, text='Speed:').pack(side=tk.LEFT)
        ttk.Radiobutton(uf, text='km/h', variable=self._speed_unit,
                        value='kmh', command=self._settings_changed).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(uf, text='m/s', variable=self._speed_unit,
                        value='ms', command=self._settings_changed).pack(side=tk.LEFT)
        af = ttk.Frame(units, style='TFrame')
        af.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(af, text='Altitude:').pack(side=tk.LEFT)
        ttk.Radiobutton(af, text='Relative', variable=self._alt_type,
                        value='rel', command=self._settings_changed).pack(side=tk.LEFT, padx=4)
        ttk.Radiobutton(af, text='Absolute', variable=self._alt_type,
                        value='abs', command=self._settings_changed).pack(side=tk.LEFT)

        # ---- Export Quality ----
        qf = tk.LabelFrame(parent, text='Export Quality',
                           bg=BG, fg=ACCENT, font=('SF Pro Display', 9, 'bold'),
                           relief='flat', bd=1,
                           highlightbackground=GRID, highlightthickness=1,
                           padx=8, pady=6)
        qf.grid(row=4, column=0, sticky='ew', pady=(0, 4))
        ttk.Radiobutton(qf, text='High Quality  (H264 120Mbps — near-original)',
                        variable=self._quality, value='hq').pack(anchor='w')
        ttk.Radiobutton(qf, text='Fast  (H264 60Mbps — good quality, smaller file)',
                        variable=self._quality, value='fast').pack(anchor='w')
        ttk.Radiobutton(qf, text='Match Source  (HEVC 70Mbps — same codec, may be slow)',
                        variable=self._quality, value='hevc').pack(anchor='w')

    # ------------------------------------------------------------------
    # Settings changed → invalidate preview
    # ------------------------------------------------------------------

    def _settings_changed(self):
        if hasattr(self, '_prev_img_label'):
            self._prev_img_label.destroy()
            del self._prev_img_label
        self._preview_label.config(text='Settings changed.\nClick Refresh Preview.')
        self._preview_label.place(relx=0.5, rely=0.5, anchor='center')

    # ------------------------------------------------------------------
    # Preview rendering
    # ------------------------------------------------------------------

    def _refresh_preview(self):
        cfg = self._read_hud_config()
        if cfg is None:
            return
        self._status('Rendering preview…')
        threading.Thread(target=self._preview_worker, args=(cfg,), daemon=True).start()

    def _preview_worker(self, cfg):
        self._ui_queue.put(('preview', self.view_model.preview_frame(cfg, target_w=640)))

    def _show_preview(self, arr):
        if arr is None:
            self._preview_label.config(text='Preview unavailable.')
            self._status('Preview failed. Is ffmpeg installed?  (brew install ffmpeg)')
            return
        try:
            from PIL import Image, ImageTk
            img   = Image.fromarray(arr)
            ph_w  = max(200, self._preview_frame.winfo_width())
            ph_h  = max(150, self._preview_frame.winfo_height())
            scale = min(ph_w / img.width, ph_h / img.height, 1.0)
            nw    = max(1, int(img.width  * scale))
            nh    = max(1, int(img.height * scale))
            img   = img.resize((nw, nh), Image.LANCZOS)
            tk_img = ImageTk.PhotoImage(img)

            # Remove old label/image if present
            if hasattr(self, '_prev_img_label'):
                self._prev_img_label.destroy()
            self._preview_label.place_forget()

            self._prev_img_label = tk.Label(self._preview_frame,
                                            image=tk_img, bg=BG2)
            self._prev_img_label.image = tk_img   # keep reference
            self._prev_img_label.place(relx=0.5, rely=0.5, anchor='center')
            self._status('Preview updated.')
        except Exception as e:
            self._status(f'Preview error: {e}')

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _make_hud_config(self):
        return HudConfig(
            show_altitude = self._show_alt.get(),
            show_speed    = self._show_spd.get(),
            show_heading  = self._show_hdg.get(),
            show_vspeed   = self._show_vs.get(),
            show_hag      = self._show_hag.get(),
            show_gimbal_pitch = self._show_cam.get(),
            speed_unit    = self._speed_unit.get(),
            alt_type      = self._alt_type.get(),
            corner        = self._corner.get(),
            margin_x      = self._margin_x.get(),
            margin_y      = self._margin_y.get(),
            font_size     = self._font_size.get(),
            font_colour   = self._font_col.get().lstrip('#').upper() or 'FFFFFF',
            bg_alpha      = max(0, min(255, self._bg_alpha.get())),
            bold          = self._bold.get(),
        )

    def _read_hud_config(self):
        """The current settings, or None (with a message) if one is invalid."""
        try:
            cfg = self._make_hud_config()
            if len(cfg.font_colour) != 6:
                raise ValueError
            int(cfg.font_colour, 16)
            return cfg
        except (tk.TclError, ValueError):
            messagebox.showwarning('HUD settings', 'Margins, font size and opacity must be whole '
                                   'numbers, and the colour six hex digits such as FFFFFF.',
                                   parent=self)
            return None

    def _start_export(self):
        if self._exporting:
            return

        cfg = self._read_hud_config()
        if cfg is None:
            return
        base = os.path.splitext(self.view_model.mp4_path)[0]
        out_path = filedialog.asksaveasfilename(
            parent=self,
            title='Save HUD Video',
            initialdir=self.config.get('last_export_dir') or os.path.expanduser('~'),
            initialfile=os.path.basename(base) + '_hud.mp4',
            defaultextension='.mp4',
            filetypes=[('MP4 files', '*.mp4')]
        )
        self._restart_poll()   # the native panel suspends Tk's after() chain on macOS
        if not out_path:
            return
        self.config.set('last_export_dir', os.path.dirname(out_path))

        self._exporting = True
        self._btn_export.config(state='disabled')
        self._btn_preview.config(state='disabled')
        self._status('Exporting — ffmpeg encoding…')
        import time as _time
        self._export_start_time = _time.monotonic()
        self._export_start_pct  = 0.0
        self._eta_var.set('')
        self._set_pbar(0)
        self._save_settings()
        self.view_model.export_video(out_path, cfg, self._quality.get())

    # ------------------------------------------------------------------
    # Controller callbacks (fire on background thread → post to queue)
    # ------------------------------------------------------------------

    def _on_export_progress(self, pct: float):
        self._ui_queue.put(('progress', pct))

    def _on_export_complete(self, out_path: str):
        self._ui_queue.put(('export_complete', out_path))

    def _on_export_error(self, msg: str):
        self._ui_queue.put(('export_error', msg))

    # ------------------------------------------------------------------
    # Main-thread UI event pump (called every 100 ms via root.after)
    # ------------------------------------------------------------------

    def _restart_poll(self):
        if self._poll_id is not None:
            self.after_cancel(self._poll_id)
        self._poll_id = self.after(100, self._poll_ui)

    def _poll_ui(self):
        self._poll_id = None
        try:
            while True:
                event, *args = self._ui_queue.get_nowait()
                if event == 'progress':
                    pct = args[0]
                    self._set_pbar(pct)
                    self._update_eta(pct)
                elif event == 'status':
                    self._status_var.set(args[0])
                elif event == 'export_complete':
                    self._eta_var.set('')
                    self._export_start_time = None
                    out_path = args[0]
                    self._exporting = False
                    self._set_pbar(100)
                    self._btn_export.config(state='normal')
                    self._btn_preview.config(state='normal')
                    self._save_settings()
                    self._status_var.set(f'Done! → {os.path.basename(out_path)}')
                    if messagebox.askyesno(
                        'Export Complete',
                        f'HUD video saved:\n{out_path}\n\nOpen in Finder/Explorer?',
                        parent=self,
                    ):
                        reveal_file(out_path)
                elif event == 'export_error':
                    self._eta_var.set('')
                    self._export_start_time = None
                    self._set_pbar(0)
                    msg = args[0]
                    self._exporting = False
                    self._btn_export.config(state='normal')
                    self._btn_preview.config(state='normal')
                    self._btn_cancel.config(state='normal')
                    if 'cancelled' in msg.lower():
                        self._status_var.set(
                            'Export cancelled.  Close the dialog or start a new export.')
                    else:
                        self._status_var.set(f'Error: {msg[:100]}')
                        messagebox.showerror('Export Error', msg, parent=self)
                elif event == 'preview':
                    self._show_preview(args[0])
        except queue.Empty:
            pass
        if self._polling and self._poll_id is None:
            self._restart_poll()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _status(self, msg: str):
        self._status_var.set(msg)

    def _save_settings(self):
        if self._read_hud_config() is None:
            return
        c = self.config
        c.set('hud_show_altitude', self._show_alt.get())
        c.set('hud_show_speed',    self._show_spd.get())
        c.set('hud_show_heading',  self._show_hdg.get())
        c.set('hud_show_vspeed',   self._show_vs.get())
        c.set('hud_show_hag',      self._show_hag.get())
        c.set('hud_show_gimbal_pitch', self._show_cam.get())
        c.set('hud_speed_unit',    self._speed_unit.get())
        c.set('hud_alt_type',      self._alt_type.get())
        c.set('hud_corner',        self._corner.get())
        c.set('hud_margin_x',      self._margin_x.get())
        c.set('hud_margin_y',      self._margin_y.get())
        c.set('hud_font_size',     self._font_size.get())
        c.set('hud_font_colour',   self._font_col.get().lstrip('#').upper() or 'FFFFFF')
        c.set('hud_bg_alpha',      self._bg_alpha.get())
        c.set('hud_bold',          self._bold.get())
        c.set('hud_quality',       self._quality.get())
        c.save_config()

    def _on_close(self):
        if self._exporting:
            if not messagebox.askyesno(
                'Cancel Export?',
                'Export is in progress.  Cancel it?',
                parent=self,
            ):
                return
            # Signal ffmpeg to die, then update UI immediately so the user
            # sees feedback — the worker thread cleans up asynchronously.
            self._status('Cancelling…')
            self._btn_cancel.config(state='disabled')
            self._btn_export.config(state='disabled')
            self.view_model.cancel_export()
            # Do NOT destroy here — let _on_export_error fire and reset
            # state first, then the user can close normally.
            return

        self._polling = False   # stop the poll loop
        self._save_settings()
        self.view_model.detach()
        self.destroy()
