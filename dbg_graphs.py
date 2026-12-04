import tempfile
from pathlib import Path
import tkinter as tk
from obd_reader import gui

tmp = Path(tempfile.mkdtemp())
gui.SETTINGS_PATH = tmp / "settings.json"
app = gui.ReaderApp()
app.update()
app._graphs._list.selection_set(0, tk.END)
app._graphs._set_mode(False)
app._graphs._graph()
app.update()
print("panel._on_edit =", app._graphs._on_edit)
for g in app._graphs._graphs:
    print(type(g).__name__, "on_edit:", g._on_edit, "specs:", len(g._specs), "size:", g.winfo_width(), "x", g.winfo_height(), "items:", len(g.find_all()))
app.destroy()
