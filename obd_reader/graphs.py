"""Graphs tab: time graphs built from variable groups. Each variable gets its own graph by default;
combining variables puts them on one shared graph."""

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from tkinter import ttk

from .gauges import fill_grid
from .series import Series
from .theme import LIGHT, Palette

GRAPH_COLUMNS = 2
GRAPH_W = 340
GRAPH_H = 170
LIST_WIDTH = 34
GRAPHED_MARK = "●"
UNGRAPHED_MARK = "○"
PALETTE = ["#1f5fbf", "#d03020", "#2e8b57", "#8a2be2", "#b8860b", "#008b8b"]
AXIS_ROW_H = 12
LEGEND_ROW = 13
WINDOW_SPANS: list[float | None] = [
    *(float(s) for s in range(5, 61, 5)),
    *(float(s) for s in range(90, 901, 30)),
    None,
]
DEFAULT_WINDOW_S = 60.0
MARGIN_LEFT, MARGIN_RIGHT = 6, 10
MARGIN_TOP = AXIS_ROW_H + 6
MARGIN_BOTTOM = AXIS_ROW_H + 6
AXIS_COLUMN_W = 64
RANGE_BOX_PAD = 4
RANGE_BOX_W = 44
RANGE_BOX_H = 18
LEGEND_TOP = RANGE_BOX_PAD + RANGE_BOX_H + 4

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


def time_bounds(end: float, span: float | None) -> tuple[float, float]:
    """Visible time window (low, high) in seconds, centred on `end` ("now").

    Past lies to the left and future to the right. "All" shows everything up to `end` on the left.
    """
    half = max(end if span is None else span / 2, 1.0)
    return end - half, end + half


def time_at(x: float, left: float, right: float, end: float, span: float | None) -> float:
    """Inverse of the graph's x mapping: the time (seconds) under pixel `x`."""
    low, high = time_bounds(end, span)
    return low + (x - left) / (right - left) * (high - low)


def zoom_span(span: float | None, steps: int) -> float | None:
    """Move `steps` windows along WINDOW_SPANS: negative zooms in (shorter span), positive zooms out."""
    index = WINDOW_SPANS.index(span) if span in WINDOW_SPANS else WINDOW_SPANS.index(DEFAULT_WINDOW_S)
    return WINDOW_SPANS[min(max(index + steps, 0), len(WINDOW_SPANS) - 1)]


def _without(groups: Groups, addresses: Sequence[int]) -> Groups:
    picked = set(addresses)
    kept = [[a for a in group if a not in picked] for group in groups]
    return [group for group in kept if group]


def separate_groups(groups: Groups, addresses: Sequence[int]) -> Groups:
    return _without(groups, addresses) + [[a] for a in addresses]


def combine_groups(groups: Groups, addresses: Sequence[int]) -> Groups:
    """Put the addresses on one graph, moving them off any graph they were on."""
    return _without(groups, addresses) + ([list(addresses)] if addresses else [])


def combine_like_groups(groups: Groups, addresses: Sequence[int], units: dict[int, str]) -> Groups:
    """One graph per unit: variables sharing a unit go together, each unit on its own graph."""
    by_unit: dict[str, list[int]] = {}
    for address in addresses:
        by_unit.setdefault(units[address], []).append(address)
    return _without(groups, addresses) + list(by_unit.values())


def unit_ranges(specs: Sequence[GraphSpec]) -> dict[str, tuple[float, float]]:
    """Fixed Y range for each unit on a graph, in order of first appearance."""
    by_unit: dict[str, list[GraphSpec]] = {}
    for spec in specs:
        by_unit.setdefault(spec.unit, []).append(spec)
    return {unit: fixed_axis(members) for unit, members in by_unit.items()}


def _y_pixel(value: float, low: float, high: float, top: float, bottom: float) -> float:
    clamped = min(max(value, low), high)
    return bottom - (clamped - low) / (high - low) * (bottom - top)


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


class TimeGraph(tk.Canvas):
    def __init__(self, parent: tk.Misc, number: int, specs: list[GraphSpec], on_zoom: Callable[[int], None],
                 palette: Palette = LIGHT, on_edit: Callable[[], None] | None = None,
                 show_title: bool = True, on_seek: Callable[[float], None] | None = None) -> None:
        super().__init__(parent, width=GRAPH_W, height=GRAPH_H, bg=palette.canvas, highlightthickness=0)
        self._palette = palette
        self._number = number
        self._show_title = show_title
        self._specs = specs
        self._on_edit = on_edit
        self._on_seek = on_seek
        self._data: tuple[Callable[[int], Series | None], float, float | None] | None = None
        self.bind("<Configure>", lambda _event: self._redraw())
        self.bind("<Button-1>", self._on_click)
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
        return MARGIN_TOP

    def _on_click(self, event: tk.Event) -> None:
        if self._on_seek is None or self._data is None or "rangebox" in self.gettags("current"):
            return
        left, right = MARGIN_LEFT, self.winfo_width() - MARGIN_RIGHT
        top, bottom = self._top(), self.winfo_height() - MARGIN_BOTTOM
        if not (left <= event.x <= right and top <= event.y <= bottom):
            return
        _, end, span = self._data
        self._on_seek(time_at(event.x, left, right, end, span))

    def _traces(self) -> list[tuple[GraphSpec, str, list[float], list[float]]]:
        traces = []
        for index, spec in enumerate(self._specs):
            times: list[float] = []
            values: list[float] = []
            if self._data is not None:
                source, end, span = self._data
                series = source(spec.address)
                if series is not None:
                    times, values = series.window(*time_bounds(end, span))
            traces.append((spec, PALETTE[index % len(PALETTE)], times, values))
        return traces

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.configure(bg=palette.canvas)
        self._redraw()

    def _draw_range_box(self, left: float, top: float) -> None:
        """Clickable button in the top-left corner of the plot that opens the range dialog."""
        self.delete("rangebox")
        if self._on_edit is None or not self._specs:
            return
        x0, y0 = left + RANGE_BOX_PAD, top + RANGE_BOX_PAD
        x1, y1 = x0 + RANGE_BOX_W, y0 + RANGE_BOX_H
        self.create_rectangle(x0, y0, x1, y1, tags="rangebox", fill=self._palette.button,
                              outline=self._palette.muted, width=2)
        self.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="Range", tags="rangebox",
                         fill=self._palette.text, font=("TkDefaultFont", 8, "bold"))

    def _redraw(self) -> None:
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 2 or height < 2:
            return
        left = MARGIN_LEFT
        right = width - MARGIN_RIGHT
        top, bottom = self._top(), height - MARGIN_BOTTOM
        traces = self._traces()
        if self._show_title:
            self._draw_title(width, top)
        self.create_rectangle(left, top, right, bottom, outline=self._palette.border)
        self._draw_range_box(left, top)
        values = [v for _, _, _, vs in traces for v in vs]
        if self._data is None or not values:
            if self._data is not None:
                self.create_text((left + right) / 2, (top + bottom) / 2, text="no data", fill=self._palette.faint)
            self._draw_legend(left, top, right, traces)
            return
        _, end, span = self._data
        x_low, x_high = time_bounds(end, span)
        ranges = unit_ranges(resolve_specs(self._specs, self._data[0]))

        def to_x(time: float) -> float:
            return left + (time - x_low) / (x_high - x_low) * (right - left)

        now_x = to_x(end)
        self.create_line(now_x, top, now_x, bottom, fill=self._palette.faint, width=3)
        for spec, color, times, trace_values in traces:
            if not trace_values:
                continue
            low, high = ranges[spec.unit]
            points = [c for time, value in zip(times, trace_values)
                      for c in (to_x(time), _y_pixel(value, low, high, top, bottom))]
            if len(trace_values) >= 2:
                self.create_line(*points, fill=color, width=1.5)
            else:
                self.create_oval(points[0] - 2, points[1] - 2, points[0] + 2, points[1] + 2, fill=color, outline="")
        self._draw_legend(left, top, right, traces)
        self._draw_y_axes(left, top, bottom, ranges, traces)

    def _draw_y_axes(self, left: float, top: float, bottom: float,
                     ranges: dict[str, tuple[float, float]],
                     traces: list[tuple[GraphSpec, str, list[float], list[float]]]) -> None:
        """Y labels for each unit: high value above the plot, low value below it, both left-aligned.
        Units sit side by side in columns. With several units each label takes its trace colour."""
        axis = ("TkDefaultFont", 7)
        colors: dict[str, str] = {}
        for spec, color, _, _ in traces:
            colors.setdefault(spec.unit, color)
        for index, (unit, (low, high)) in enumerate(ranges.items()):
            decimals = max(spec.decimals for spec, _, _, _ in traces if spec.unit == unit)
            fill = colors[unit] if len(ranges) > 1 else self._palette.text
            x = left + index * AXIS_COLUMN_W
            self.create_text(x, top - AXIS_ROW_H - 2, text=f"{high:.{decimals}f}", anchor="nw", font=axis, fill=fill)
            self.create_text(x, bottom + 2, text=f"{low:.{decimals}f}", anchor="nw", font=axis, fill=fill)

    def _draw_title(self, width: int, top: float) -> None:
        """Centred on the top Y-scale row, so it takes no extra vertical space."""
        self.create_text(width / 2, top - AXIS_ROW_H - 2, text=f"Graph {self._number}", anchor="n",
                         font=("TkDefaultFont", 8, "bold"), fill=self._palette.muted)

    def _draw_legend(self, left: float, top: float, right: float,
                     traces: list[tuple[GraphSpec, str, list[float], list[float]]]) -> None:
        """Drawn over the plot just below the Range box. One variable: its label, with the latest
        value at the top right. Several variables: one coloured row per variable with its latest value."""
        bold = ("TkDefaultFont", 8, "bold")
        if len(self._specs) == 1:
            spec, _, _, values = traces[0]
            self.create_text(left + RANGE_BOX_PAD, top + LEGEND_TOP, text=spec.label, anchor="nw", font=bold,
                             fill=self._palette.text, width=max(20, right - left - 2 * RANGE_BOX_PAD - 60))
            if values:
                self.create_text(right - RANGE_BOX_PAD, top + RANGE_BOX_PAD, text=f"{values[-1]:.{spec.decimals}f}",
                                 anchor="ne", font=bold, fill=self._palette.text)
            return
        for row, (spec, color, _, values) in enumerate(traces):
            latest = f"{values[-1]:.{spec.decimals}f}" if values else "--"
            self.create_text(left + RANGE_BOX_PAD, top + LEGEND_TOP + row * LEGEND_ROW,
                             text=f"{spec.label}  {latest}", anchor="nw", fill=color, font=bold)


class GraphPanel(ttk.Frame):
    def __init__(self, parent: tk.Misc, on_change: Callable[[], None], groups: Groups,
                 window_s: float | None, palette: Palette = LIGHT,
                 on_edit: Callable[[Sequence[int]], None] | None = None,
                 on_seek: Callable[[float], None] | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._on_change = on_change
        self._on_edit = on_edit
        self._on_seek = on_seek
        self._groups: Groups = [list(group) for group in groups]
        self._window_s = window_s
        self._specs: dict[int, GraphSpec] = {}
        self._base_order: list[int] = []
        self._order: list[int] = []
        self._built: list[list[GraphSpec]] = []
        self._graphs: list[TimeGraph] = []
        self._build_controls()

    def _build_controls(self) -> None:
        side = ttk.Frame(self)
        side.pack(side="left", fill="y", padx=(0, 8))
        header = ttk.Frame(side)
        header.pack(fill="x")
        ttk.Label(header, text="Variables:").pack(side="left")
        self._select_all = tk.BooleanVar(value=False)
        self._select_none = tk.BooleanVar(value=False)
        toggles = ttk.Frame(header)
        toggles.place(relx=0.5, rely=0.5, anchor="center")
        ttk.Checkbutton(toggles, text="All", variable=self._select_all,
                        command=lambda: self._set_all_selected(True)).pack(side="left")
        ttk.Checkbutton(toggles, text="None", variable=self._select_none,
                        command=lambda: self._set_all_selected(False)).pack(side="left", padx=(6, 0))
        self._list = tk.Listbox(side, selectmode="multiple", exportselection=False, width=LIST_WIDTH,
                                bg=self._palette.canvas, fg=self._palette.text)
        self._list.pack(fill="y", expand=True)
        buttons = ttk.Frame(side)
        buttons.pack(fill="x", pady=(6, 0))
        ttk.Button(buttons, text="Combine all", command=lambda: self._apply_layout("all")).pack(side="left")
        ttk.Button(buttons, text="Combine like", command=lambda: self._apply_layout("like")).pack(side="left", padx=(4, 0))
        ttk.Button(buttons, text="Separate", command=lambda: self._apply_layout("separate")).pack(side="left", padx=(4, 0))
        actions = ttk.Frame(side)
        actions.pack(fill="x", pady=(4, 0))
        ttk.Button(actions, text="Ungraph", command=self._ungraph).pack(side="left")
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
        self._time_start = ttk.Label(bar, width=12)
        self._time_start.pack(side="left", padx=(12, 0))
        self._time_end = ttk.Label(bar, width=12)
        self._time_end.pack(side="left", padx=(8, 0))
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
        self._base_order = [spec.address for spec in specs]
        self._refresh_list_marks(selected={a for group in self._groups for a in group})
        self._rebuild()

    @staticmethod
    def _list_label(spec: GraphSpec, number: int | None) -> str:
        mark = UNGRAPHED_MARK if number is None else f"{GRAPHED_MARK} #{number}"
        return f"{mark}  {spec.title} (0x{spec.address:04X})"

    def _shown_groups(self) -> list[list[int]]:
        groups = [[a for a in group if a in self._specs] for group in self._groups]
        return [group for group in groups if group]

    def _graph_numbers(self) -> dict[int, int]:
        return {a: number for number, group in enumerate(self._shown_groups(), start=1) for a in group}

    def _display_order(self) -> list[int]:
        """Graphed variables first, each graph's variables together in graph order; then the rest."""
        graphed = list(dict.fromkeys(a for group in self._groups for a in group if a in self._specs))
        graphed_set = set(graphed)
        return graphed + [a for a in self._base_order if a not in graphed_set]

    def _refresh_list_marks(self, selected: set[int] | None = None) -> None:
        if selected is None:
            selected = {self._order[i] for i in self._list.curselection()}
        numbers = self._graph_numbers()
        self._order = self._display_order()
        self._list.delete(0, tk.END)
        for address in self._order:
            self._list.insert(tk.END, self._list_label(self._specs[address], numbers.get(address)))
            if address in selected:
                self._list.selection_set(self._list.size() - 1)

    def set_range(self, address: int, spec: GraphSpec) -> None:
        """Replace one variable's spec (e.g. after a range edit) and redraw its graph."""
        self._specs[address] = spec
        self._rebuild()

    def draw(self, source: Callable[[int], Series | None], end: float) -> None:
        low, high = time_bounds(end, self._window_s)
        self._time_start.configure(text=f"Start: {low:.0f} s")
        self._time_end.configure(text=f"End: {high:.0f} s")
        for graph in self._graphs:
            graph.show(source, end, self._window_s)

    def _set_all_selected(self, selected: bool) -> None:
        if selected:
            self._list.selection_set(0, tk.END)
        else:
            self._list.selection_clear(0, tk.END)
        self._select_all.set(False)
        self._select_none.set(False)

    def _chosen(self) -> list[int]:
        return [self._order[i] for i in self._list.curselection()]

    def _apply_layout(self, mode: str) -> None:
        """mode: "all" (one graph), "like" (one graph per unit) or "separate" (one graph per variable)."""
        chosen = self._chosen()
        if not chosen:
            return
        if mode == "all":
            self._groups = combine_groups(self._groups, chosen)
        elif mode == "like":
            self._groups = combine_like_groups(self._groups, chosen, {a: self._specs[a].unit for a in chosen})
        else:
            self._groups = separate_groups(self._groups, chosen)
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
        shown = [[self._specs[a] for a in group] for group in self._shown_groups()]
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
            graph = TimeGraph(self._grid, index + 1, specs, self._zoom, self._palette, on_edit=on_edit,
                              on_seek=self._on_seek)
            graph.grid(row=index // GRAPH_COLUMNS, column=index % GRAPH_COLUMNS, padx=4, pady=4, sticky="nsew")
            self._graphs.append(graph)
