"""Graphs tab: time graphs built from variable groups. Each variable gets its own graph by default;
combining variables puts them on one shared graph."""

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from tkinter import messagebox, ttk

from .gauges import fill_grid
from .series import Series
from .theme import LIGHT, Palette
from .variables import format_range

GRAPH_COLUMNS = 2
GRAPH_W = 340
GRAPH_H = 170
LIST_WIDTH = 34
GRAPHED_MARK = "●"
UNGRAPHED_MARK = "○"
PALETTE = ["#1f5fbf", "#d03020", "#2e8b57", "#8a2be2", "#b8860b", "#008b8b"]
LEGEND_TOP = 4
LEGEND_ROW = 13
WINDOW_SPANS: list[float | None] = [
    *(float(s) for s in range(5, 61, 5)),
    *(float(s) for s in range(90, 901, 30)),
    None,
]
DEFAULT_WINDOW_S = 60.0
MARGIN_LEFT, MARGIN_RIGHT, MARGIN_TOP, MARGIN_BOTTOM = 58, 10, 22, 18
RANGE_BOX_PAD = 4
RANGE_BOX_W = 34
RANGE_BOX_H = 14

Groups = list[list[int]]


@dataclass(frozen=True)
class GraphSpec:
    address: int
    title: str
    unit: str
    decimals: int
    y_min: float | None
    y_max: float | None

    @property
    def label(self) -> str:
        return f"{self.title} [{self.unit}]" if self.unit else self.title


def window_label(span: float | None) -> str:
    if span is None:
        return "All"
    if span < 60:
        return f"{span:.0f} s"
    return f"{span / 60:g} min"


def zoom_span(span: float | None, steps: int) -> float | None:
    """Move `steps` windows along WINDOW_SPANS: negative zooms in (shorter span), positive zooms out."""
    index = WINDOW_SPANS.index(span) if span in WINDOW_SPANS else WINDOW_SPANS.index(DEFAULT_WINDOW_S)
    return WINDOW_SPANS[min(max(index + steps, 0), len(WINDOW_SPANS) - 1)]


def _without(groups: Groups, addresses: Sequence[int]) -> Groups:
    picked = set(addresses)
    kept = [[a for a in group if a not in picked] for group in groups]
    return [group for group in kept if group]


def combine_groups(groups: Groups, addresses: Sequence[int]) -> Groups:
    if len(addresses) < 2:
        return groups
    return _without(groups, addresses) + [list(addresses)]


def separate_groups(groups: Groups, addresses: Sequence[int]) -> Groups:
    return _without(groups, addresses) + [[a] for a in addresses]


def same_unit(specs: Sequence[GraphSpec]) -> bool:
    return len({spec.unit for spec in specs}) <= 1


def fixed_axis(specs: Sequence[GraphSpec]) -> tuple[float, float]:
    """Y range shared by every trace on a graph: the widest range of its variables."""
    low = min(spec.y_min for spec in specs)
    high = max(spec.y_max for spec in specs)
    return low, (high if high > low else low + 1.0)


AUTO_RANGE_FALLBACK = (0.0, 100.0)
AUTO_RANGE_PAD = 0.05


def resolve_specs(specs: Sequence[GraphSpec], source: Callable[[int], Series | None]) -> list[GraphSpec]:
    """Fill in auto-range specs (y_min/y_max None) from the data, keeping explicit ranges as set.
    The range comes from the whole series, not the visible window, so the axis stays fixed while
    the window slides during playback."""
    resolved: list[GraphSpec] = []
    for spec in specs:
        if spec.y_min is not None and spec.y_max is not None:
            resolved.append(spec)
            continue
        series = source(spec.address)
        values = series.values if series is not None else []
        if values:
            low, high = min(values), max(values)
            pad = (high - low) * AUTO_RANGE_PAD or max(abs(low) * AUTO_RANGE_PAD, 1.0)
            resolved.append(replace(spec, y_min=low - pad, y_max=high + pad))
        else:
            resolved.append(replace(spec, y_min=AUTO_RANGE_FALLBACK[0], y_max=AUTO_RANGE_FALLBACK[1]))
    return resolved


def split_mixed_units(groups: Groups, units: dict[int, str]) -> Groups:
    """Split any group whose known variables have different units, one group per unit.
    Addresses missing from `units` stay in the first piece so hidden selections are kept."""
    result: Groups = []
    for group in groups:
        buckets: dict[str, list[int]] = {}
        for address in group:
            if address in units:
                buckets.setdefault(units[address], []).append(address)
        if len(buckets) <= 1:
            result.append(group)
            continue
        pieces = list(buckets.values())
        pieces[0] += [address for address in group if address not in units]
        result.extend(pieces)
    return result


class TimeGraph(tk.Canvas):
    def __init__(self, parent: tk.Misc, specs: list[GraphSpec], on_zoom: Callable[[int], None],
                 palette: Palette = LIGHT, on_edit: Callable[[], None] | None = None) -> None:
        super().__init__(parent, width=GRAPH_W, height=GRAPH_H, bg=palette.canvas, highlightthickness=0)
        self._palette = palette
        self._specs = specs
        self._on_edit = on_edit
        self._data: tuple[Callable[[int], Series | None], float, float | None] | None = None
        self.bind("<Configure>", lambda _event: self._redraw())
        self.bind("<MouseWheel>", lambda event: on_zoom(-1 if event.delta > 0 else 1))
        self.bind("<Button-4>", lambda _event: on_zoom(-1))
        self.bind("<Button-5>", lambda _event: on_zoom(1))
        self.tag_bind("rangebox", "<Button-1>", lambda _event: self._on_edit())
        self.tag_bind("rangebox", "<Enter>", lambda _e: self.configure(cursor="hand2"))
        self.tag_bind("rangebox", "<Leave>", lambda _e: self.configure(cursor=""))

    def show(self, source: Callable[[int], Series | None], end: float, span: float | None) -> None:
        self._data = (source, end, span)
        self._redraw()

    def set_range(self, specs: list[GraphSpec]) -> None:
        """Replace the specs (e.g. after a range edit) and redraw."""
        self._specs = specs
        self._redraw()

    def _top(self) -> float:
        if len(self._specs) == 1:
            return MARGIN_TOP
        return LEGEND_TOP + LEGEND_ROW * len(self._specs) + 2

    def _traces(self) -> list[tuple[GraphSpec, str, list[float], list[float]]]:
        traces = []
        for index, spec in enumerate(self._specs):
            times: list[float] = []
            values: list[float] = []
            if self._data is not None:
                source, end, span = self._data
                series = source(spec.address)
                if series is not None:
                    times, values = series.window(end, span)
            traces.append((spec, PALETTE[index % len(PALETTE)], times, values))
        return traces

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.configure(bg=palette.canvas)
        self._redraw()

    def _range_text(self) -> str:
        if any(spec.y_min is None or spec.y_max is None for spec in self._specs):
            return "auto"
        return format_range(min(spec.y_min for spec in self._specs), max(spec.y_max for spec in self._specs))

    def _draw_range_box(self, left: float, bottom: float) -> None:
        """Small clickable box in the bottom-left corner of the plot showing the current range."""
        self.delete("rangebox")
        if self._on_edit is None or not self._specs:
            return
        x0, y1 = left + RANGE_BOX_PAD, bottom - RANGE_BOX_PAD
        x1, y0 = x0 + RANGE_BOX_W, y1 - RANGE_BOX_H
        self.create_rectangle(x0, y0, x1, y1, tags="rangebox", fill=self._palette.canvas,
                              outline=self._palette.muted, width=1)
        self.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=self._range_text(), tags="rangebox",
                         fill=self._palette.muted, font=("TkDefaultFont", 7))

    def _redraw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 2 or height < 2:
            return
        left, right = MARGIN_LEFT, width - MARGIN_RIGHT
        top, bottom = self._top(), height - MARGIN_BOTTOM
        traces = self._traces()
        self._draw_header(width, traces)
        self.create_rectangle(left, top, right, bottom, outline=self._palette.border)
        self._draw_range_box(left, bottom)
        values = [v for _, _, _, vs in traces for v in vs]
        if self._data is None or not values:
            if self._data is not None:
                self.create_text((left + right) / 2, (top + bottom) / 2, text="no data", fill=self._palette.faint)
            return
        _, end, span = self._data
        x_low = 0.0 if span is None else end - span
        x_high = end if end > x_low else x_low + 1.0
        y_low, y_high = fixed_axis(resolve_specs(self._specs, self._data[0]))

        def to_x(time: float) -> float:
            return left + (time - x_low) / (x_high - x_low) * (right - left)

        def to_y(value: float) -> float:
            clamped = min(max(value, y_low), y_high)
            return bottom - (clamped - y_low) / (y_high - y_low) * (bottom - top)

        for _, color, times, trace_values in traces:
            if not trace_values:
                continue
            points = [c for time, value in zip(times, trace_values) for c in (to_x(time), to_y(value))]
            if len(trace_values) >= 2:
                self.create_line(*points, fill=color, width=1.5)
            else:
                self.create_oval(points[0] - 2, points[1] - 2, points[0] + 2, points[1] + 2, fill=color, outline="")
        digits = max(spec.decimals for spec in self._specs)
        axis = ("TkDefaultFont", 7)
        text = self._palette.text
        self.create_text(left - 4, top, text=f"{y_high:.{digits}f}", anchor="e", font=axis, fill=text)
        self.create_text(left - 4, bottom, text=f"{y_low:.{digits}f}", anchor="e", font=axis, fill=text)
        self.create_text(left, bottom + 2, text=f"{x_low:.0f} s", anchor="nw", font=axis, fill=text)
        self.create_text(right, bottom + 2, text=f"{x_high:.0f} s", anchor="ne", font=axis, fill=text)

    def _draw_header(self, width: int, traces: list[tuple[GraphSpec, str, list[float], list[float]]]) -> None:
        bold = ("TkDefaultFont", 8, "bold")
        if len(self._specs) == 1:
            spec, _, _, values = traces[0]
            self.create_text(MARGIN_LEFT, 4, text=spec.label, anchor="nw", font=bold, fill=self._palette.text,
                             width=max(20, width - MARGIN_LEFT - 70))
            if values:
                self.create_text(width - MARGIN_RIGHT, 4, text=f"{values[-1]:.{spec.decimals}f}", anchor="ne",
                                 font=bold, fill=self._palette.text)
            return
        for row, (spec, color, _, values) in enumerate(traces):
            latest = f"{values[-1]:.{spec.decimals}f}" if values else "--"
            self.create_text(MARGIN_LEFT, LEGEND_TOP + row * LEGEND_ROW, text=f"{spec.label}  {latest}",
                             anchor="nw", fill=color, font=bold)


class GraphPanel(ttk.Frame):
    def __init__(self, parent: tk.Misc, on_change: Callable[[], None], groups: Groups,
                 window_s: float | None, palette: Palette = LIGHT,
                 on_edit: Callable[[Sequence[int]], None] | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._on_change = on_change
        self._on_edit = on_edit
        self._groups: Groups = [list(group) for group in groups]
        self._window_s = window_s
        self._specs: dict[int, GraphSpec] = {}
        self._order: list[int] = []
        self._built: list[list[GraphSpec]] = []
        self._graphs: list[TimeGraph] = []
        self._combine_next = False
        self._build_controls()

    def _build_controls(self) -> None:
        side = ttk.Frame(self)
        side.pack(side="left", fill="y", padx=(0, 8))
        ttk.Label(side, text="Variables:").pack(anchor="w")
        self._list = tk.Listbox(side, selectmode="multiple", exportselection=False, width=LIST_WIDTH,
                                bg=self._palette.canvas, fg=self._palette.text)
        self._list.pack(fill="y", expand=True)
        buttons = ttk.Frame(side)
        buttons.pack(fill="x", pady=(6, 0))
        ttk.Button(buttons, text="Combine selected", command=lambda: self._set_mode(True)).pack(side="left")
        ttk.Button(buttons, text="Separate", command=lambda: self._set_mode(False)).pack(side="left", padx=(6, 0))
        self._mode_label = ttk.Label(side)
        self._mode_label.pack(anchor="w", pady=(4, 0))
        self._set_mode(False)
        actions = ttk.Frame(side)
        actions.pack(fill="x", pady=(4, 0))
        ttk.Button(actions, text="Graph", command=self._graph).pack(side="left")
        ttk.Button(actions, text="Ungraph", command=self._ungraph).pack(side="left", padx=(6, 0))
        main = ttk.Frame(self)
        main.pack(side="left", fill="both", expand=True)
        bar = ttk.Frame(main)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="Time axis:").pack(side="left")
        self._window_var = tk.StringVar(master=self, value=window_label(self._window_s))
        self._window_box = ttk.Combobox(bar, textvariable=self._window_var, values=[window_label(s) for s in WINDOW_SPANS],
                                        state="readonly", width=8)
        self._window_box.pack(side="left", padx=(6, 0))
        self._window_box.bind("<<ComboboxSelected>>", lambda _event: self._window_changed())
        ttk.Button(bar, text="Zoom in (+)", command=lambda: self._zoom(-1)).pack(side="left", padx=(10, 0))
        ttk.Button(bar, text="Zoom out (−)", command=lambda: self._zoom(1)).pack(side="left", padx=(4, 0))
        self._grid = ttk.Frame(main)
        self._grid.pack(fill="both", expand=True)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._list.configure(bg=palette.canvas, fg=palette.text)
        for graph in self._graphs:
            graph.set_palette(palette)

    @property
    def groups(self) -> Groups:
        return [list(group) for group in self._groups]

    @property
    def window_s(self) -> float | None:
        return self._window_s

    def set_variables(self, specs: list[GraphSpec]) -> None:
        self._specs = {spec.address: spec for spec in specs}
        self._order = [spec.address for spec in specs]
        self._groups = split_mixed_units(self._groups, {spec.address: spec.unit for spec in specs})
        self._list.delete(0, tk.END)
        grouped = {a for group in self._groups for a in group}
        for spec in specs:
            self._list.insert(tk.END, self._list_label(spec, spec.address in grouped))
            if spec.address in grouped:
                self._list.selection_set(self._list.size() - 1)
        self._rebuild()

    @staticmethod
    def _list_label(spec: GraphSpec, graphed: bool) -> str:
        mark = GRAPHED_MARK if graphed else UNGRAPHED_MARK
        return f"{mark} {spec.title} (0x{spec.address:04X})"

    def _refresh_list_marks(self) -> None:
        grouped = {a for group in self._groups for a in group}
        selected = self._list.curselection()
        self._list.delete(0, tk.END)
        for address in self._order:
            self._list.insert(tk.END, self._list_label(self._specs[address], address in grouped))
        for index in selected:
            self._list.selection_set(index)

    def set_range(self, address: int, spec: GraphSpec) -> None:
        """Replace one variable's spec (e.g. after a range edit) and redraw its graph."""
        self._specs[address] = spec
        self._rebuild()

    def draw(self, source: Callable[[int], Series | None], end: float) -> None:
        for graph in self._graphs:
            graph.show(source, end, self._window_s)

    def _chosen(self) -> list[int]:
        return [self._order[i] for i in self._list.curselection()]

    def _set_mode(self, combine: bool) -> None:
        self._combine_next = combine
        self._mode_label.configure(text="Next Graph: " + ("combined" if combine else "separate"))

    def _graph(self) -> None:
        chosen = self._chosen()
        if not chosen:
            return
        combine = self._combine_next and len(chosen) > 1
        if combine and not same_unit([self._specs[a] for a in chosen]):
            messagebox.showinfo("Combine", "Only variables with the same unit can share a graph.", parent=self)
            return
        layout = combine_groups if combine else separate_groups
        self._groups = layout(self._groups, chosen)
        self._regroup()

    def _ungraph(self) -> None:
        self._groups = _without(self._groups, self._chosen())
        self._regroup()

    def _regroup(self) -> None:
        self._refresh_list_marks()
        self._rebuild()
        self._on_change()

    def _window_changed(self) -> None:
        self._set_window(WINDOW_SPANS[self._window_box.current()])

    def _zoom(self, steps: int) -> None:
        self._set_window(zoom_span(self._window_s, steps))

    def _set_window(self, span: float | None) -> None:
        self._window_s = span
        self._window_var.set(window_label(span))
        self._on_change()

    def _rebuild(self) -> None:
        shown = [[self._specs[a] for a in group if a in self._specs] for group in self._groups]
        shown = [group for group in shown if group]
        if shown == self._built:
            return
        self._built = shown
        fill_grid(self._grid, rows=-(-len(shown) // GRAPH_COLUMNS), columns=min(GRAPH_COLUMNS, len(shown)))
        for child in self._grid.winfo_children():
            child.destroy()
        self._graphs = []
        for index, specs in enumerate(shown):
            addresses = [spec.address for spec in specs]
            on_edit = (lambda group=addresses: self._on_edit(group)) if self._on_edit is not None else None
            graph = TimeGraph(self._grid, specs, self._zoom, self._palette, on_edit=on_edit)
            graph.grid(row=index // GRAPH_COLUMNS, column=index % GRAPH_COLUMNS, padx=4, pady=4, sticky="nsew")
            self._graphs.append(graph)
