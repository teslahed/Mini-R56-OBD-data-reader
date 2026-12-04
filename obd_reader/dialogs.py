"""Modal dialogs for renaming variables, identifying them and editing display ranges."""

import dataclasses
import tkinter as tk
from tkinter import messagebox, ttk

from .variables import Variable, parse_range


def _grab_once_mapped(window: tk.Toplevel) -> None:
    """Take the modal grab when the window is shown; grab_set fails on an unmapped window."""
    def grab(event: tk.Event) -> None:
        if event.widget is window:
            window.unbind("<Map>")
            window.grab_set()
    window.bind("<Map>", grab, add="+")


class _FormDialog(tk.Toplevel):
    fields: tuple[tuple[str, str], ...] = ()
    save_label: str = "Save"

    def __init__(self, parent: tk.Misc, title: str, initial: dict[str, str]) -> None:
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self._entries: dict[str, ttk.Entry] = {}
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        for row, (key, label) in enumerate(self.fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=3)
            entry = ttk.Entry(frame, width=36)
            entry.insert(0, initial.get(key, ""))
            entry.grid(row=row, column=1, sticky="ew", pady=3, padx=(8, 0))
            self._entries[key] = entry
        buttons = ttk.Frame(frame)
        buttons.grid(row=len(self.fields), column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text=self.save_label, command=self._on_save).pack(side="right")
        self.bind("<Return>", lambda _e: self._on_save())
        self.bind("<Escape>", lambda _e: self.destroy())
        _grab_once_mapped(self)
        self._entries[self.fields[0][0]].focus_set()

    def _on_save(self) -> None:
        values = {key: entry.get().strip() for key, entry in self._entries.items()}
        try:
            self.result = self._build(values)
        except ValueError as exc:
            messagebox.showerror("Invalid input", str(exc), parent=self)
            return
        self.destroy()

    def _build(self, values: dict[str, str]):
        raise NotImplementedError


class RenameDialog(_FormDialog):
    fields = (("label", "Display name (blank = ISTA name)"),)

    def __init__(self, parent: tk.Misc, variable: Variable) -> None:
        super().__init__(parent, f"Rename {variable.address_label}", {"label": variable.label})
        self._variable = variable

    def _build(self, values: dict[str, str]) -> Variable:
        return dataclasses.replace(self._variable, label=values["label"])


class DtcDescriptionDialog(_FormDialog):
    fields = (("description", "Description (blank clears it)"),)

    def __init__(self, parent: tk.Misc, code: str, initial: str) -> None:
        super().__init__(parent, f"Describe DTC {code}", {"description": initial})

    def _build(self, values: dict[str, str]) -> str:
        return values["description"]


class SessionNotesDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.title("Session notes")
        self.transient(parent)
        self.result: str | None = None
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Notes for this recording (saved at the end of the log file):").pack(anchor="w")
        self._text = tk.Text(frame, width=60, height=10, wrap="word")
        self._text.pack(fill="both", expand=True, pady=(6, 10))
        buttons = ttk.Frame(frame)
        buttons.pack(anchor="e")
        ttk.Button(buttons, text="Skip", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text="Save notes", command=self._on_save).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        _grab_once_mapped(self)
        self._text.focus_set()

    def _on_save(self) -> None:
        self.result = self._text.get("1.0", "end").strip()
        self.destroy()


class IdentifyDialog(_FormDialog):
    fields = (
        ("name", "Name (no spaces)"),
        ("unit", "Unit"),
        ("scale", "Scale (value = raw * scale + bias)"),
        ("bias", "Bias"),
        ("decimals", "Decimal places"),
        ("notes", "Notes"),
    )

    def __init__(self, parent: tk.Misc, variable: Variable) -> None:
        initial = {
            "name": variable.name,
            "unit": variable.unit,
            "scale": f"{variable.scale:g}",
            "bias": f"{variable.bias:g}",
            "decimals": str(variable.decimals),
            "notes": variable.notes,
        }
        super().__init__(parent, f"Identify {variable.address_label}", initial)
        self._variable = variable

    def _build(self, values: dict[str, str]) -> Variable:
        if not values["name"]:
            raise ValueError("Name is required.")
        if any(ch.isspace() for ch in values["name"]):
            raise ValueError("Name must not contain spaces.")
        decimals = int(values["decimals"])
        if not 0 <= decimals <= 6:
            raise ValueError("Decimal places must be between 0 and 6.")
        return dataclasses.replace(
            self._variable,
            name=values["name"],
            unit=values["unit"],
            scale=float(values["scale"]),
            bias=float(values["bias"] or 0),
            decimals=decimals,
            notes=values["notes"],
        )


class RangeDialog(_FormDialog):
    """Edit the display range of a gauge or graph. Both fields blank = automatic range."""

    fields = (
        ("min", "Minimum (blank = automatic)"),
        ("max", "Maximum (blank = automatic)"),
    )
    save_label = "OK"

    def __init__(self, parent: tk.Misc, title: str, lo: float | None, hi: float | None) -> None:
        super().__init__(parent, title, {
            "min": "" if lo is None else f"{lo:g}",
            "max": "" if hi is None else f"{hi:g}",
        })

    def _build(self, values: dict[str, str]) -> tuple[float | None, float | None]:
        return parse_range(values["min"], values["max"])

