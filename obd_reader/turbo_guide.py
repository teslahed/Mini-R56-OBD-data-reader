"""Turbo explanation popup: what the Turbo tables measure and how to drive to fill them."""

import tkinter as tk
from tkinter import ttk

from .dialogs import _grab_once_mapped
from .turbo import (
    GAP_GOOD_HPA,
    GAP_INVESTIGATE_HPA,
    MIN_STEADY_SAMPLES,
    RPM_BIN,
    STEADY_RPM,
    STEADY_SPEED_KMH,
    STEADY_WINDOW_S,
    TORQUE_BIN,
)

STEP_INDENT_PX = 28

GUIDE_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("What the tables measure", (
        ("p", f"Steady table: samples are grouped by RPM ({RPM_BIN:.0f} rpm bins) and by torque "
              f"({TORQUE_BIN:.0f}% bins). Each bin shows the mean gap, which is target boost minus actual boost "
              f"in hPa. A bin needs at least {MIN_STEADY_SAMPLES} steady samples to get a status."),
        ("p", f"Steady test: a sample counts as steady only if speed varies by no more than "
              f"{STEADY_SPEED_KMH:.0f} km/h and RPM by no more than {STEADY_RPM:.0f} rpm over a "
              f"{STEADY_WINDOW_S:.0f}-second window centred on it."),
        ("p", "Transient table: the same bins, but for samples that fail the steady test. It shows the gap "
              "during acceleration and gear changes, with no status."),
        ("p", f"Status limits (proposed, not a verified spec, use as a rough guide): Good ≤ {GAP_GOOD_HPA:.0f} hPa, "
              f"Borderline ≤ {GAP_INVESTIGATE_HPA:.0f} hPa, Investigate above {GAP_INVESTIGATE_HPA:.0f} hPa."),
        ("p", "Sign: a positive gap means the turbo is under target. A negative gap means it is over target."),
    )),
    ("How to drive", (
        ("n", "Set up first. Enable the turbo set (it applies to this session only), start logging, and have a "
              "passenger or stop before you begin. Don't read or adjust the screen while driving."),
        ("n", "Use a flat, quiet, straight road with light traffic. Hills and traffic break the steady test."),
        ("n", f"Hold steady states for 15–20 seconds or more. Each bin needs about {MIN_STEADY_SAMPLES} steady "
              f"samples, and the {STEADY_WINDOW_S:.0f}-second window needs time at each end."),
        ("n", "Cover several RPM bands at light load. In a higher gear, hold a constant speed and roll through "
              "roughly 1500, 2000, 2500, 3000 and 3500 rpm. Do this in 4th, 5th and 6th gear. Each speed and gear "
              "combination gives a different RPM."),
        ("n", "Repeat at a few light-throttle levels. Hold the same RPM with the pedal at a different position, "
              "such as a light cruise and a slightly heavier load. This spreads samples across torque bins."),
        ("n", "Do some full-throttle pulls for the transient table. Pull in 2nd to 4th gear from low to high RPM. "
              "These samples are transient, so they get no status, but they show how the turbo responds."),
        ("n", "Let the engine settle between runs. Do a short cool-down drive and avoid repeated high-load pulls "
              "in a row."),
    )),
)


class TurboGuideDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.title("Turbo tables explained")
        self.transient(parent)
        self.geometry("660x600")
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame, wrap="word", padx=8, pady=6, borderwidth=0, cursor="arrow")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        _fill_guide(text)
        text.configure(state="disabled")
        ttk.Button(frame, text="Close", command=self.destroy).pack(side="bottom", anchor="e", pady=(8, 0))
        self.bind("<Escape>", lambda _e: self.destroy())
        _grab_once_mapped(self)


def _fill_guide(text: tk.Text) -> None:
    text.tag_configure("title", font=("TkDefaultFont", 13, "bold"), spacing1=4, spacing3=8)
    text.tag_configure("heading", font=("TkDefaultFont", 11, "bold"), spacing1=12, spacing3=4)
    text.tag_configure("body", lmargin1=0, lmargin2=0, spacing3=6)
    text.tag_configure("step", lmargin1=0, lmargin2=STEP_INDENT_PX, tabs=(STEP_INDENT_PX,), spacing3=6)
    text.insert("end", "Turbo tables explained\n", "title")
    for heading, items in GUIDE_SECTIONS:
        text.insert("end", heading + "\n", "heading")
        for number, (kind, body) in enumerate(items, start=1):
            if kind == "n":
                text.insert("end", f"{number}.\t{body}\n", "step")
            else:
                text.insert("end", body + "\n", "body")
