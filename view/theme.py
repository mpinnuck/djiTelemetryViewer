"""
theme.py  –  Colours and ttk styles (same palette as srt_viewer).
"""

import platform
from tkinter import ttk

# Fixed-width font that is always installed (SF Mono is not visible to Tk by default)
MONO = {'Darwin': 'Menlo', 'Windows': 'Consolas'}.get(platform.system(), 'DejaVu Sans Mono')

BG       = '#1e1e2e'   # dark panel background
BG2      = '#2a2a3e'   # slightly lighter panel
ACCENT   = '#7eb8f7'   # blue accent
GREEN    = '#a6e3a1'
YELLOW   = '#f9e2af'
RED      = '#f38ba8'
PIN_RED  = '#ff3b30'
MAUVE    = '#cba6f7'
TEXT     = '#cdd6f4'
SUBTEXT  = '#8b90a8'
GRID     = '#313244'
STATUS   = '#11111b'


def apply_theme(root):
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background=BG, foreground=TEXT, font=('SF Pro Display', 11))
    style.configure('TButton', background=BG2, relief='flat', padding=6)
    style.map('TButton', background=[('active', ACCENT), ('pressed', ACCENT)],
              foreground=[('active', BG)])
    for name in ('TRadiobutton', 'TCheckbutton'):
        style.configure(name, indicatorbackground=BG2, indicatorforeground=BG)
        style.map(name, background=[('active', BG2)],
                  indicatorbackground=[('selected', ACCENT)])
    style.configure('TEntry', fieldbackground=BG2, insertcolor=TEXT)
    style.configure('Toolbar.TFrame', background=BG2)
    for name in ('TLabel', 'TRadiobutton'):
        style.configure(f'Toolbar.{name}', background=BG2)
    style.configure('Status.TLabel', background=STATUS, foreground=SUBTEXT, font=('SF Pro Display', 10))
    style.configure('TProgressbar', troughcolor=BG2, background=ACCENT)
    style.configure('TCombobox', fieldbackground=BG2, background=BG2, arrowcolor=TEXT)
    style.map('TCombobox', fieldbackground=[('readonly', BG2)], foreground=[('readonly', TEXT)])
    style.configure('Explorer.Treeview', background=BG2, fieldbackground=BG2, foreground=TEXT,
                    font=(MONO, 10))
    style.map('Explorer.Treeview', background=[('selected', ACCENT)], foreground=[('selected', BG)])
    style.configure('Explorer.Treeview.Heading', background=BG2, foreground=TEXT, relief='flat',
                    font=(MONO, 10, 'bold'))
    root.option_add('*TCombobox*Listbox.background', BG2)
    root.option_add('*TCombobox*Listbox.foreground', TEXT)


def style_axes(ax):
    ax.set_facecolor(BG2)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    ax.tick_params(colors=SUBTEXT, labelsize=8)
    ax.grid(color=GRID, linewidth=0.5, linestyle='--')
