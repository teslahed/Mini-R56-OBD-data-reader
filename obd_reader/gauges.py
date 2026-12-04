"""Analogue gauge widget with eased needle movement."""

import math
import tkinter as tk
from collections.abc import Callable

from .theme import LIGHT, Palette
from .variables import format_range

START_ANGLE = 225.0
SWEEP = 270.0
EASE = 0.25
SETTLE_FRACTION = 1e-4
TICKS = 5
SIZE = 210
RADIUS = 80
NEEDLE_COLOR = "#d03020"
RANGE_BOX_PAD = 6
RANGE_BOX_W = 26
RANGE_BOX_H = 13


def fraction(value: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 0.0
    return min(1.0, max(0.0, (value - lo) / (hi - lo)))


def needle_angle(value: float, lo: float, hi: float) -> float:
    return START_ANGLE - SWEEP * fraction(value, lo, hi)


def ease_towards(current: float, target: float, lo: float, hi: float) -> float:
    if abs(target - current) <= SETTLE_FRACTION * (hi - lo):
        return target
    return current + (target - current) * EASE


def fill_grid(frame: tk.Misc, rows: int, columns: int) -> None:
    old_rows, old_columns = getattr(frame, "_filled_grid", (0, 0))
    for row in range(max(rows, old_rows)):
        used = row < rows
        frame.rowconfigure(row, weight=1 if used else 0, uniform="cell" if used else "")
    for column in range(max(columns, old_columns)):
        used = column < columns
        frame.columnconfigure(column, weight=1 if used else 0, uniform="cell" if used else "")
    frame._filled_grid = (rows, columns)


def best_columns(count: int, width: float, height: float, min_cell: float = SIZE + 12) -> int:
    if count <= 1 or width <= 0 or height <= 0:
        return 1
    candidates = []
    for columns in range(1, count + 1):
        rows = -(-count // columns)
        cell_w, cell_h = width / columns, height / rows
        fits = cell_w >= min_cell and cell_h >= min_cell
        candidates.append((not fits, abs(math.log(cell_w / cell_h)), columns))
    return min(candidates)[2]


class Gauge(tk.Canvas):
    def __init__(self, parent: tk.Misc, title: str, unit: str, lo: float, hi: float, decimals: int,
                 palette: Palette = LIGHT, on_edit: Callable[[], None] | None = None) -> None:
        super().__init__(parent, width=SIZE, height=SIZE, bg=palette.canvas, highlightthickness=0)
        self._palette = palette
        self._title, self._unit = title, unit
        self._lo, self._hi, self._decimals = lo, hi, decimals
        self._on_edit = on_edit
        self._target: float | None = None
        self._shown: float | None = None
        self._needle = 0
        self._value_text = 0
        self._set_layout(SIZE, SIZE)
        self.tag_bind("rangebox", "<Button-1>", lambda _event: self._on_edit())
        self.tag_bind("rangebox", "<Enter>", lambda _e: self.configure(cursor="hand2"))
        self.tag_bind("rangebox", "<Leave>", lambda _e: self.configure(cursor=""))
        self._build_face()
        self._draw()
        self.bind("<Configure>", self._on_configure)

    def _set_layout(self, width: float, height: float) -> None:
        self._width, self._height = width, height
        self._cx, self._cy = width / 2, height / 2
        self._scale = min(width, height) / SIZE

    def _s(self, value: float) -> float:
        return value * self._scale

    def _polar(self, radius: float, angle: float) -> tuple[float, float]:
        return (self._cx + self._s(radius) * math.cos(angle), self._cy - self._s(radius) * math.sin(angle))

    def _on_configure(self, event: tk.Event) -> None:
        if event.width < 2 or event.height < 2:
            return
        self._set_layout(event.width, event.height)
        self._build_face()
        self._draw()

    def _build_face(self) -> None:
        self.delete("all")
        cx, cy = self._cx, self._cy
        radius = self._s(RADIUS)
        box = (cx - radius, cy - radius, cx + radius, cy + radius)
        track = self._palette.track
        self.create_arc(box, start=START_ANGLE, extent=-SWEEP, style="arc", outline=track,
                        width=max(1, round(self._s(8))))
        small = ("TkDefaultFont", max(6, round(self._s(7))))
        for i in range(TICKS + 1):
            angle = math.radians(START_ANGLE - SWEEP * i / TICKS)
            self.create_line(*self._polar(RADIUS + 4, angle), *self._polar(RADIUS - 10, angle),
                             fill=track, width=max(1, round(self._s(2))))
            label_value = self._lo + (self._hi - self._lo) * i / TICKS
            self.create_text(*self._polar(RADIUS - 24, angle), text=f"{label_value:g}", font=small,
                             fill=self._palette.muted)
        self._needle = self.create_line(cx, cy, cx, cy, fill=NEEDLE_COLOR, width=max(1, round(self._s(3))))
        hub = self._s(5)
        self.create_oval(cx - hub, cy - hub, cx + hub, cy + hub, fill=NEEDLE_COLOR, outline="")
        self._value_text = self.create_text(cx, cy + self._s(38), text="--", fill=self._palette.text,
                                           font=("TkDefaultFont", max(8, round(self._s(14))), "bold"))
        self.create_text(cx, cy + self._s(58), text=self._unit, font=("TkDefaultFont", max(7, round(self._s(9)))),
                         fill=self._palette.muted)
        self.create_text(cx, self._s(14), text=self._title, fill=self._palette.text,
                         font=("TkDefaultFont", max(7, round(self._s(9))), "bold"), width=self._s(SIZE - 16))
        self._draw_range_box()

    def _draw_range_box(self) -> None:
        """Small clickable box in the bottom-left corner showing the current range."""
        self.delete("rangebox")
        if self._on_edit is None:
            return
        pad = self._s(RANGE_BOX_PAD)
        w, h = self._s(RANGE_BOX_W), self._s(RANGE_BOX_H)
        x0, y1 = pad, self._height - pad
        x1, y0 = x0 + w, y1 - h
        self.create_rectangle(x0, y0, x1, y1, tags="rangebox", fill=self._palette.canvas,
                              outline=self._palette.muted, width=1)
        self.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=format_range(self._lo, self._hi), tags="rangebox",
                         fill=self._palette.muted, font=("TkDefaultFont", max(6, round(self._s(7)))))

    def set_range(self, lo: float, hi: float) -> None:
        """Change the display range and redraw the face."""
        self._lo, self._hi = lo, hi
        self._build_face()
        self._draw()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.configure(bg=palette.canvas)
        self._build_face()
        self._draw()

    def set_target(self, value: float | None) -> None:
        self._target = value
        if value is None:
            self._shown = None
            self._draw()
        elif self._shown is None:
            self._shown = value
            self._draw()

    def step(self) -> None:
        if self._target is None or self._shown is None or self._shown == self._target:
            return
        self._shown = ease_towards(self._shown, self._target, self._lo, self._hi)
        self._draw()

    def _draw(self) -> None:
        if self._shown is None:
            self.itemconfigure(self._value_text, text="--")
            self.coords(self._needle, self._cx, self._cy, self._cx, self._cy)
            return
        angle = math.radians(needle_angle(self._shown, self._lo, self._hi))
        self.coords(self._needle, self._cx, self._cy, *self._polar(RADIUS - 12, angle))
        self.itemconfigure(self._value_text, text=f"{self._shown:.{self._decimals}f}")
