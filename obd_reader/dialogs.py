"""Modal dialogs for renaming variables, identifying them and editing display ranges."""

import dataclasses
import tkinter as tk
from tkinter import messagebox, ttk

from .dtc import CLEAR_MODULES, DTC_MODULES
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


class ReadDtcsDialog(tk.Toplevel):
    """Tick the modules to read; result is the tuple of selected addresses, or None if cancelled."""

    def __init__(self, parent: tk.Misc, modules: tuple[tuple[int, str], ...] = DTC_MODULES) -> None:
        super().__init__(parent)
        self.title("Read DTCs")
        self.transient(parent)
        self.resizable(False, False)
        self.result: tuple[int, ...] | None = None
        self._modules = modules
        self._vars = {address: tk.BooleanVar(master=self, value=True) for address, _name in modules}
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Read stored fault codes from:").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        per_column = (len(modules) + 1) // 2
        for index, (address, name) in enumerate(modules):
            ttk.Checkbutton(
                frame, text=f"{name}  (0x{address:02X})", variable=self._vars[address],
            ).grid(row=1 + index % per_column, column=index // per_column, sticky="w", padx=(0, 16))
        buttons = ttk.Frame(frame)
        buttons.grid(row=per_column + 1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(buttons, text="Select all", command=lambda: self._set_all(True)).pack(side="left")
        ttk.Button(buttons, text="Select none", command=lambda: self._set_all(False)).pack(side="left", padx=(6, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text="Read", command=self._on_read).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        _grab_once_mapped(self)

    def _set_all(self, value: bool) -> None:
        for var in self._vars.values():
            var.set(value)

    def _on_read(self) -> None:
        selected = tuple(address for address, _name in self._modules if self._vars[address].get())
        if not selected:
            messagebox.showinfo("Read DTCs", "Select at least one module.", parent=self)
            return
        self.result = selected
        self.destroy()


class ClearDtcsDialog(tk.Toplevel):
    """Pick all DTC modules or one module; result is the tuple of addresses, or None if cancelled."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.title("Clear DTCs")
        self.transient(parent)
        self.resizable(False, False)
        self.result: tuple[int, ...] | None = None
        choice = tk.StringVar(value="all")
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Clear stored fault codes from:").grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Radiobutton(frame, text="All modules", value="all", variable=choice).grid(row=1, column=0, sticky="w")
        for row, (address, name) in enumerate(CLEAR_MODULES, start=2):
            ttk.Radiobutton(
                frame, text=f"{name}  (0x{address:02X})", value=f"{address}", variable=choice,
            ).grid(row=row, column=0, sticky="w", padx=(16, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=len(CLEAR_MODULES) + 2, column=0, sticky="e", pady=(10, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text="Clear", command=lambda: self._on_clear(choice.get())).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        _grab_once_mapped(self)

    def _on_clear(self, choice: str) -> None:
        if choice == "all":
            self.result = tuple(address for address, _name in CLEAR_MODULES)
        else:
            self.result = (int(choice),)
        self.destroy()
