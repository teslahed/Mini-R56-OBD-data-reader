"""Tkinter front end: variable table, animated gauges for polled variables, live values, CSV logging."""

import dataclasses
import queue
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk
from serial.tools import list_ports

from .dde_link import find_cable_port
from .dialogs import ClearDtcsDialog, DtcDescriptionDialog, IdentifyDialog, RangeDialog, ReadDtcsDialog, RenameDialog, SessionNotesDialog
from .dtc import CLEAR_MODULES, ModuleDtcs, describe_code, describe_status, load_notes, order_for_display, read_dtc_log, save_notes, write_dtc_log
from .ecu_info import InfoItem
from .gauges import Gauge, best_columns, fill_grid
from .graphs import GraphPanel, GraphSpec, resolve_specs
from .logger import MAX_FILE_BYTES, CsvLogger, format_elapsed
from .playback import Playback, load_recording
from .reader import Poller, ReadEvent
from .series import Series
from .session_notes import SessionNote, add_session_note
from .stationary_dialog import wizard_addresses
from .settings import SETTINGS_PATH, load_settings, save_settings, Settings
from .theme import DARK, LIGHT, PROGRESS_STYLE, Palette, apply_ttk_theme
from .turbo import GAP_KEY, TURBO_ADDRESSES
from .turbo_tab import TurboTab
from .variables import DEFAULT_PATH, Variable, load_variables, save_variables

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
POLL_INTERVAL_MS = 100
ANIM_INTERVAL_MS = 33
PLAYBACK_TICK_MS = 50
GRAPH_INTERVAL_MS = 250
SPEED_MIN = 0.25
SPEED_MAX = 4.0
SPEED_STEP = 0.25
ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "icon.png"
DTC_NOTES_PATH = Path(__file__).resolve().parent.parent / "dtc_notes.csv"
ABOUT_PATH = Path(__file__).resolve().parent.parent / "about.txt"
ABOUT_IMAGE_PATH = Path(__file__).resolve().parent.parent / "s-l1600.webp"
ABOUT_IMAGE_SIZE = (300, 300)
DTC_LOOKUP_URL = "https://bmwfault.codes/"
DEFAULT_GAUGE_RANGE = (0.0, 100.0)


def _range_cell(value: float | None) -> str:
    return "auto" if value is None else f"{value:g}"


def scale_range(var: Variable) -> tuple[float, float]:
    """Fixed display range for a variable's gauge and graph axis, from variables.csv."""
    lo = DEFAULT_GAUGE_RANGE[0] if var.gauge_min is None else var.gauge_min
    hi = DEFAULT_GAUGE_RANGE[1] if var.gauge_max is None else var.gauge_max
    return lo, hi


MIN_LOG_MB = 0.1
MAX_LOG_MB = 1024.0
NO_DATA = "no data"
COLUMNS = (
    ("poll", "Poll", 60),
    ("name", "Name", 230),
    ("ista", "ISTA name", 170),
    ("value", "Value", 120),
    ("unit", "Unit", 80),
    ("address", "Address", 90),
    ("gauge_min", "Min", 90),
    ("gauge_max", "Max", 90),
)
INFO_COLUMNS = (
    ("label", "Item", 300),
    ("request", "Request", 90),
    ("text", "Value (text)", 260),
    ("hex", "Raw reply", 360),
)
DTC_COLUMNS = (
    ("module", "Module", 70),
    ("code", "Code (raw)", 100),
    ("description", "Description", 280),
    ("status", "Status", 460),
)


def darken_trough(scale: tk.Scale, factor: float = 0.85) -> None:
    red, green, blue = (channel >> 8 for channel in scale.winfo_rgb(scale.cget("troughcolor")))
    scale.configure(troughcolor=f"#{round(red * factor):02x}{round(green * factor):02x}{round(blue * factor):02x}")


def parse_log_size_mb(text: str) -> int:
    try:
        mb = float(text)
    except ValueError:
        mb = float("nan")
    if not MIN_LOG_MB <= mb <= MAX_LOG_MB:
        raise ValueError(f"Max file size must be a number from {MIN_LOG_MB:g} to {MAX_LOG_MB:g} MB.")
    return int(mb * 1024 * 1024)


def next_sort(current: tuple[str, bool] | None, key: str) -> tuple[str, bool] | None:
    """Heading click cycle: ascending, then descending, then back to the default order."""
    if current == (key, False):
        return (key, True)
    if current == (key, True):
        return None
    return (key, False)


def set_heading_arrows(tree: ttk.Treeview, columns: tuple[tuple[str, str, int], ...], sort: tuple[str, bool] | None) -> None:
    for key, heading, _width in columns:
        arrow = ""
        if sort is not None and sort[0] == key:
            arrow = " ▼" if sort[1] else " ▲"
        tree.heading(key, text=heading + arrow)


class ReaderApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Mini R56 OBD data reader")
        self._logo = tk.PhotoImage(master=self, file=str(ICON_PATH))
        self._logo_small = self._logo.subsample(4)
        self.iconphoto(True, self._logo)
        self._settings = load_settings(SETTINGS_PATH)
        self._dtc_notes = load_notes(DTC_NOTES_PATH)
        self._dtc_modules: tuple[ModuleDtcs, ...] = ()
        self._dtc_log_open = False
        self._turbo_prev: dict[int, bool] | None = None
        self.geometry(self._settings.geometry)
        self._variables: dict[int, Variable] = {v.address: v for v in load_variables(DEFAULT_PATH)}
        self._latest: dict[int, bytes] = {}
        self._refused: dict[int, str] = {}
        self._events: "queue.Queue[ReadEvent]" = queue.Queue()
        self._poller: Poller | None = None
        self._watch_override: tuple[int, ...] | None = None
        self._logger: CsvLogger | None = None
        self._gauges: dict[int, Gauge] = {}
        self._search = tk.StringVar(master=self)
        self._polled_only = tk.BooleanVar(master=self, value=False)
        self._hidden: set[int] = set()
        self._playback: Playback | None = None
        self._playback_name = ""
        self._playback_path: Path | None = None
        self._notes: list[SessionNote] = []
        self._shown_row = -1
        self._last_tick = time.monotonic()
        self._speed = tk.DoubleVar(master=self, value=1.0)
        self._port = tk.StringVar(master=self, value=self._settings.port)
        self._history: dict[int, Series] = {}
        self._session_start = time.monotonic()
        self._status = tk.StringVar(master=self, value="Disconnected")
        self._dark_mode = tk.BooleanVar(master=self, value=self._settings.dark_mode)
        self._palette: Palette = DARK if self._settings.dark_mode else LIGHT
        self._build_toolbar()
        self._build_playback_bar()
        self._build_tables()
        self._apply_theme()
        self._update_playback_controls()
        self._refresh_ports()
        self._populate()
        self._refresh_gauges()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(POLL_INTERVAL_MS, self._drain_events)
        self.after(ANIM_INTERVAL_MS, self._animate)
        self.after(PLAYBACK_TICK_MS, self._playback_tick)
        self.after(GRAPH_INTERVAL_MS, self._refresh_graphs)

    def _build_toolbar(self) -> None:
        bar = ttk.Frame(self, padding=(8, 8, 8, 4))
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text="Dark mode", variable=self._dark_mode,
                        command=self._on_dark_mode).pack(side="right")
        ttk.Label(bar, image=self._logo_small).pack(side="left", padx=(0, 6))
        ttk.Label(bar, text="Mini R56 OBD reader", font=("TkDefaultFont", 12, "bold")).pack(side="left", padx=(0, 18))
        ttk.Label(bar, text="Port:").pack(side="left")
        self._port_box = ttk.Combobox(bar, textvariable=self._port, width=18, state="readonly")
        self._port_box.pack(side="left", padx=(4, 4))
        ttk.Button(bar, text="Refresh", command=self._refresh_ports).pack(side="left")
        self._connect_btn = ttk.Button(bar, text="Connect", command=self._toggle_connection)
        self._connect_btn.pack(side="left", padx=(12, 0))
        ttk.Label(bar, textvariable=self._status).pack(side="left", padx=(16, 0))

    def _build_playback_bar(self) -> None:
        bar = ttk.Frame(self, padding=(8, 0, 8, 8))
        bar.pack(fill="x")
        self._log_btn = ttk.Button(bar, text="Start logging", command=self._toggle_logging)
        self._log_btn.pack(side="left")
        ttk.Label(bar, text="Max file (MB):").pack(side="left", padx=(8, 0))
        self._max_mb = tk.StringVar(master=self, value=f"{self._settings.max_log_mb:g}")
        self._max_mb_entry = ttk.Entry(bar, textvariable=self._max_mb, width=6)
        self._max_mb_entry.pack(side="left", padx=(4, 0))
        self._log_elapsed = tk.StringVar(master=self, value="")
        ttk.Label(bar, textvariable=self._log_elapsed, width=8).pack(side="left", padx=(8, 0))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=12)
        ttk.Button(bar, text="Open log...", command=self._open_log).pack(side="left")
        self._play_btn = ttk.Button(bar, text="Play", command=self._toggle_play, state="disabled")
        self._play_btn.pack(side="left", padx=(8, 0))
        self._close_log_btn = ttk.Button(bar, text="Close log", command=self._close_playback, state="disabled")
        self._close_log_btn.pack(side="left", padx=(8, 0))
        ttk.Label(bar, text="Speed:").pack(side="left", padx=(16, 0))
        self._speed_scale = tk.Scale(bar, from_=SPEED_MIN, to=SPEED_MAX, resolution=SPEED_STEP, orient="horizontal",
                                     length=180, showvalue=False, variable=self._speed, command=self._on_speed)
        self._speed_scale.pack(side="left", padx=(4, 0))
        darken_trough(self._speed_scale)
        self._speed_label = ttk.Label(bar, width=5)
        self._speed_label.pack(side="left")
        self._time_label = ttk.Label(bar)
        self._time_label.pack(side="left", padx=(16, 0))
        self._on_speed()
        self._build_seek_bar()
        self._build_crossing_bar()
        self._build_range_bar()

    def _build_seek_bar(self) -> None:
        bar = ttk.Frame(self, padding=(8, 0, 8, 8))
        bar.pack(fill="x")
        self._seek_var = tk.DoubleVar(master=self, value=0.0)
        self._seek = tk.Scale(bar, from_=0, to=1, resolution=0.1, orient="horizontal", showvalue=False,
                              variable=self._seek_var, command=self._on_seek)
        self._seek.pack(fill="x", expand=True)
        darken_trough(self._seek)

    def _build_crossing_bar(self) -> None:
        bar = ttk.Frame(self, padding=(8, 0, 8, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="Threshold crossings of:").pack(side="left")
        self._cross_var = tk.StringVar(master=self)
        self._cross_choices: dict[str, int] = {}
        self._cross_box = ttk.Combobox(bar, textvariable=self._cross_var, state="readonly", width=40)
        self._cross_box.pack(side="left", padx=(6, 0))
        ttk.Label(bar, text="at").pack(side="left", padx=(8, 0))
        self._threshold = tk.StringVar(master=self)
        ttk.Entry(bar, textvariable=self._threshold, width=10).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="< Previous", command=lambda: self._jump_crossing(False)).pack(side="left", padx=(12, 0))
        ttk.Button(bar, text="Next >", command=lambda: self._jump_crossing(True)).pack(side="left", padx=(6, 0))
        self._crossing_msg = tk.StringVar(master=self)
        ttk.Label(bar, textvariable=self._crossing_msg).pack(side="left", padx=(12, 0))

    def _build_range_bar(self) -> None:
        bar = ttk.Frame(self, padding=(8, 0, 8, 8))
        bar.pack(fill="x")
        self._loop_var = tk.BooleanVar(master=self, value=False)
        self._range_var = tk.StringVar(master=self)
        self._range_widgets: list[ttk.Widget] = [
            ttk.Button(bar, text="Set A", command=self._set_a, state="disabled"),
            ttk.Button(bar, text="Set B", command=self._set_b, state="disabled"),
            ttk.Button(bar, text="Clear A-B", command=self._clear_range, state="disabled"),
            ttk.Checkbutton(bar, text="Loop", variable=self._loop_var, command=self._on_loop, state="disabled"),
        ]
        for widget in self._range_widgets:
            widget.pack(side="left", padx=(0, 6))
        ttk.Label(bar, textvariable=self._range_var).pack(side="left", padx=(12, 0))

    def _build_tables(self) -> None:
        notebook = ttk.Notebook(self)
        self._notebook = notebook
        notebook.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        frame = ttk.Frame(notebook, padding=6)
        notebook.add(frame, text="Variables")
        bar = self._build_search(frame)
        self._tree = self._make_tree(frame, COLUMNS)
        self._var_sort: tuple[str, bool] | None = None
        for key, _heading, _width in COLUMNS:
            self._tree.heading(key, command=lambda k=key: self._sort_variables(k))
        buttons = ttk.Frame(bar)
        buttons.pack(side="right")
        ttk.Button(buttons, text="Toggle poll", command=lambda: self._toggle_poll(self._tree)).pack(side="left")
        ttk.Button(buttons, text="Rename selected...", command=self._rename_selected).pack(side="left", padx=6)
        ttk.Button(buttons, text="Identify selected...", command=self._identify_selected).pack(side="left")
        ttk.Label(
            bar,
            text="Double-click a row to toggle polling, or a Min/Max cell to edit its range. Poll = yes means it is read and logged.",
        ).pack(side="right", padx=(0, 12))
        ttk.Button(buttons, text="Edit range...", command=self._edit_selected_ranges).pack(side="left", padx=6)
        self._tree.bind("<Double-1>", self._on_variable_double_click)

        gauge_tab = ttk.Frame(notebook, padding=6)
        notebook.add(gauge_tab, text="Gauges")
        self._gauge_tab = gauge_tab
        self._banner = ttk.Label(gauge_tab, font=("TkDefaultFont", 11, "bold"), foreground="#b35c00")
        self._banner.pack(anchor="w", pady=(0, 6))
        gauge_area = ttk.Frame(gauge_tab)
        gauge_area.pack(fill="both", expand=True)
        gauge_canvas = tk.Canvas(gauge_area, highlightthickness=0, bg=self._palette.canvas)
        gauge_scroll = ttk.Scrollbar(gauge_area, orient="vertical", command=gauge_canvas.yview)
        gauge_canvas.configure(yscrollcommand=gauge_scroll.set)
        gauge_scroll.pack(side="right", fill="y")
        gauge_canvas.pack(side="left", fill="both", expand=True)
        self._gauge_canvas = gauge_canvas
        self._gauge_frame = ttk.Frame(gauge_canvas)
        self._gauge_window = gauge_canvas.create_window((0, 0), window=self._gauge_frame, anchor="nw")
        self._gauge_frame.bind("<Configure>",
                               lambda _e: gauge_canvas.configure(scrollregion=gauge_canvas.bbox("all")))
        gauge_canvas.bind("<Configure>", lambda _e: self.after_idle(self._place_gauges))
        self.bind_all("<MouseWheel>", self._scroll_gauges)
        self.bind_all("<Button-4>", self._scroll_gauges)
        self.bind_all("<Button-5>", self._scroll_gauges)

        graph_tab = ttk.Frame(notebook, padding=6)
        notebook.add(graph_tab, text="Graphs")
        self._graphs = GraphPanel(graph_tab, self._save_settings, self._settings.graph_groups,
                                  self._settings.graph_window_s, self._palette, on_edit=self._edit_graph_range,
                                  on_seek=self._seek_from_graph)
        self._graphs.pack(fill="both", expand=True)

        self._turbo = TurboTab(
            notebook,
            self._palette,
            self._toggle_turbo,
            self._turbo_spec,
            self._edit_turbo_range,
            lambda: (self._settings.gap_min, self._settings.gap_max),
            latest_provider=self._get_latest_decoded,
            is_connected=lambda: self._poller is not None,
            reconnect=self._reconnect_link,
            set_watch=self._set_wizard_watch,
            set_wizard_logging=self._set_wizard_logging,
            variables=self._variables,
            start_log=self._start_wizard_log,
            add_note=self._add_wizard_note,
            finish_log=self._finish_wizard_log,
        )
        notebook.add(self._turbo, text="Turbo")

        dtc_tab = ttk.Frame(notebook, padding=6)
        notebook.add(dtc_tab, text="DTCs")
        self._build_dtc_tab(dtc_tab)

        info_tab = ttk.Frame(notebook, padding=6)
        notebook.add(info_tab, text="Info")
        self._build_info_tab(info_tab)

        notes_tab = ttk.Frame(notebook, padding=6)
        notebook.add(notes_tab, text="Notes")
        self._build_notes_tab(notes_tab)

        about_tab = ttk.Frame(notebook, padding=6)
        notebook.add(about_tab, text="About")
        self._build_about_tab(about_tab)

    def _build_notes_tab(self, frame: ttk.Frame) -> None:
        self._notes_hint = ttk.Label(frame)
        self._notes_hint.pack(anchor="w", pady=(0, 6))
        self._notes_view = tk.Text(frame, height=12, wrap="word", relief="flat", padx=6, pady=6)
        self._notes_view.pack(fill="both", expand=True)
        ttk.Label(frame, text="Add a note to this log:").pack(anchor="w", pady=(8, 2))
        self._note_entry = tk.Text(frame, height=4, wrap="word")
        self._note_entry.pack(fill="x")
        self._add_note_btn = ttk.Button(frame, text="Add note", command=self._add_note)
        self._add_note_btn.pack(anchor="e", pady=(6, 0))
        self._refresh_notes()

    def _refresh_notes(self) -> None:
        open_log = self._playback is not None
        self._notes_hint.configure(
            text=f"Notes for {self._playback_name}" if open_log else "Open a log in playback to view or add notes.",
        )
        if not open_log:
            body = ""
        elif self._notes:
            body = "\n\n".join(f"{note.saved_at}\n{note.text}" for note in self._notes)
        else:
            body = "No notes yet."
        self._notes_view.configure(state="normal")
        self._notes_view.delete("1.0", "end")
        self._notes_view.insert("1.0", body)
        self._notes_view.configure(state="disabled")
        entry_state = "normal" if open_log else "disabled"
        self._note_entry.configure(state=entry_state)
        self._add_note_btn.configure(state=entry_state)

    def _add_note(self) -> None:
        if self._playback_path is None:
            return
        text = self._note_entry.get("1.0", "end").strip()
        if not text:
            return
        self._notes = add_session_note(self._playback_path, text, datetime.now())
        self._note_entry.delete("1.0", "end")
        self._refresh_notes()

    def _offer_session_notes(self, path: Path) -> None:
        dialog = SessionNotesDialog(self)
        self.wait_window(dialog)
        if dialog.result:
            add_session_note(path, dialog.result, datetime.now())
            self._status.set(f"Notes saved to {path.name}")

    def _build_about_tab(self, frame: ttk.Frame) -> None:
        try:
            text = ABOUT_PATH.read_text(encoding="utf-8-sig")
        except OSError:
            text = f"{ABOUT_PATH.name} not found."
        try:
            image = Image.open(ABOUT_IMAGE_PATH)
            image.thumbnail(ABOUT_IMAGE_SIZE)
            self._about_photo = ImageTk.PhotoImage(image)
            ttk.Label(frame, image=self._about_photo).pack(side="right", anchor="n", padx=(6, 0))
        except OSError:
            pass
        box = tk.Text(frame, wrap="word", relief="flat", padx=6, pady=6, bg=self._palette.canvas,
                      fg=self._palette.text, insertbackground=self._palette.text)
        self._about_box = box
        scroll = ttk.Scrollbar(frame, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        box.insert("1.0", text)
        box.configure(state="disabled")

    def _on_dark_mode(self) -> None:
        self._palette = DARK if self._dark_mode.get() else LIGHT
        self._apply_theme()
        self._save_settings()

    def _apply_theme(self) -> None:
        palette = self._palette
        style = ttk.Style(self)
        apply_ttk_theme(style, self._dark_mode.get())
        surface = style.lookup("TFrame", "background")
        for scale in (self._speed_scale, self._seek):
            scale.configure(background=surface, highlightbackground=surface)
        self._gauge_canvas.configure(bg=palette.canvas)
        self._about_box.configure(bg=palette.canvas, fg=palette.text, insertbackground=palette.text)
        for box in (self._notes_view, self._note_entry):
            box.configure(bg=palette.canvas, fg=palette.text, insertbackground=palette.text)
        for gauge in self._gauges.values():
            gauge.set_palette(palette)
        self._graphs.set_palette(palette)
        self._turbo.set_palette(palette)

    def _build_dtc_tab(self, frame: ttk.Frame) -> None:
        bar = ttk.Frame(frame)
        bar.pack(anchor="w", pady=(0, 6))
        self._dtc_btn = ttk.Button(bar, text="Read DTCs", command=self._read_dtcs, state="disabled")
        self._dtc_btn.pack(side="left")
        self._clear_dtc_btn = ttk.Button(bar, text="Clear DTCs", command=self._clear_dtcs, state="disabled")
        self._clear_dtc_btn.pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Describe selected...", command=self._describe_selected).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Look up codes (bmwfault.codes)", command=self._lookup_selected).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(bar, text="Log DTCs", command=self._log_dtcs).pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Open DTC log", command=self._open_dtc_log).pack(side="left", padx=(6, 0))
        self._close_dtc_log_btn = ttk.Button(bar, text="Close DTC log", command=self._close_dtc_log,
                                            state="disabled")
        self._close_dtc_log_btn.pack(side="left", padx=(6, 0))
        self._dtc_msg = tk.StringVar(master=self, value="Connect to the DDE, then click Read DTCs.")
        ttk.Label(bar, textvariable=self._dtc_msg).pack(side="left", padx=(12, 0))
        self._dtc_progress = ttk.Progressbar(frame, mode="determinate", style=PROGRESS_STYLE)
        self._dtc_progress.pack(fill="x", pady=(0, 6))
        self._dtc_tree = self._make_tree(frame, DTC_COLUMNS)
        self._dtc_sort: tuple[str, bool] | None = None
        self._dtc_default: tuple[str, ...] = ()
        for key, _heading, _width in DTC_COLUMNS:
            self._dtc_tree.heading(key, command=lambda k=key: self._sort_dtc_tree(k))

    def _build_info_tab(self, frame: ttk.Frame) -> None:
        bar = ttk.Frame(frame)
        bar.pack(anchor="w", pady=(0, 6))
        self._info_btn = ttk.Button(bar, text="Read ECU info", command=self._read_info, state="disabled")
        self._info_btn.pack(side="left")
        self._info_msg = tk.StringVar(master=self, value="Connect to the DDE, then click Read ECU info.")
        ttk.Button(bar, text="Copy selected", command=self._copy_info_selection).pack(side="left", padx=(12, 0))
        ttk.Label(bar, textvariable=self._info_msg).pack(side="left", padx=(12, 0))
        self._info_tree = self._make_tree(frame, INFO_COLUMNS)
        self._info_tree.bind("<Control-c>", self._copy_info_selection)
        self._info_sort: tuple[str, bool] | None = None
        self._info_default: tuple[str, ...] = ()
        for key, _heading, _width in INFO_COLUMNS:
            self._info_tree.heading(key, command=lambda k=key: self._sort_info_tree(k))

    def _read_info(self) -> None:
        if self._poller is None:
            return
        self._info_msg.set("Reading ECU info...")
        self._poller.request_info()

    def _copy_info_selection(self, event=None) -> None:
        tree = self._info_tree
        rows = [tree.item(iid, "values") for iid in tree.selection()]
        if not rows:
            self._info_msg.set("Select one or more rows to copy.")
            return
        self.clipboard_clear()
        self.clipboard_append("\n".join("\t".join(str(value) for value in row) for row in rows))
        self._info_msg.set(f"Copied {len(rows)} row(s) to the clipboard.")

    def _show_info(self, items: tuple[InfoItem, ...]) -> None:
        tree = self._info_tree
        tree.delete(*tree.get_children())
        for item in items:
            hex_text = item.raw.hex(" ").upper() if item.raw else ""
            tree.insert("", "end", values=(item.label, item.request, item.text, hex_text))
        self._info_default = tuple(tree.get_children())
        self._info_sort = None
        set_heading_arrows(tree, INFO_COLUMNS, self._info_sort)
        readable = sum(1 for item in items if item.raw)
        self._info_msg.set(f"Read {readable} of {len(items)} items.")

    def _sort_info_tree(self, key: str) -> None:
        self._info_sort = next_sort(self._info_sort, key)
        tree = self._info_tree
        if self._info_sort is None:
            order = list(self._info_default)
        else:
            column = [c[0] for c in INFO_COLUMNS].index(key)
            order = sorted(tree.get_children(), key=lambda iid: tree.item(iid, "values")[column].lower(),
                           reverse=self._info_sort[1])
        for index, iid in enumerate(order):
            tree.move(iid, "", index)
        set_heading_arrows(tree, INFO_COLUMNS, self._info_sort)

    def _build_search(self, frame: ttk.Frame) -> ttk.Frame:
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Search:").pack(side="left")
        self._search_entry = ttk.Entry(bar, textvariable=self._search, width=40)
        self._search_entry.pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="Clear", command=self._clear_search).pack(side="left", padx=6)
        ttk.Checkbutton(bar, text="Polled only", variable=self._polled_only,
                        command=self._apply_filter).pack(side="left", padx=(6, 0))
        self._count_label = ttk.Label(bar)
        self._count_label.pack(side="left", padx=(8, 0))
        self._search.trace_add("write", lambda *_: self._apply_filter())
        self._search_entry.bind("<Escape>", lambda _e: self._clear_search())
        self._search_entry.bind("<Return>", lambda _e: self._focus_table())
        self._search_entry.bind("<Down>", lambda _e: self._focus_table())
        self.bind("<Control-f>", lambda _e: self._search_entry.focus_set())
        return bar

    def _clear_search(self) -> None:
        self._search.set("")
        self._search_entry.focus_set()

    def _focus_table(self) -> None:
        children = self._tree.get_children()
        if not children:
            return
        self._tree.focus_set()
        self._tree.selection_set(children[0])
        self._tree.focus(children[0])
        self._tree.see(children[0])

    def _is_visible(self, var: Variable) -> bool:
        if self._polled_only.get() and not var.poll:
            return False
        return var.matches(self._search.get())

    def _apply_filter(self) -> None:
        for address in self._variables:
            self._render(address)
        self._sort(self._tree)

    def _update_count(self) -> None:
        shown = len(self._variables) - len(self._hidden)
        self._count_label.configure(text=f"Showing {shown} of {len(self._variables)}")

    def _fit_gauge_frame(self) -> None:
        canvas, frame = self._gauge_canvas, self._gauge_frame
        canvas.itemconfigure(self._gauge_window,
                             width=max(canvas.winfo_width(), frame.winfo_reqwidth()),
                             height=max(canvas.winfo_height(), frame.winfo_reqheight()))

    def _scroll_gauges(self, event: tk.Event) -> None:
        if self._notebook.select() != str(self._gauge_tab):
            return
        steps = -1 if event.num == 4 or event.delta > 0 else 1
        self._gauge_canvas.yview_scroll(steps, "units")

    def _refresh_gauges(self) -> None:
        addresses = self._gauge_addresses()
        for child in self._gauge_frame.winfo_children():
            child.destroy()
        self._gauges.clear()
        for address in addresses:
            var = self._variables[address]
            lo, hi = self._gauge_range(address)
            gauge = Gauge(self._gauge_frame, var.display_name or var.address_label, var.unit, lo, hi, var.decimals,
                          self._palette, on_edit=lambda a=address: self._edit_gauge_range(a))
            self._gauges[address] = gauge
            gauge.set_target(self._gauge_value(address))
        self._gauge_frame.update_idletasks()
        self._place_gauges()
        self._graphs.set_variables([self._graph_spec(a) for a in addresses])

    def _place_gauges(self) -> None:
        gauges = list(self._gauges.values())
        canvas = self._gauge_canvas
        if gauges:
            columns = best_columns(len(gauges), canvas.winfo_width(), canvas.winfo_height())
            fill_grid(self._gauge_frame, rows=-(-len(gauges) // columns), columns=columns)
            for index, gauge in enumerate(gauges):
                gauge.grid(row=index // columns, column=index % columns, padx=6, pady=6, sticky="nsew")
        self._gauge_frame.update_idletasks()
        self._fit_gauge_frame()

    def _gauge_range(self, address: int) -> tuple[float, float]:
        """Explicit range from variables.csv; with none set, the recording's span during playback."""
        var = self._variables[address]
        if var.gauge_min is None and var.gauge_max is None and self._playback is not None:
            spec = resolve_specs([self._graph_spec(address)], self._playback.series)[0]
            return spec.y_min, spec.y_max
        return scale_range(var)

    def _turbo_spec(self, address: int) -> GraphSpec | None:
        return self._graph_spec(address) if address in self._variables else None

    def _graph_spec(self, address: int) -> GraphSpec:
        var = self._variables[address]
        if var.gauge_min is None and var.gauge_max is None:
            lo = hi = None  # no explicit range: the graph scales to the data
        else:
            lo, hi = scale_range(var)
        return GraphSpec(address, var.display_name or var.address_label, var.unit, var.decimals, lo, hi)

    def _gauge_addresses(self) -> list[int]:
        if self._playback is not None:
            candidates = list(self._playback.recording.columns)
        else:
            candidates = [a for a, v in self._variables.items() if v.poll]
        known = [a for a in candidates if a in self._variables]
        return sorted(known, key=lambda a: self._sort_key(str(a)))

    def _gauge_value(self, address: int) -> float | None:
        if self._playback is not None:
            return self._playback.numeric(address)
        if address in self._refused or address not in self._latest:
            return None
        return self._variables[address].decode(self._latest[address])

    def _animate(self) -> None:
        for gauge in self._gauges.values():
            gauge.step()
        self._show_log_elapsed()
        self.after(ANIM_INTERVAL_MS, self._animate)

    def _show_log_elapsed(self) -> None:
        if self._logger is None:
            return
        seconds = self._logger.elapsed_seconds(datetime.now())
        if seconds is not None:
            self._log_elapsed.set(format_elapsed(seconds))

    @staticmethod
    def _make_tree(parent: ttk.Frame, columns: tuple[tuple[str, str, int], ...]) -> ttk.Treeview:
        tree = ttk.Treeview(parent, columns=[c[0] for c in columns], show="headings", selectmode="extended")
        for key, heading, width in columns:
            tree.heading(key, text=heading)
            tree.column(key, width=width, anchor="w")
        scroll = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return tree

    def _populate(self) -> None:
        self._tree.delete(*self._tree.get_children())
        for address in sorted(self._variables):
            self._render(address)
        self._update_count()

    def _render(self, address: int, resort: bool = False) -> None:
        var = self._variables[address]
        iid = str(address)
        values = self._row(var)
        if self._tree.exists(iid):
            self._tree.item(iid, values=values)
        else:
            self._tree.insert("", "end", iid=iid, values=values)
            resort = True
        visible = self._is_visible(var)
        if visible and address in self._hidden:
            self._hidden.discard(address)
            self._tree.reattach(iid, "", "end")
            resort = True
            self._update_count()
        elif not visible and address not in self._hidden:
            self._hidden.add(address)
            self._tree.selection_remove(iid)
            self._tree.detach(iid)
            self._update_count()
        if resort or self._var_sort is not None:
            self._sort(self._tree)
        if address in self._gauges:
            self._gauges[address].set_target(self._gauge_value(address))

    def _sort(self, tree: ttk.Treeview) -> None:
        if tree is self._tree and self._var_sort is not None:
            column, descending = self._var_sort
            order = sorted(tree.get_children(),
                           key=lambda iid: (str(tree.set(iid, column)).casefold(), int(iid)), reverse=descending)
        else:
            order = sorted(tree.get_children(), key=self._tree_sort_key)
        for index, iid in enumerate(order):
            tree.move(iid, "", index)

    def _sort_variables(self, key: str) -> None:
        self._var_sort = next_sort(self._var_sort, key)
        self._sort(self._tree)
        set_heading_arrows(self._tree, COLUMNS, self._var_sort)

    def _tree_sort_key(self, iid: str) -> tuple:
        if self._playback is None:
            return self._sort_key(iid)
        address = int(iid)
        var = self._variables[address]
        return (address not in self._playback.varying, not var.unit, var.unit.casefold(), address)

    def _sort_key(self, iid: str) -> tuple:
        var = self._variables[int(iid)]
        return (not var.poll, not var.unit, var.unit.casefold(), var.address)

    def _row(self, var: Variable) -> tuple[str, ...]:
        if self._playback is not None:
            value = self._playback.text(var.address) or "-"
        elif var.address in self._refused:
            value = NO_DATA if self._refused[var.address] == NO_DATA else "refused"
        elif var.address in self._latest:
            value = var.format_value(self._latest[var.address])
        else:
            value = "-"
        return ("yes" if var.poll else "no", var.display_name or "(unidentified)", var.name, value, var.unit,
                var.address_label, _range_cell(var.gauge_min), _range_cell(var.gauge_max))

    def _save(self) -> None:
        save_variables(self._saved_variables(), DEFAULT_PATH)

    def _saved_variables(self) -> list[Variable]:
        """Variables as written to variables.csv: turbo-set polling is session-only."""
        if self._turbo_prev is None:
            return list(self._variables.values())
        return [dataclasses.replace(v, poll=self._turbo_prev.get(v.address, v.poll))
                for v in self._variables.values()]

    def _toggle_turbo(self) -> None:
        if self._logger is not None:
            messagebox.showinfo("Turbo", "Stop the log before changing the turbo set, so the logged columns stay consistent.",
                                parent=self)
            return
        if self._turbo_prev is None:
            addresses = [a for a in TURBO_ADDRESSES if a in self._variables]
            self._turbo_prev = {a: self._variables[a].poll for a in addresses}
            for address in addresses:
                self._variables[address] = dataclasses.replace(self._variables[address], poll=True)
        else:
            for address, poll in self._turbo_prev.items():
                self._variables[address] = dataclasses.replace(self._variables[address], poll=poll)
            self._turbo_prev = None
        self._turbo.set_enabled(self._turbo_prev is not None)
        self._populate()
        self._apply_watch()

    def _selected_addresses(self, tree: ttk.Treeview) -> list[int]:
        return [int(iid) for iid in tree.selection()]

    def _toggle_poll(self, tree: ttk.Treeview) -> None:
        for address in self._selected_addresses(tree):
            var = self._variables[address]
            self._variables[address] = dataclasses.replace(var, poll=not var.poll)
            self._render(address, resort=True)
        self._save()
        self._apply_watch()

    def _rename_selected(self) -> None:
        selected = self._selected_addresses(self._tree)
        if not selected:
            messagebox.showinfo("Rename", "Select a variable first.", parent=self)
            return
        address = selected[0]
        dialog = RenameDialog(self, self._variables[address])
        self.wait_window(dialog)
        if dialog.result is None:
            return
        self._variables[address] = dialog.result
        self._save()
        self._render(address)
        self._refresh_gauges()

    def _identify_selected(self) -> None:
        selected = self._selected_addresses(self._tree)
        if not selected:
            messagebox.showinfo("Identify", "Select a variable first.", parent=self)
            return
        address = selected[0]
        dialog = IdentifyDialog(self, self._variables[address])
        self.wait_window(dialog)
        if dialog.result is None:
            return
        self._variables[address] = dialog.result
        self._save()
        self._render(address, resort=True)
        self._refresh_gauges()

    def _edit_gauge_range(self, address: int) -> None:
        var = self._variables[address]
        dialog = RangeDialog(self, var.display_name or var.address_label, var.gauge_min, var.gauge_max)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        self._set_range(address, *dialog.result)

    def _on_variable_double_click(self, event: tk.Event) -> None:
        if self._tree.identify_region(event.x, event.y) == "cell" and \
                self._tree.identify_column(event.x) in self._range_column_ids():
            self._edit_selected_ranges()
        else:
            self._toggle_poll(self._tree)

    def _range_column_ids(self) -> tuple[str, ...]:
        keys = [key for key, _heading, _width in COLUMNS]
        return tuple(f"#{keys.index(key) + 1}" for key in ("gauge_min", "gauge_max"))

    def _edit_selected_ranges(self) -> None:
        addresses = self._selected_addresses(self._tree)
        if addresses:
            self._edit_graph_range(addresses)

    def _edit_turbo_range(self, addresses: list[int]) -> None:
        if GAP_KEY in addresses:
            dialog = RangeDialog(self, "Gap (target − actual) [hPa]", self._settings.gap_min, self._settings.gap_max)
            self.wait_window(dialog)
            if dialog.result is not None:
                self._set_gap_range(*dialog.result)
            return
        known = [a for a in addresses if a in self._variables]
        if known:
            self._edit_graph_range(known)

    def _set_gap_range(self, lo: float | None, hi: float | None) -> None:
        self._settings = dataclasses.replace(self._settings, gap_min=lo, gap_max=hi)
        self._save_settings()
        self._turbo.refresh_ranges()

    def _edit_graph_range(self, addresses: list[int]) -> None:
        if len(addresses) == 1:
            self._edit_gauge_range(addresses[0])
            return
        lows = [self._variables[a].gauge_min for a in addresses]
        highs = [self._variables[a].gauge_max for a in addresses]
        lo = None if any(value is None for value in lows) else min(lows)
        hi = None if any(value is None for value in highs) else max(highs)
        dialog = RangeDialog(self, f"{len(addresses)} variables", lo, hi)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        for address in addresses:
            self._set_range(address, *dialog.result)

    def _set_range(self, address: int, lo: float | None, hi: float | None) -> None:
        self._variables[address] = dataclasses.replace(self._variables[address], gauge_min=lo, gauge_max=hi)
        self._save()
        self._render(address)
        if address in self._gauges:
            self._gauges[address].set_range(*self._gauge_range(address))
        self._graphs.set_range(address, self._graph_spec(address))
        self._turbo.refresh_ranges()

    def _apply_watch(self) -> None:
        self._refresh_gauges()
        if self._poller is not None:
            self._poller.set_watch(self._effective_watch())

    def _effective_watch(self) -> list[int]:
        if self._watch_override is not None:
            return list(self._watch_override)
        return [a for a, v in sorted(self._variables.items()) if v.poll]

    def _set_wizard_watch(self, addresses: tuple[int, ...] | None) -> None:
        self._watch_override = addresses
        self._apply_watch()

    def _set_wizard_logging(self, locked: bool) -> bool:
        self._log_btn.configure(state="disabled" if locked else "normal")
        return True

    def _start_wizard_log(self) -> Path | None:
        if self._logger is not None:
            return self._logger.path
        try:
            max_bytes = parse_log_size_mb(self._max_mb.get())
        except ValueError:
            max_bytes = MAX_FILE_BYTES
        path = self._begin_log(max_bytes, extra_addresses=wizard_addresses())
        return path

    def _add_wizard_note(self, text: str) -> None:
        if self._logger is not None:
            self._logger.add_note(text, datetime.now())

    def _finish_wizard_log(self) -> None:
        if self._logger is not None:
            self._stop_logging()

    def _refresh_ports(self) -> None:
        ports = [p.device for p in list_ports.comports()]
        self._port_box["values"] = ports
        if ports and self._port.get() not in ports:
            self._port.set(find_cable_port() or ports[0])

    def _toggle_connection(self) -> None:
        if self._poller is not None:
            self._poller.stop()
            self._status.set("Disconnecting...")
            return
        if self._playback is not None:
            messagebox.showinfo("Connect", "Close the log playback before connecting.", parent=self)
            return
        port = self._port.get()
        if not port:
            messagebox.showerror("Connect", "No serial port selected.", parent=self)
            return
        self._history.clear()
        self._turbo.clear()
        self._session_start = time.monotonic()
        self._turbo.clear_replay()
        self._start_poller(port)

    def _reconnect_link(self) -> None:
        if self._poller is not None or self._playback is not None:
            return
        port = self._port.get()
        if port:
            self._start_poller(port, label="Reconnecting")

    def _start_poller(self, port: str, label: str = "Connecting") -> None:
        self._poller = Poller(port, self._events)
        self._apply_watch()
        self._poller.start()
        self._connect_btn.configure(text="Disconnect")
        self._dtc_btn.configure(state="normal")
        self._clear_dtc_btn.configure(state="normal")
        self._info_btn.configure(state="normal")
        self._status.set(f"{label} to {port}...")

    def _set_dtc_busy(self, busy: bool, text: str = "") -> None:
        state = "disabled" if busy else "normal"
        self._dtc_btn.configure(state=state if self._poller is not None else "disabled")
        self._clear_dtc_btn.configure(state=state if self._poller is not None else "disabled")
        self._dtc_progress.configure(value=0, maximum=1)
        if busy:
            self._dtc_msg.set(text)

    def _show_dtc_progress(self, event: ReadEvent) -> None:
        self._dtc_progress.configure(maximum=max(event.total, 1), value=event.done)
        self._dtc_msg.set(event.text)

    def _read_dtcs(self) -> None:
        if self._poller is None:
            return
        dialog = ReadDtcsDialog(self)
        self.wait_window(dialog)
        if dialog.result is not None:
            self._set_dtc_busy(True, "Reading DTCs...")
            self._poller.request_dtcs(dialog.result)

    def _clear_dtcs(self) -> None:
        if self._poller is None:
            return
        dialog = ClearDtcsDialog(self)
        self.wait_window(dialog)
        if dialog.result is None:
            return
        scope = "all modules" if len(dialog.result) > 1 else dict(CLEAR_MODULES)[dialog.result[0]]
        confirmed = messagebox.askyesno(
            "Clear DTCs",
            f"Erase stored fault codes and freeze-frame data from {scope}?\n\n"
            "This cannot be undone. The codes will be read again afterwards to confirm.",
            icon="warning", parent=self,
        )
        if confirmed:
            self._set_dtc_busy(True, "Clearing DTCs...")
            self._poller.request_clear_dtcs(dialog.result)

    def _toggle_logging(self) -> None:
        if self._logger is not None:
            self._stop_logging()
            return
        if self._poller is None:
            messagebox.showinfo("Logging", "Connect to the DDE before starting a log.", parent=self)
            return
        try:
            max_bytes = parse_log_size_mb(self._max_mb.get())
        except ValueError as exc:
            messagebox.showerror("Logging", str(exc), parent=self)
            return
        if self._begin_log(max_bytes) is None:
            messagebox.showinfo("Logging", "No variables are set to poll.", parent=self)

    def _begin_log(self, max_bytes: int, extra_addresses: tuple[int, ...] = ()) -> Path | None:
        addresses = {a for a, v in self._variables.items() if v.poll}
        addresses.update(a for a in extra_addresses if a in self._variables)
        columns = [self._variables[a] for a in sorted(addresses)]
        if not columns:
            return None
        self._logger = CsvLogger(LOG_DIR, columns, max_bytes=max_bytes)
        path = self._logger.start()
        self._log_btn.configure(text="Stop logging")
        self._max_mb_entry.configure(state="disabled")
        self._log_elapsed.set(format_elapsed(0))
        self._status.set(f"Logging {len(columns)} variables to {path.name}")
        return path

    def _stop_logging(self) -> None:
        path = None
        if self._logger is not None:
            path = self._logger.path
            self._logger.stop()
            self._logger = None
        self._log_btn.configure(text="Start logging")
        self._max_mb_entry.configure(state="normal")
        self._log_elapsed.set("")
        if path is not None:
            self._offer_session_notes(path)

    def _open_log(self) -> None:
        if self._poller is not None:
            messagebox.showinfo("Open log", "Disconnect from the DDE before opening a log.", parent=self)
            return
        path = filedialog.askopenfilename(
            parent=self, title="Open session log", initialdir=LOG_DIR,
            filetypes=[("CSV logs", "*.csv"), ("All files", "*.*")],
        )
        if path:
            self._load_playback(Path(path))

    def _load_playback(self, path: Path) -> None:
        try:
            recording = load_recording(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Open log", f"Could not open {path.name}: {exc}", parent=self)
            return
        self._playback = Playback(recording, speed=self._speed.get(), loop=self._loop_var.get())
        self._turbo.show_replay(recording, path.name)
        self._playback_name = path.name
        self._playback_path = path
        self._notes = list(recording.notes)
        self._seek.configure(to=recording.duration)
        self._cross_choices = dict(sorted(
            (self._variables[a].column_label(), a) for a in recording.columns if a in self._variables
        ))
        self._cross_box.configure(values=list(self._cross_choices))
        self._cross_var.set("")
        self._crossing_msg.set("")
        self._status.set(f"Playing back {path.name} (paused)")
        self._refresh_gauges()
        self._refresh_notes()
        self._show_playback_row()
        self._sort(self._tree)
        self._update_playback_controls()

    def _close_playback(self) -> None:
        self._playback = None
        self._turbo.clear_replay()
        self._playback_path = None
        self._notes = []
        self._refresh_notes()
        self._crossing_msg.set("")
        self._status.set("Disconnected")
        self._populate()
        self._refresh_gauges()
        self._update_playback_controls()

    def _on_seek(self, value: str) -> None:
        self._seek_to(float(value))

    def _seek_from_graph(self, position: float) -> None:
        if self._playback is not None:
            self._seek_to(position)

    def _seek_to(self, position: float) -> None:
        if self._playback is None:
            return
        self._playback.seek(position)
        self._show_playback_row()
        self._update_playback_controls()

    def _jump_crossing(self, forward: bool) -> None:
        if self._playback is None:
            self._crossing_msg.set("Open a log first.")
            return
        address = self._cross_choices.get(self._cross_var.get())
        if address is None:
            self._crossing_msg.set("Choose a variable.")
            return
        try:
            threshold = float(self._threshold.get())
        except ValueError:
            self._crossing_msg.set("Enter a numeric threshold.")
            return
        found = self._playback.jump_to_crossing(address, threshold, forward)
        self._crossing_msg.set("" if found else "No further crossings.")
        self._show_playback_row()
        self._update_playback_controls()

    def _toggle_play(self) -> None:
        if self._playback is None:
            return
        self._playback.toggle()
        self._update_playback_controls()

    def _set_a(self) -> None:
        if self._playback is None:
            return
        self._playback.set_a()
        self._update_playback_controls()

    def _set_b(self) -> None:
        if self._playback is None:
            return
        self._playback.set_b()
        self._update_playback_controls()

    def _clear_range(self) -> None:
        if self._playback is None:
            return
        self._playback.clear_range()
        self._update_playback_controls()

    def _on_loop(self) -> None:
        if self._playback is not None:
            self._playback.loop = self._loop_var.get()

    def _on_speed(self, _value: str = "") -> None:
        speed = self._speed.get()
        self._speed_label.configure(text=f"x{speed:g}")
        if self._playback is not None:
            self._playback.speed = speed

    def _show_playback_row(self) -> None:
        if self._playback is None:
            return
        self._shown_row = self._playback.row_index()
        for address in self._variables:
            self._render(address)

    def _playback_tick(self) -> None:
        now = time.monotonic()
        if self._playback is not None:
            self._playback.advance(now - self._last_tick)
            if self._playback.row_index() != self._shown_row:
                self._show_playback_row()
            self._update_playback_controls()
        self._last_tick = now
        self.after(PLAYBACK_TICK_MS, self._playback_tick)

    def _update_playback_controls(self) -> None:
        playback = self._playback
        for widget in self._range_widgets:
            widget.configure(state="disabled" if playback is None else "normal")
        self._range_var.set(self._range_text())
        if playback is None:
            self._play_btn.configure(state="disabled", text="Play")
            self._close_log_btn.configure(state="disabled")
            self._time_label.configure(text="")
            self._banner.configure(text="")
            return
        position = f"{playback.position:.1f} / {playback.recording.duration:.1f} s"
        state = "playing" if playback.playing else "paused"
        self._play_btn.configure(state="normal", text="Pause" if playback.playing else "Play")
        self._close_log_btn.configure(state="normal")
        self._time_label.configure(text=position)
        self._banner.configure(text=f"PLAYBACK ({state}): {self._playback_name}   {position}")
        self._seek_var.set(playback.position)

    def _range_text(self) -> str:
        playback = self._playback
        if playback is None:
            return ""
        if playback.range_start is None and playback.range_end is None:
            return "A-B: not set"
        start, end = playback.loop_bounds()
        return f"A-B: {start:.1f} s to {end:.1f} s"

    def _drain_events(self) -> None:
        try:
            while True:
                self._handle(self._events.get_nowait())
        except queue.Empty:
            pass
        self.after(POLL_INTERVAL_MS, self._drain_events)

    def _handle(self, event: ReadEvent) -> None:
        if event.kind == "value" and event.address in self._variables:
            self._on_value(event.address, event.raw)
        elif event.kind == "refused" and event.address in self._variables:
            self._refused[event.address] = event.text
            self._render(event.address)
        elif event.kind == "cycle":
            self._status.set(f"Polling, last cycle {event.text} s")
            self._record_samples()
            if self._logger is not None:
                self._logger.write_cycle(self._latest, datetime.now())
        elif event.kind == "status":
            self._status.set(event.text)
        elif event.kind == "fatal":
            self._status.set(f"Error: {event.text}")
            messagebox.showerror("DDE link", event.text, parent=self)
        elif event.kind == "progress":
            self._show_dtc_progress(event)
        elif event.kind == "dtcs":
            self._set_dtc_busy(False)
            self._show_dtcs(event.modules)
        elif event.kind == "info":
            self._show_info(event.info)
        elif event.kind == "closed":
            self._on_closed()

    def _show_dtcs(self, modules: tuple[ModuleDtcs, ...]) -> None:
        self._dtc_log_open = False
        self._close_dtc_log_btn.configure(state="disabled")
        self._dtc_modules = tuple(modules)
        rows = []
        failed = []
        for module in order_for_display(self._dtc_modules):
            if module.error:
                failed.append(f"{module.name}: {module.error}")
                continue
            for record in module.records:
                status = f"{describe_status(record.status)} ({record.status:02X})"
                description = describe_code(record.code, self._dtc_notes)
                rows.append((module.name, record.code, description, status))
        self._fill_dtc_tree(rows)
        count = len(rows)
        message = f"{count} stored DTC(s)." if count else "No stored DTCs."
        if failed:
            message += " Read failed: " + "; ".join(failed)
        self._dtc_msg.set(message)

    def _lookup_selected(self) -> None:
        selection = self._dtc_tree.selection()
        if selection:
            code = self._dtc_tree.item(selection[0], "values")[1]
            self.clipboard_clear()
            self.clipboard_append(code)
            self._dtc_msg.set(f"Copied {code} to the clipboard. Paste it into the bmwfault.codes search box.")
        webbrowser.open(DTC_LOOKUP_URL)

    def _log_dtcs(self) -> None:
        if not self._dtc_modules:
            self._dtc_msg.set("Read DTCs first, then log them.")
            return
        path = write_dtc_log(self._dtc_modules, self._dtc_notes, LOG_DIR, datetime.now())
        self._dtc_msg.set(f"Saved DTCs to {path.name}")

    def _open_dtc_log(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Open DTC log", initialdir=LOG_DIR,
            filetypes=[("DTC logs", "dtc_log_*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            stamp, rows = read_dtc_log(Path(path))
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Open DTC log", f"Could not open {Path(path).name}: {exc}", parent=self)
            return
        self._show_dtc_rows(rows)
        self._dtc_log_open = True
        self._close_dtc_log_btn.configure(state="normal")
        self._dtc_msg.set(f"DTC log {Path(path).name} from {stamp}: {len(rows)} row(s).")

    def _close_dtc_log(self) -> None:
        if not self._dtc_log_open:
            return
        self._dtc_log_open = False
        self._dtc_modules = ()
        self._dtc_tree.delete(*self._dtc_tree.get_children())
        self._close_dtc_log_btn.configure(state="disabled")
        self._dtc_msg.set("Connect to the DDE, then click Read DTCs.")

    def _show_dtc_rows(self, rows: list[dict[str, str]]) -> None:
        values = []
        for row in rows:
            if row["Code"]:
                status = f"{row['Status meaning']} ({row['Status']})"
            else:
                status = row["Description"]
            values.append((row["Module"], row["Code"], row["Description"], status))
        self._fill_dtc_tree(values)

    def _fill_dtc_tree(self, rows: list[tuple[str, ...]]) -> None:
        tree = self._dtc_tree
        tree.delete(*tree.get_children())
        for values in rows:
            tree.insert("", "end", values=values)
        self._dtc_default = tuple(tree.get_children())
        self._dtc_sort = None
        set_heading_arrows(self._dtc_tree, DTC_COLUMNS, self._dtc_sort)


    def _sort_dtc_tree(self, key: str) -> None:
        self._dtc_sort = next_sort(self._dtc_sort, key)
        column = [c[0] for c in DTC_COLUMNS].index(key)
        tree = self._dtc_tree
        if self._dtc_sort is None:
            order = list(self._dtc_default)
        else:
            order = sorted(tree.get_children(), key=lambda iid: tree.item(iid, "values")[column].lower(),
                           reverse=self._dtc_sort[1])
        for index, iid in enumerate(order):
            tree.move(iid, "", index)
        set_heading_arrows(tree, DTC_COLUMNS, self._dtc_sort)

    def _describe_selected(self) -> None:
        selection = self._dtc_tree.selection()
        if not selection:
            self._dtc_msg.set("Select a DTC row first.")
            return
        code = self._dtc_tree.item(selection[0], "values")[1]
        dialog = DtcDescriptionDialog(self, code, self._dtc_notes.get(code, ""))
        self.wait_window(dialog)
        if dialog.result is not None:
            self._save_dtc_note(code, dialog.result)

    def _save_dtc_note(self, code: str, description: str) -> None:
        self._dtc_notes[code] = description
        save_notes(self._dtc_notes, DTC_NOTES_PATH)
        self._show_dtcs(self._dtc_modules)

    def _on_value(self, address: int, raw: bytes) -> None:
        if not raw:
            self._latest.pop(address, None)
            self._refused[address] = NO_DATA
            self._render(address)
            return
        self._latest[address] = raw
        self._refused.pop(address, None)
        var = self._variables[address]
        if var.length != len(raw):
            self._variables[address] = dataclasses.replace(var, length=len(raw))
            self._save()
        self._render(address)

    def _record_samples(self) -> None:
        elapsed = time.monotonic() - self._session_start
        decoded: dict[int, float] = {}
        for address, raw in self._latest.items():
            value = self._variables[address].decode(raw)
            self._history.setdefault(address, Series()).append(elapsed, value)
            decoded[address] = value
        self._turbo.record(elapsed, decoded)

    def _get_latest_decoded(self) -> dict[int, float]:
        decoded: dict[int, float] = {}
        for address, raw in self._latest.items():
            if address in self._variables:
                decoded[address] = self._variables[address].decode(raw)
        return decoded

    def _refresh_graphs(self) -> None:
        if self._playback is not None:
            self._graphs.draw(self._playback.series, self._playback.position)
        else:
            end = max((s.times[-1] for s in self._history.values() if s.times), default=0.0)
            self._graphs.draw(self._history.get, end)
        self._turbo.draw(self._playback.position if self._playback is not None else None)
        self.after(GRAPH_INTERVAL_MS, self._refresh_graphs)

    def _save_settings(self) -> None:
        try:
            max_log_mb = float(self._max_mb.get())
        except ValueError:
            max_log_mb = self._settings.max_log_mb
        self._settings = Settings(
            port=self._port.get(),
            max_log_mb=max_log_mb,
            graph_groups=self._graphs.groups,
            graph_window_s=self._graphs.window_s,
            geometry=self.geometry(),
            dark_mode=self._dark_mode.get(),
            gap_min=self._settings.gap_min,
            gap_max=self._settings.gap_max,
        )
        save_settings(self._settings, SETTINGS_PATH)

    def _on_closed(self) -> None:
        self._poller = None
        if self._logger is not None:
            self._status.set(f"Link lost - log {self._logger.path.name} paused, waiting to reconnect")
        self._connect_btn.configure(text="Connect")
        self._set_dtc_busy(False)
        self._info_btn.configure(state="disabled")
        self._status.set("Disconnected")

    def _on_close(self) -> None:
        if self._poller is not None:
            self._poller.stop()
        self._stop_logging()
        self._save_settings()
        self.destroy()
