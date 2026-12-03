"""Light and dark colour themes. Dark mode uses ttk's clam theme, which honours colour overrides on
every platform; light mode switches back to the platform's original theme."""

import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk


@dataclass(frozen=True)
class Palette:
    canvas: str
    text: str
    muted: str
    faint: str
    track: str
    border: str


LIGHT = Palette(canvas="white", text="black", muted="#555555", faint="#888888", track="#444444", border="#999999")
DARK = Palette(canvas="#1e1e1e", text="#e6e6e6", muted="#b0b0b0", faint="#8c8c8c", track="#8a8a8a", border="#6a6a6a")

_BG = "#2b2b2b"
_FIELD = "#3c3c3c"
_FG = "#e6e6e6"
_HOVER = "#4a4a4a"
_SELECT = "#4a6fa5"

_DARK_STYLE: dict[str, dict[str, str]] = {
    ".": {"background": _BG, "foreground": _FG, "fieldbackground": _FIELD, "troughcolor": _FIELD,
          "selectbackground": _SELECT, "selectforeground": "#ffffff", "insertcolor": _FG,
          "bordercolor": "#555555", "lightcolor": _FIELD, "darkcolor": _BG, "arrowcolor": _FG},
    "TButton": {"background": _FIELD, "foreground": _FG},
    "TCheckbutton": {"background": _BG, "foreground": _FG, "indicatorbackground": _FIELD},
    "TNotebook.Tab": {"background": _FIELD, "foreground": _FG},
    "TCombobox": {"fieldbackground": _FIELD, "background": _FIELD, "foreground": _FG},
    "TScrollbar": {"background": _FIELD, "troughcolor": _BG},
    "TScale": {"background": _BG, "troughcolor": _FIELD},
    "Treeview": {"background": "#333333", "fieldbackground": "#333333", "foreground": _FG},
    "Treeview.Heading": {"background": _FIELD, "foreground": _FG},
}
_DARK_MAPS: dict[str, dict[str, list[tuple[str, str]]]] = {
    "TButton": {"background": [("active", _HOVER), ("pressed", "#2e2e2e")], "foreground": [("disabled", "#777777")]},
    "TCheckbutton": {"background": [("active", _BG)], "indicatorbackground": [("selected", _SELECT)]},
    "TNotebook.Tab": {"background": [("selected", _BG), ("active", _HOVER)]},
    "TCombobox": {"fieldbackground": [("readonly", _FIELD)], "selectbackground": [("readonly", _FIELD)]},
    "Treeview": {"background": [("selected", _SELECT)], "foreground": [("selected", "#ffffff")]},
}
_LISTBOX_OPTIONS = {
    False: {"*Listbox.background": "white", "*Listbox.foreground": "black"},
    True: {"*Listbox.background": _FIELD, "*Listbox.foreground": _FG, "*Listbox.selectBackground": _SELECT},
}


def apply_ttk_theme(style: ttk.Style, dark: bool, light_theme: str) -> None:
    root: tk.Misc = style.master
    style.theme_use("clam" if dark else light_theme)
    if dark:
        for name, options in _DARK_STYLE.items():
            style.configure(name, **options)
        for name, maps in _DARK_MAPS.items():
            style.map(name, **maps)
    for pattern, color in _LISTBOX_OPTIONS[dark].items():
        root.option_add(pattern, color)
