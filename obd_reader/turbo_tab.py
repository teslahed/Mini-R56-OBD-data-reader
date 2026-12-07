"""Turbo tab: enable toggle for the turbo variable set, live boost, gap and duty graphs, and log analysis."""

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .gauges import fill_grid
from .graphs import GraphSpec, TimeGraph, window_label, zoom_span
from .series import Series
from .theme import Palette
from .turbo import (
    ADDR_ACTUAL,
    ADDR_BPA_DUTY,
    ADDR_DUTY,
    ADDR_TARGET,
    gap_by_rpm,
    gap_by_torque,
    load_turbo_samples,
)

GAP_KEY = -1
DEFAULT_SPAN_S = 120.0
GRAPH_COLUMNS = 2
GRAPH_ROWS = 2
BIN_COLUMNS = (("axis", "Axis", 90), ("range", "Range", 120), ("count", "Steady samples", 110),
               ("gap", "Mean gap [hPa]", 120))
RECORDED_ADDRESSES = (ADDR_TARGET, ADDR_ACTUAL, ADDR_DUTY, ADDR_BPA_DUTY)
HINT_OFF = "Turbo set is off. Enabling polls the nine turbo variables for this session; disabling restores the previous poll settings."
HINT_ON = "Turbo set is on for this session only. variables.csv is not changed."


class TurboTab(ttk.Frame):
    def __init__(self, parent: tk.Misc, palette: Palette, on_toggle: Callable[[], None], log_dir: Path) -> None:
        super().__init__(parent, padding=6)
        self._palette = palette
        self._on_toggle = on_toggle
        self._log_dir = log_dir
        self._series: dict[int, Series] = {}
        self._span: float | None = DEFAULT_SPAN_S
        self._readout = tk.StringVar(master=self)
        self._analysis_title = tk.StringVar(master=self)
        self._build()

    def _build(self) -> None:
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 4))
        self._toggle_btn = ttk.Button(bar, text="Enable turbo set", command=self._on_toggle)
        self._toggle_btn.pack(side="left")
        ttk.Button(bar, text="Analyse log...", command=self._analyse).pack(side="left", padx=(6, 0))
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
        specs = [
            (0, 0, [GraphSpec(ADDR_TARGET, "Boost target", "hPa", 0, None, None),
                    GraphSpec(ADDR_ACTUAL, "Boost actual", "hPa", 0, None, None)]),
            (0, 1, [GraphSpec(ADDR_DUTY, "Governor duty", "%", 1, 0, 100),
                    GraphSpec(ADDR_BPA_DUTY, "BPA duty", "%", 1, 0, 100)]),
            (1, 0, [GraphSpec(GAP_KEY, "Gap (target − actual)", "hPa", 0, None, None)]),
        ]
        self._graphs: list[TimeGraph] = []
        for number, (row, column, graph_specs) in enumerate(specs, start=1):
            graph = TimeGraph(self._grid, number, graph_specs, self._zoom, self._palette)
            graph.grid(row=row, column=column, padx=4, pady=4, sticky="nsew")
            self._graphs.append(graph)
        self._build_analysis(self._grid)

    def _build_analysis(self, parent: ttk.Frame) -> None:
        frame = ttk.Frame(parent)
        frame.grid(row=1, column=1, padx=4, pady=4, sticky="nsew")
        ttk.Label(frame, textvariable=self._analysis_title).pack(anchor="w")
        self._bins = ttk.Treeview(frame, columns=[c for c, _, _ in BIN_COLUMNS], show="headings", height=8)
        for column, text, width in BIN_COLUMNS:
            self._bins.heading(column, text=text)
            self._bins.column(column, width=width, anchor="w")
        self._bins.pack(fill="both", expand=True, pady=(4, 0))
        self._analysis_title.set("Analyse log... shows mean gap by rpm and torque, steady sections only.")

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

    def draw(self) -> None:
        end = max((s.times[-1] for s in self._series.values() if s.times), default=0.0)
        self._span_label.configure(text=window_label(self._span))
        for graph in self._graphs:
            graph.show(self._series.get, end, self._span)

    def analyse_path(self, path: Path) -> None:
        samples = load_turbo_samples(path)
        self._bins.delete(*self._bins.get_children())
        if not samples:
            self._analysis_title.set(f"{path.name}: no boost rows (PCR_pDesVal and BPSCD_pOutVal not logged)")
            return
        steady = sum(sample.steady for sample in samples)
        self._analysis_title.set(f"{path.name}: {steady} steady of {len(samples)} samples")
        for axis, stats in (("RPM", gap_by_rpm(samples)), ("Torque %", gap_by_torque(samples))):
            for stat in stats:
                self._bins.insert("", "end", values=(
                    axis, f"{stat.low:.0f}–{stat.high:.0f}", stat.count, f"{stat.mean_gap:+.0f}",
                ))

    def _analyse(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Analyse session log", initialdir=self._log_dir,
            filetypes=[("CSV logs", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.analyse_path(Path(path))
        except (OSError, ValueError) as exc:
            messagebox.showerror("Analyse log", f"Could not analyse {Path(path).name}: {exc}", parent=self)

    def _zoom(self, steps: int) -> None:
        self._span = zoom_span(self._span, steps)


def _readout_text(target: float | None, actual: float | None) -> str:
    parts = []
    if target is not None:
        parts.append(f"Target {target:.0f} hPa")
    if actual is not None:
        parts.append(f"Actual {actual:.0f} hPa")
    if target is not None and actual is not None:
        parts.append(f"Gap {target - actual:+.0f} hPa")
    return "   ".join(parts)
