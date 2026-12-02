"""Analogue gauge widget with eased needle movement."""

import math
import tkinter as tk

START_ANGLE = 225.0
SWEEP = 270.0
EASE = 0.25
SETTLE_FRACTION = 1e-4
TICKS = 5
SIZE = 210
RADIUS = 80
TRACK_COLOR = "#444"
NEEDLE_COLOR = "#d03020"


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


class Gauge(tk.Canvas):
    def __init__(self, parent: tk.Misc, title: str, unit: str, lo: float, hi: float, decimals: int) -> None:
        super().__init__(parent, width=SIZE, height=SIZE, bg="white", highlightthickness=0)
        self._lo, self._hi, self._decimals = lo, hi, decimals
        self._target: float | None = None
        self._shown: float | None = None
        cx = cy = SIZE / 2
        self._cx, self._cy = cx, cy
        box = (cx - RADIUS, cy - RADIUS, cx + RADIUS, cy + RADIUS)
        self.create_arc(box, start=START_ANGLE, extent=-SWEEP, style="arc", outline=TRACK_COLOR, width=8)
        for i in range(TICKS + 1):
            angle = math.radians(START_ANGLE - SWEEP * i / TICKS)
            outer = (cx + (RADIUS + 4) * math.cos(angle), cy - (RADIUS + 4) * math.sin(angle))
            inner = (cx + (RADIUS - 10) * math.cos(angle), cy - (RADIUS - 10) * math.sin(angle))
            self.create_line(*outer, *inner, fill=TRACK_COLOR, width=2)
            label_value = lo + (hi - lo) * i / TICKS
            label_at = (cx + (RADIUS - 24) * math.cos(angle), cy - (RADIUS - 24) * math.sin(angle))
            self.create_text(*label_at, text=f"{label_value:g}", font=("TkDefaultFont", 7), fill="#555")
        self._needle = self.create_line(cx, cy, cx, cy, fill=NEEDLE_COLOR, width=3)
        self.create_oval(cx - 5, cy - 5, cx + 5, cy + 5, fill=NEEDLE_COLOR, outline="")
        self._value_text = self.create_text(cx, cy + 38, text="--", font=("TkDefaultFont", 14, "bold"))
        self.create_text(cx, cy + 58, text=unit, font=("TkDefaultFont", 9), fill="#555")
        self.create_text(cx, 14, text=title, font=("TkDefaultFont", 9, "bold"), width=SIZE - 16)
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
        tip_x = self._cx + (RADIUS - 12) * math.cos(angle)
        tip_y = self._cy - (RADIUS - 12) * math.sin(angle)
        self.coords(self._needle, self._cx, self._cy, tip_x, tip_y)
        self.itemconfigure(self._value_text, text=f"{self._shown:.{self._decimals}f}")
