"""Folder browser for opening MP4 clips."""

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from view.theme import ACCENT


class FileExplorer(ttk.Frame):
    WIDTH = 370

    def __init__(self, parent, initial_dir, open_file, delete_files, restart_dispatcher,
                 directory_changed):
        super().__init__(parent, width=self.WIDTH)
        self.pack_propagate(False)
        self._directory = ''
        self._entries = []
        self._sizes = {}
        self._descending = False
        self._quiet_selection = False
        self._open_file = open_file
        self._delete_files = delete_files
        self._restart_dispatcher = restart_dispatcher
        self._directory_changed = directory_changed

        ttk.Label(self, text='FILES', foreground=ACCENT,
                  font=('SF Pro Display', 10, 'bold')).pack(anchor=tk.W, padx=8, pady=(4, 2))
        buttons = ttk.Frame(self)
        buttons.pack(fill=tk.X, padx=4)
        self._sort_var = tk.StringVar(value='Sort: A-Z')
        ttk.Button(buttons, textvariable=self._sort_var, width=9,
                   command=self._toggle_sort).pack(side=tk.LEFT)
        ttk.Button(buttons, text='Up', width=3, command=self._go_up).pack(side=tk.LEFT, padx=4)
        ttk.Button(buttons, text='Refresh', width=7, command=self._refresh).pack(side=tk.LEFT)
        self._path_var = tk.StringVar()
        path_label = ttk.Label(self, textvariable=self._path_var, wraplength=self.WIDTH - 16,
                               foreground=ACCENT, font=('SF Pro Display', 10, 'underline'),
                               cursor='hand2', takefocus=True)
        path_label.pack(fill=tk.X, padx=8, pady=4)
        for event in ('<Button-1>', '<Return>', '<space>'):
            path_label.bind(event, self._choose_folder_from_label)

        listing = ttk.Frame(self)
        listing.pack(fill=tk.BOTH, expand=True, padx=4, pady=(0, 4))
        scrollbar = ttk.Scrollbar(listing, orient=tk.VERTICAL)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree = ttk.Treeview(listing, columns=('name', 'size'), show='headings',
                                 selectmode='extended', style='Explorer.Treeview',
                                 yscrollcommand=scrollbar.set)
        self.tree.heading('name', text='Name', anchor=tk.W)
        self.tree.heading('size', text='Size', anchor=tk.E)
        self.tree.column('name', width=220, minwidth=80, stretch=True)
        self.tree.column('size', width=75, minwidth=60, stretch=False, anchor=tk.E)
        self.tree.pack(fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.tree.yview)
        self.tree.bind('<<TreeviewSelect>>', self._on_selection_changed)
        self.tree.bind('<Double-Button-1>', self._activate_clicked)
        self.tree.bind('<Return>', self._activate)
        self.tree.bind('<Button-2>', self._show_context_menu)
        self.tree.bind('<Button-3>', self._show_context_menu)
        if self.tk.call('tk', 'windowingsystem') == 'aqua':
            self.tree.bind('<Control-Button-1>', self._show_context_menu)
            self.tree.bind('<Command-Button-1>', self._toggle_selection)
        self._context_menu = tk.Menu(self, tearoff=False)
        self._context_menu.add_command(label='Delete')
        self._show_initial_directory(initial_dir)

    @property
    def directory(self):
        return self._directory

    def _show_initial_directory(self, directory):
        requested = candidate = os.path.abspath(directory)
        # The remembered folder may be gone, e.g. an ejected card: show what is left of its path,
        # but keep it remembered for next time.
        while not os.path.isdir(candidate) and candidate != os.path.dirname(candidate):
            candidate = os.path.dirname(candidate)
        if not (self.show_directory(candidate, remember=candidate == requested)
                or self.show_directory(os.path.expanduser('~'), remember=False)):
            self._path_var.set('Choose a folder…')

    def show_directory(self, directory, remember=True) -> bool:
        directory = os.path.abspath(directory)
        try:
            entries = []
            sizes = {}
            with os.scandir(directory) as scan:
                for entry in scan:
                    if entry.name.startswith('.'):
                        continue
                    if entry.is_dir():
                        entries.append((entry.name, True))
                    elif entry.name.lower().endswith('.mp4') and entry.is_file():
                        entries.append((entry.name, False))
                        sizes[entry.name] = entry.stat().st_size
        except OSError as error:
            messagebox.showerror('Cannot browse folder', str(error))
            return False

        changed = directory != self._directory
        self._directory = directory
        self._entries = entries
        self._sizes = sizes
        self._path_var.set(directory)
        self._render_entries()
        if changed and remember:
            self._directory_changed(directory)
        return True

    def refresh_after_delete(self, paths: list[str]):
        deleted = {os.path.abspath(path) for path in paths}
        indices = [index for index, (name, is_dir) in enumerate(self._entries)
                   if not is_dir and os.path.join(self._directory, name) in deleted]
        if not self.show_directory(self._directory) or not indices:
            return
        files = [index for index, (_, is_dir) in enumerate(self._entries) if not is_dir]
        if not files:
            return
        first_deleted = min(indices)
        index = next((index for index in files if index >= first_deleted), files[-1])
        item = str(index)
        self.tree.selection_set(item)
        self.tree.focus(item)
        self.tree.see(item)
        self._open_selected()

    @staticmethod
    def _format_size(size: int) -> str:
        return f'{size / 1_000_000_000:.1f} GB'

    def _selected_indices(self):
        return tuple(sorted(int(item) for item in self.tree.selection()))

    def _render_entries(self, selected=()):
        def key(entry):
            return entry[0].casefold(), entry[0]

        folders = sorted((entry for entry in self._entries if entry[1]), key=key)
        files = sorted((entry for entry in self._entries if not entry[1]),
                       key=key, reverse=self._descending)
        self._entries = folders + files
        self.tree.delete(*self.tree.get_children())
        if selected:
            self._ignore_selection_events()     # restoring a highlight must not open a clip
        for index, (name, is_dir) in enumerate(self._entries):
            size = '' if is_dir else self._format_size(self._sizes[name])
            self.tree.insert('', tk.END, iid=str(index), values=(f'{name}/' if is_dir else name, size))
            if (name, is_dir) in selected:
                self.tree.selection_add(str(index))

    def _toggle_sort(self):
        selected = {self._entries[index] for index in self._selected_indices()}
        self._descending = not self._descending
        self._sort_var.set('Sort: Z-A' if self._descending else 'Sort: A-Z')
        self._render_entries(selected)

    def _choose_folder(self):
        directory = filedialog.askdirectory(
            title='Choose a folder', initialdir=self._directory or os.path.expanduser('~'))
        self._restart_dispatcher()
        if directory:
            self.show_directory(directory)

    def _choose_folder_from_label(self, _event):
        self._choose_folder()
        return 'break'

    def _go_up(self):
        if self._directory:
            self.show_directory(os.path.dirname(self._directory))

    def _refresh(self):
        if self._directory:
            self.show_directory(self._directory)

    def _on_selection_changed(self, _event=None):
        if not self._quiet_selection:
            self._open_selected()

    def _ignore_selection_events(self):
        # <<TreeviewSelect>> is queued, so the flag must last until Tk is idle again.
        self._quiet_selection = True
        self.tree.after_idle(self._resume_selection_events)

    def _resume_selection_events(self):
        self._quiet_selection = False

    def _open_selected(self):
        selection = self._selected_indices()
        if len(selection) == 1:
            name, is_dir = self._entries[selection[0]]
            if not is_dir:
                self._open_file(os.path.join(self._directory, name))

    def _activate_clicked(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self.tree.selection_set(item)
            self.tree.focus(item)
            return self._activate(event)
        return 'break'

    def _toggle_selection(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self.tree.event_generate('<<ToggleSelection>>', x=event.x, y=event.y)
            self.tree.focus(item)
            self.tree.focus_set()
        return 'break'

    def _show_context_menu(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return 'break'
        index = int(item)
        selection = self._selected_indices()
        if index not in selection:
            if self._entries[index][1]:
                return 'break'
            self._ignore_selection_events()
            self.tree.selection_set(item)
            self.tree.focus(item)
            selection = (index,)
        paths = [os.path.join(self._directory, self._entries[i][0])
                 for i in selection if not self._entries[i][1]]
        if not paths:
            return 'break'
        label = 'Delete' if len(paths) == 1 else f'Delete {len(paths)} files'
        self._context_menu.entryconfigure(0, label=label, command=lambda: self._delete_files(paths))
        try:
            self._context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._context_menu.grab_release()
        return 'break'

    def _activate(self, _event):
        selection = self._selected_indices()
        if not selection:
            return
        name, is_dir = self._entries[selection[0]]
        path = os.path.join(self._directory, name)
        if is_dir:
            self.show_directory(path)
        else:
            self._open_file(path)
        return 'break'
