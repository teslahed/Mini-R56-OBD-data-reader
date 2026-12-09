"""Turbo tab: enable toggle for the turbo variable set, live boost, gap and duty graphs, and log analysis."""

import tkinter as tk
from collections.abc import Callable
from dataclasses import replace
from tkinter import ttk

from .gauges import fill_grid
from .graphs import GraphSpec, TimeGraph, window_label, zoom_span
from .playback import Recording
from .series import Series
from .theme import Palette
from .turbo import (
    ADDR_ACTUAL,
    ADDR_BPA_DUTY,
    ADDR_DUTY,
    ADDR_TARGET,
    GAP_GOOD_HPA,
    GAP_INVESTIGATE_HPA,
    GAP_KEY,
    MIN_STEADY_SAMPLES,
    gap_by_rpm,
    gap_by_torque,
    gap_status,
    replay_series,
    TurboSample,
    turbo_samples,
)
from .turbo_guide import TurboGuideDialog

DEFAULT_SPAN_S = 120.0
GRAPH_COLUMNS = 2
GRAPH_ROWS = 2
BIN_COLUMNS = (("axis", "Axis", 90), ("range", "Range", 120), ("count", "Steady samples", 110),
               ("gap", "Mean gap [hPa]", 120), ("status", "Status", 110))
STATUS_COLOURS = {"Good": "#2e7d32", "Borderline": "#b26a00", "Investigate": "#c62828", "Few samples": "#777777"}
GAP_LEGEND = (f"Status (proposed limits, not a verified spec): Good ≤ {GAP_GOOD_HPA:.0f} hPa, "
              f"Borderline ≤ {GAP_INVESTIGATE_HPA:.0f} hPa, Investigate above; needs ≥ {MIN_STEADY_SAMPLES} samples.")
RECORDED_ADDRESSES = (ADDR_TARGET, ADDR_ACTUAL, ADDR_DUTY, ADDR_BPA_DUTY)
HINT_OFF = "Turbo set is off. Enabling polls the nine turbo variables for this session; disabling restores the previous poll settings."
HINT_ON = "Turbo set is on for this session only; its polling is not saved to variables.csv. Range changes are saved."


class TurboTab(ttk.Frame):
    def __init__(self, parent: tk.Misc, palette: Palette, on_toggle: Callable[[], None],
                 spec_for: Callable[[int], GraphSpec | None], edit_range: Callable[[list[int]], None],
                 gap_range: Callable[[], tuple[float | None, float | None]]) -> None:
        super().__init__(parent, padding=6)
        self._palette = palette
        self._on_toggle = on_toggle
        self._spec_for = spec_for
        self._edit_range = edit_range
        self._gap_range = gap_range
        self._series: dict[int, Series] = {}
        self._replay: dict[int, Series] | None = None
        self._replay_end = 0.0
        self._span: float | None = DEFAULT_SPAN_S
        self._tables_expanded = False
        self._readout = tk.StringVar(master=self)
        self._analysis_title = tk.StringVar(master=self)
        self._transient_title = tk.StringVar(master=self)
        self._build()

    def _build(self) -> None:
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 4))
        self._toggle_btn = ttk.Button(bar, text="Enable turbo set", command=self._on_toggle)
        self._toggle_btn.pack(side="left")
        ttk.Button(bar, text="Zoom in (+)", command=lambda: self._zoom(-1)).pack(side="left", padx=(12, 0))
        ttk.Button(bar, text="Zoom out (−)", command=lambda: self._zoom(1)).pack(side="left", padx=(4, 0))
        self._span_label = ttk.Label(bar, width=8)
        self._span_label.pack(side="left", padx=(6, 0))
        ttk.Label(bar, textvariable=self._readout, font=("TkDefaultFont", 10, "bold")).pack(side="left", padx=(16, 0))
        self._hint = ttk.Label(self, text=HINT_OFF)
        self._hint.pack(anchor="w", pady=(0, 6))

        self._grid = ttk.Frame(self)
        self._grid.pack(fill="both", expand=True)
        fill_grid(self._grid, rows=GRAPH_ROWS, columns=GRAPH_COLUMNS)
        self._graph_defs = [
            (0, 0, [(ADDR_TARGET, "Boost target"), (ADDR_ACTUAL, "Boost actual")]),
            (0, 1, [(ADDR_DUTY, "Governor duty"), (ADDR_BPA_DUTY, "BPA duty")]),
            (1, 0, [(GAP_KEY, "Gap (target − actual)")]),
        ]
        self._graphs: list[TimeGraph] = []
        for number, (row, column, defs) in enumerate(self._graph_defs, start=1):
            addresses = [address for address, _title in defs]
            graph = TimeGraph(self._grid, number, self._specs(defs), self._zoom, self._palette,
                              on_edit=lambda group=addresses: self._edit_range(group), show_title=False)
            graph.grid(row=row, column=column, padx=4, pady=4, sticky="nsew")
            self._graphs.append(graph)
        self._build_analysis(self._grid)

    def _specs(self, defs: list[tuple[int, str]]) -> list[GraphSpec]:
        return [self._spec(address, title) for address, title in defs]

    def _spec(self, address: int, title: str) -> GraphSpec:
        if address == GAP_KEY:
            low, high = self._gap_range()
            return GraphSpec(GAP_KEY, title, "hPa", 0, low, high)
        spec = self._spec_for(address)
        if spec is None:
            return GraphSpec(address, title, "", 0, None, None)
        return replace(spec, title=title)

    def refresh_ranges(self) -> None:
        for graph, (_row, _column, defs) in zip(self._graphs, self._graph_defs):
            graph.set_range(self._specs(defs))

    def _build_analysis(self, parent: ttk.Frame) -> None:
        self._analysis_frame = ttk.Frame(parent)
        self._analysis_frame.grid(row=1, column=1, padx=4, pady=4, sticky="nsew")
        header = ttk.Frame(self._analysis_frame)
        header.pack(fill="x")
        ttk.Label(header, textvariable=self._analysis_title).pack(side="left")
        self._tables_btn = ttk.Button(header, text="Expand tables", command=self._toggle_tables)
        self._tables_btn.pack(side="right")
        ttk.Button(header, text="Explanation", command=self._show_guide).pack(side="right", padx=(0, 6))
        self._bins = _bin_table(self._analysis_frame)
        ttk.Label(self._analysis_frame, text=GAP_LEGEND).pack(anchor="w", pady=(2, 0))
        ttk.Label(self._analysis_frame, textvariable=self._transient_title).pack(anchor="w", pady=(6, 0))
        self._transient_bins = _bin_table(self._analysis_frame)
        self._analysis_title.set("Open a log to see mean gap by rpm and torque.")

    def _show_guide(self) -> None:
        TurboGuideDialog(self)

    def _toggle_tables(self) -> None:
        self._tables_expanded = not self._tables_expanded
        if self._tables_expanded:
            for graph in self._graphs:
                graph.grid_remove()
            self._analysis_frame.grid_configure(row=0, column=0, rowspan=GRAPH_ROWS, columnspan=GRAPH_COLUMNS)
            self._tables_btn.configure(text="Show graphs")
        else:
            for graph in self._graphs:
                graph.grid()
            self._analysis_frame.grid_configure(row=1, column=1, rowspan=1, columnspan=1)
            self._tables_btn.configure(text="Expand tables")

    def set_enabled(self, enabled: bool) -> None:
        self._toggle_btn.configure(text="Disable turbo set" if enabled else "Enable turbo set")
        self._hint.configure(text=HINT_ON if enabled else HINT_OFF)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        for graph in self._graphs:
            graph.set_palette(palette)

    def record(self, elapsed: float, values: dict[int, float]) -> None:
        for address in RECORDED_ADDRESSES:
            if address in values:
                self._series.setdefault(address, Series()).append(elapsed, values[address])
        target = values.get(ADDR_TARGET)
        actual = values.get(ADDR_ACTUAL)
        if target is not None and actual is not None:
            self._series.setdefault(GAP_KEY, Series()).append(elapsed, target - actual)
        self._readout.set(_readout_text(target, actual))

    def clear(self) -> None:
        self._series.clear()
        self._readout.set("")

    def show_replay(self, recording: Recording, name: str) -> None:
        self._replay = replay_series(recording, RECORDED_ADDRESSES)
        self._replay_end = recording.duration
        self.analyse_recording(recording, name)

    def clear_replay(self) -> None:
        self._replay = None
        self._bins.delete(*self._bins.get_children())
        self._transient_bins.delete(*self._transient_bins.get_children())
        self._analysis_title.set("Open a log to see mean gap by rpm and torque.")
        self._transient_title.set("")

    def draw(self, position: float | None = None) -> None:
        self._span_label.configure(text=window_label(self._span))
        if self._replay is None:
            end = max((s.times[-1] for s in self._series.values() if s.times), default=0.0)
            source = self._series.get
        else:
            end = self._replay_end if position is None else position
            source = self._replay.get
        for graph in self._graphs:
            graph.show(source, end, self._span)

    def analyse_recording(self, recording: Recording, name: str) -> None:
        samples = turbo_samples(recording)
        _fill_bins(self._bins, samples, steady=True)
        _fill_bins(self._transient_bins, samples, steady=False)
        if not samples:
            self._analysis_title.set(
                f"{name}: incorrect logging info. Boost rows (PCR_pDesVal, BPSCD_pOutVal) are missing. "
                "Click 'Enable turbo set' and record another log."
            )
            self._transient_title.set("")
            return
        steady = sum(sample.steady for sample in samples)
        self._analysis_title.set(f"{name}: {steady} steady of {len(samples)} samples")
        self._transient_title.set(f"Transient (not steady): {len(samples) - steady} samples")

    def _zoom(self, steps: int) -> None:
        self._span = zoom_span(self._span, steps)


def _bin_table(parent: ttk.Frame) -> ttk.Treeview:
    tree = ttk.Treeview(parent, columns=[c for c, _, _ in BIN_COLUMNS], show="headings", height=6)
    for column, text, width in BIN_COLUMNS:
        tree.heading(column, text=text)
        tree.column(column, width=width, anchor="w")
    for status, colour in STATUS_COLOURS.items():
        tree.tag_configure(status, foreground=colour)
    tree.pack(fill="both", expand=True, pady=(4, 0))
    return tree


def _fill_bins(tree: ttk.Treeview, samples: list[TurboSample], steady: bool) -> None:
    tree.delete(*tree.get_children())
    for axis, stats in (("RPM", gap_by_rpm(samples, steady)), ("Torque %", gap_by_torque(samples, steady))):
        for stat in stats:
            status = gap_status(stat) if steady else ""
            tree.insert("", "end", values=(
                axis, f"{stat.low:.0f}–{stat.high:.0f}", stat.count, f"{stat.mean_gap:+.0f}", status,
            ), tags=(status,) if status else ())


def _readout_text(target: float | None, actual: float | None) -> str:
    parts = []
    if target is not None:
        parts.append(f"Target {target:.0f} hPa")
    if actual is not None:
        parts.append(f"Actual {actual:.0f} hPa")
    if target is not None and actual is not None:
        parts.append(f"Gap {target - actual:+.0f} hPa")
    return "   ".join(parts)
